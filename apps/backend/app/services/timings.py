"""Answer speed history: save each wait, summarise it per model."""

from __future__ import annotations

import time
from typing import Any, Literal

import aiosqlite

from app.db import _db_path
from app.logging import log

Metric = Literal["first_token", "total", "visible"]


async def record_timing(
    metric: Metric, ms: float, *, session_id: str | None, provider: str | None, model: str | None
) -> None:
    """Never raises — timing an answer must not break it."""
    try:
        async with aiosqlite.connect(_db_path()) as db:
            await db.execute(
                "INSERT INTO latency_log (session_id, metric, provider, model, ms, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (session_id, metric, provider, model, ms, time.time()),
            )
            await db.commit()
    except Exception as exc:
        log.warning("timings.save_failed", error=str(exc))


def percentile(sorted_ms: list[float], q: float) -> float:
    return sorted_ms[min(len(sorted_ms) - 1, round(q * (len(sorted_ms) - 1)))]


async def timing_summary(days: int = 30, session_id: str | None = None) -> list[dict[str, Any]]:
    """Median and p90 per metric and model, most-used first."""
    async with (
        aiosqlite.connect(_db_path()) as db,
        db.execute(
            "SELECT metric, COALESCE(model, 'unknown'), ms FROM latency_log "
            "WHERE created_at >= ? AND (? IS NULL OR session_id = ?)",
            (time.time() - days * 86_400, session_id, session_id),
        ) as cursor,
    ):
        groups: dict[tuple[str, str], list[float]] = {}
        async for metric, model, ms in cursor:
            groups.setdefault((metric, model), []).append(ms)
    out = []
    for (metric, model), values in groups.items():
        values.sort()
        out.append(
            {
                "metric": metric,
                "model": model,
                "count": len(values),
                "p50_ms": round(percentile(values, 0.5)),
                "p90_ms": round(percentile(values, 0.9)),
            }
        )
    return sorted(out, key=lambda r: (-int(r["count"]), r["metric"]))
