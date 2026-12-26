"""Create a session whose context is a fresh scan of a projects folder.

Scan (files only) → one model call writes the portfolio summary → a new
session is saved with it as the extra instructions and the repos attached.
A rescan sends only the repos that changed, and makes no model call when
none did. No session is saved when the scan or the model call fails."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import date
from pathlib import Path
from typing import Any

from app.db import (
    get_portfolio_scan,
    get_session,
    log_usage,
    save_portfolio_scan,
    set_session_projects,
    upsert_session,
)
from app.logging import log
from app.prompts.portfolio import (
    PORTFOLIO_SYSTEM,
    PORTFOLIO_UPDATE_SYSTEM,
    portfolio_update_prompt,
    portfolio_user_prompt,
)
from app.services.claude_api import claude_usage_model
from app.services.portfolio_index import index_repos
from app.services.portfolio_scan import PortfolioScan, scan_portfolio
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


async def _summarise(scan: PortfolioScan, complete: Completer) -> tuple[str, int, int, int]:
    """(summary, repos sent to the model, input tokens, output tokens)."""
    prints = {r.name: r.fingerprint for r in scan.repos}
    last = await get_portfolio_scan(scan.root)
    old: dict[str, str] = json.loads(last["fingerprints_json"]) if last else {}
    changed = [r for r in scan.repos if old.get(r.name) != r.fingerprint]
    removed = sorted(set(old) - set(prints))
    if last and not changed and not removed:
        return str(last["summary"]), 0, 0, 0
    # Past half the folder, a fresh summary is about as cheap and reads better.
    if last and len(changed) + len(removed) <= len(scan.repos) / 2:
        system = PORTFOLIO_UPDATE_SYSTEM
        user = portfolio_update_prompt(
            str(last["summary"]), "\n\n".join(r.text for r in changed), removed
        )
    else:
        changed = scan.repos
        system = PORTFOLIO_SYSTEM
        user = portfolio_user_prompt(scan.root, scan.repo_count, scan.text)
    summary, in_tok, out_tok = await complete(system, user, SUMMARY_MAX_TOKENS)
    summary = summary.strip()
    if not summary:
        raise RuntimeError("the model returned an empty summary")
    await save_portfolio_scan(scan.root, json.dumps(prints), summary)
    return summary, len(changed), in_tok, out_tok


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
        summary, sent, in_tok, out_tok = await _summarise(scan, complete)
        project_ids = await index_repos(scan.repos)

        session_id = str(uuid.uuid4())
        await upsert_session(
            session_id,
            job_title=(job_title or "").strip() or DEFAULT_JOB_TITLE,
            company=f"Portfolio · {date.today().isoformat()}",
            language="en",
            extra_instructions=summary,
            interview_type="mixed",
        )
        await set_session_projects(session_id, project_ids)
        model = claude_usage_model(settings.project_brief_model)
        try:
            if sent or in_tok:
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
        log.info("portfolio.session_created", session_id=session_id, repos=scan.repo_count, sent=sent)
        return {
            "session_id": session_id,
            "repo_count": scan.repo_count,
            "changed_count": sent,
            "root": scan.root,
            "session": await get_session(session_id),
        }
