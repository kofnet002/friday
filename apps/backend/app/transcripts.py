"""Interview transcripts, stored in SQLite.

They used to live only in Redis, so clearing Redis lost them. Rows keep the
original payload (speaker, confidence…) next to the columns that are queried."""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable
from typing import Any, cast

import aiosqlite

from app.db import _db_path
from app.logging import log
from app.redis_client import get_redis

_INSERT = """
INSERT OR IGNORE INTO transcript_entries (session_id, ts, text, payload_json)
VALUES (?, ?, ?, ?)
"""


def _row(session_id: str, payload: dict[str, Any]) -> tuple[str, float, str, str]:
    ts = float(payload.get("timestamp") or time.time())
    stored = {**payload, "timestamp": ts}
    return session_id, ts, str(payload.get("text") or ""), json.dumps(stored)


async def append_transcript(session_id: str, payload: dict[str, Any]) -> None:
    """Save one final transcript entry. Never raises: losing a line must not
    stop live transcription."""
    try:
        async with aiosqlite.connect(_db_path()) as db:
            await db.execute(_INSERT, _row(session_id, payload))
            await db.commit()
    except Exception as exc:
        log.warning("transcript.save_failed", session_id=session_id, error=str(exc))


async def recent_transcript_entries(session_id: str, window_seconds: float) -> list[dict[str, Any]]:
    """Entries from the last `window_seconds` (inf for all), oldest first."""
    cutoff = 0.0 if window_seconds == float("inf") else time.time() - window_seconds
    try:
        async with (
            aiosqlite.connect(_db_path()) as db,
            db.execute(
                "SELECT payload_json FROM transcript_entries "
                "WHERE session_id = ? AND ts >= ? AND text != '' ORDER BY ts, id",
                (session_id, cutoff),
            ) as cursor,
        ):
            return [json.loads(row[0]) for row in await cursor.fetchall()]
    except Exception as exc:  # answers still work without the transcript
        log.warning("transcript.read_failed", session_id=session_id, error=str(exc))
        return []


async def recent_transcript_text(session_id: str, window_seconds: float) -> str:
    """Concatenate the text of finals from the last `window_seconds`.

    With mic capture the window holds both voices, so lines are prefixed
    with who spoke (`Interviewer:` / `Candidate:`); rows without a source
    (single-stream sessions) stay plain."""
    entries = await recent_transcript_entries(session_id, window_seconds)
    if not any(e.get("source") for e in entries):
        return " ".join(str(e["text"]) for e in entries).strip()
    labels = {"interviewer": "Interviewer", "candidate": "Candidate"}
    lines = [
        f"{labels[str(e['source'])]}: {e['text']}" if e.get("source") in labels else str(e["text"])
        for e in entries
    ]
    return "\n".join(lines).strip()


async def import_redis_transcripts() -> int:
    """Copy transcripts recorded before this table existed out of Redis.

    Runs at every startup and is safe to repeat: a line already stored is
    ignored. The Redis copies are left alone."""
    client = await get_redis()
    if client is None:
        return 0
    prefix, suffix = "session:", ":transcript"
    added = 0
    async with aiosqlite.connect(_db_path()) as db:
        async for key in client.scan_iter(match=f"{prefix}*{suffix}"):
            session_id = str(key)[len(prefix) : -len(suffix)]
            rows = []
            for raw in await cast(Awaitable[list[str]], client.lrange(key, 0, -1)):
                try:
                    entry = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if isinstance(entry, dict) and entry.get("text") and entry.get("timestamp"):
                    rows.append(_row(session_id, entry))
            before = db.total_changes
            await db.executemany(_INSERT, rows)
            added += db.total_changes - before
        await db.commit()
    if added:
        log.info("transcript.imported_from_redis", entries=added)
    return added
