"""Request guard, saved logs, transcripts, backups, real token metering."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import transcripts
from app.backup import KEEP, backup_db
from app.db import init_db, list_sessions, upsert_session
from app.logging import configure_logging, log
from app.main import app
from app.services.metering import meter, report_anthropic, report_openai
from app.services.timings import record_timing, timing_summary
from app.services.usage import _cost
from app.settings import settings

SOCKETS = ["/ws/answer", "/ws/transcribe", "/ws/coding-solution"]


@pytest.mark.parametrize("path", SOCKETS)
@pytest.mark.parametrize(
    "headers", [{"origin": "https://evil.example"}, {"host": "evil.example:8000"}]
)
def test_other_sites_cannot_open_sockets(path: str, headers: dict[str, str]) -> None:
    with (
        TestClient(app) as client,
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(path, headers=headers),
    ):
        pass


def test_own_ui_and_native_callers_can_connect() -> None:
    with TestClient(app) as client:
        for headers in ({"origin": "http://127.0.0.1:3333"}, {}):
            with client.websocket_connect("/ws/answer", headers=headers) as ws:
                ws.send_json({"type": "ping"})
                assert ws.receive_json() == {"type": "pong"}


def test_other_sites_cannot_post() -> None:
    with TestClient(app) as client:
        evil = {"origin": "https://evil.example"}
        assert client.post("/api/sessions/x/fork", headers=evil).status_code == 403
        assert client.get("/health", headers={"host": "evil.example"}).status_code == 403
        assert client.get("/health").status_code == 200


def test_events_reach_the_log_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRIDAY_LOG_DIR", str(tmp_path))
    try:
        configure_logging()
        log.info("unit.event", key="sk-" + "a" * 40)
        logging.getLogger("library").warning("from a library")
        text = (tmp_path / "backend.log").read_text()
    finally:
        monkeypatch.undo()
        configure_logging()
    assert "unit.event" in text and "from a library" in text
    assert "a" * 40 not in text  # still redacted
    assert "\x1b[" not in text  # no colour codes in the file


def test_redis_transcripts_are_imported_once(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [json.dumps({"text": t, "timestamp": i + 1}) for i, t in enumerate("ab")]

    class Redis:
        async def scan_iter(self, match: str) -> Any:
            yield "session:s1:transcript"

        async def lrange(self, key: str, start: int, end: int) -> list[str]:
            return [*rows, "not json"]

    async def get_redis() -> Any:
        return Redis()

    monkeypatch.setattr(transcripts, "get_redis", get_redis)

    async def run() -> None:
        await init_db()
        assert await transcripts.import_redis_transcripts() == 2
        assert await transcripts.import_redis_transcripts() == 0
        entries = await transcripts.recent_transcript_entries("s1", float("inf"))
        assert [e["text"] for e in entries] == ["a", "b"]
        assert await transcripts.recent_transcript_entries("s1", 60) == []

    asyncio.run(run())


def test_transcript_failure_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    # No init_db: the table doesn't exist.
    asyncio.run(transcripts.append_transcript("s", {"text": "hi", "timestamp": 1}))
    assert asyncio.run(transcripts.recent_transcript_text("s", 60)) == ""


def test_backup_is_daily_restorable_and_pruned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert backup_db() is None  # nothing to back up yet

    async def seed() -> None:
        await init_db()
        await upsert_session("keep-me")

    asyncio.run(seed())
    folder = tmp_path / "backups"
    folder.mkdir()
    for day in range(1, 10):
        (folder / f"isolated-2020-01-0{day}.db").touch()
    copy = backup_db()
    assert copy is not None and backup_db() is None
    assert len(list(folder.glob("*.db"))) == KEEP
    monkeypatch.setattr(settings, "sqlite_path", str(copy))
    assert [s["session_id"] for s in asyncio.run(list_sessions())] == ["keep-me"]


def test_meter_counts_cached_prompt_text() -> None:
    with meter() as usage:
        report_anthropic(
            SimpleNamespace(
                input_tokens=100,
                output_tokens=50,
                cache_read_input_tokens=900,
                cache_creation_input_tokens=0,
            )
        )
        report_openai(None)
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens) == (1000, 50, 900)
    report_anthropic(SimpleNamespace(input_tokens=5))  # nobody listening: no error
    assert usage.input_tokens == 1000


def test_cost_uses_cache_and_long_prompt_rates() -> None:
    m = 1_000_000
    assert _cost("claude-sonnet-5-6", m, 0) == 2.0
    assert _cost("claude-sonnet-5-6", m, 0, cache_read_tokens=m) == 0.1
    assert _cost("claude-sonnet-5-6", m, 0, cache_write_tokens=m) == 2.5
    assert _cost("claude-haiku-5-5", 100_000, 0) == 0.01
    assert _cost("claude-haiku-5-5", 200_000, 0) == 0.1


def test_speed_summary_groups_by_model() -> None:
    async def run() -> list[dict[str, Any]]:
        await init_db()
        for ms in (100, 200, 900):
            await record_timing("first_token", ms, session_id="a", provider="claude", model="m1")
        await record_timing("first_token", 50, session_id="b", provider="claude", model="m2")
        return await timing_summary()

    first, second = asyncio.run(run())
    assert (first["model"], first["count"], first["p50_ms"], first["p90_ms"]) == ("m1", 3, 200, 900)
    assert second["model"] == "m2"
