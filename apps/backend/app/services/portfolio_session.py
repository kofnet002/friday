"""Create a session whose context is a fresh scan of a projects folder.

Scan (files only) → one model call writes the portfolio summary → a new
session is saved with it as the extra instructions. Nothing is saved when
the scan or the model call fails."""

from __future__ import annotations

import asyncio
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from app.db import get_session, log_usage, upsert_session
from app.logging import log
from app.prompts.portfolio import PORTFOLIO_SYSTEM, portfolio_user_prompt
from app.services.claude_api import claude_usage_model
from app.services.portfolio_scan import scan_portfolio
from app.services.project_brief import Completer
from app.services.project_brief import _complete as _default_complete
from app.services.usage import _cost
from app.settings import settings

DEFAULT_JOB_TITLE = "Senior Full-Stack Engineer"
SUMMARY_MAX_TOKENS = 6_000

# One scan at a time: a double click must not pay twice.
_lock = asyncio.Lock()


class PortfolioError(ValueError):
    """Bad input (path) — maps to a 400."""


def resolve_root(raw: str) -> Path:
    root = Path(raw.strip() or "~").expanduser().resolve()
    home = Path.home().resolve()
    if root != home and home not in root.parents:
        raise PortfolioError("the folder must be inside your home folder")
    if not root.is_dir():
        raise PortfolioError(f"folder not found: {root}")
    return root


def is_busy() -> bool:
    return _lock.locked()


async def create_session_from_projects(
    raw_path: str,
    job_title: str | None = None,
    complete: Completer | None = None,
) -> dict[str, Any]:
    root = resolve_root(raw_path)
    complete = complete or _default_complete
    async with _lock:
        scan = await asyncio.to_thread(scan_portfolio, root)
        if scan.repo_count == 0:
            raise PortfolioError(f"no projects found in {root}")
        summary, in_tok, out_tok = await complete(
            PORTFOLIO_SYSTEM,
            portfolio_user_prompt(scan.root, scan.repo_count, scan.text),
            SUMMARY_MAX_TOKENS,
        )
        summary = summary.strip()
        if not summary:
            raise RuntimeError("the model returned an empty summary")

        session_id = str(uuid.uuid4())
        await upsert_session(
            session_id,
            job_title=(job_title or "").strip() or DEFAULT_JOB_TITLE,
            company=f"Portfolio · {date.today().isoformat()}",
            language="en",
            extra_instructions=summary,
            interview_type="mixed",
        )
        model = claude_usage_model(settings.project_brief_model)
        try:
            await log_usage(
                session_id=session_id,
                kind="portfolio_summary",
                provider="claude",
                model=model,
                input_tokens=in_tok or None,
                output_tokens=out_tok or None,
                cost_usd=_cost(model, in_tok, out_tok) if in_tok else None,
            )
        except Exception as exc:  # usage logging must never fail the session
            log.warning("portfolio.usage_log_failed", error=str(exc))
        log.info("portfolio.session_created", session_id=session_id, repos=scan.repo_count)
        return {
            "session_id": session_id,
            "repo_count": scan.repo_count,
            "root": scan.root,
            "session": await get_session(session_id),
        }
