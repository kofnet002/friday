"""Load the project context a session's live answers should carry."""

from __future__ import annotations

import re
from typing import Any

from app.db import get_session_projects, list_project_sources
from app.logging import log
from app.prompts.answer_generation import CodeRef, ProjectContext
from app.services.code_search import find_code_refs
from app.settings import settings


def _raw_text(sources: list[dict[str, Any]]) -> str:
    return "\n\n".join(f"### {s['title']} ({s['kind']})\n{s['raw_text']}" for s in sources)


async def load_project_contexts(session_id: str | None) -> tuple[ProjectContext, ...]:
    """Briefs for every attached project; raw source text too, but only when
    ALL attached projects' sources fit `project_raw_budget_chars` together.
    All-or-nothing keeps the system prompt identical across questions in a
    session (prompt caching) and avoids one project crowding out another.

    A project with no brief yet falls back to raw text if it fits the budget
    on its own, so a freshly added project is still usable before its brief
    is generated."""
    if not session_id:
        return ()
    try:
        projects = await get_session_projects(session_id)
        if not projects:
            return ()
        sources = {p["id"]: await list_project_sources(p["id"], with_text=True) for p in projects}
    except Exception as exc:  # never block a live answer on this
        log.warning("project_context.load_failed", session_id=session_id, error=str(exc))
        return ()

    # Scanned repos without a brief are searched for code (find_session_code)
    # but not pasted in: dozens of them would swamp the prompt, and the
    # portfolio summary already describes them.
    projects = [p for p in projects if p.get("brief") or not p.get("repo_path")]
    sources = {p["id"]: sources[p["id"]] for p in projects}

    budget = settings.project_raw_budget_chars
    total_raw = sum(s["chars"] for rows in sources.values() for s in rows)
    include_all_raw = total_raw <= budget

    out: list[ProjectContext] = []
    for p in projects:
        rows = sources[p["id"]]
        # Any existing brief is used — including while a regeneration is
        # running or after one failed (the previous brief is still valid).
        brief = p.get("brief") or None
        raw: str | None = None
        if rows and (include_all_raw or (not brief and sum(s["chars"] for s in rows) <= budget)):
            raw = _raw_text(rows)
        if brief or raw:
            out.append(
                ProjectContext(name=p["name"], brief=brief, raw_text=raw, project_id=p["id"])
            )
    return tuple(out)


def project_keyterm_text(contexts: tuple[ProjectContext, ...]) -> str:
    """Text to mine for speech-recognition key terms (names, libraries)."""
    return "\n".join(f"{c.name}\n{c.brief or ''}" for c in contexts)


# Words in repo names that don't identify the product.
_GENERIC_NAME = frozenset(
    """backend frontend landing website client server mobile admin portal dashboard
    monorepo platform service services project starter template web app api test demo
    main core page shop store site project projects feature features""".split()
)
_NAME_PART = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])")


def named_projects(projects: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """Projects that `text` mentions. Speech recognition splits names, so
    "my harbor" and "harbor" both find myHarbor."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    vocabulary, squashed = set(words), "".join(words)
    out = []
    for p in projects:
        parts = [w.lower() for w in _NAME_PART.findall(p["name"])]
        distinct = {w for w in parts if len(w) >= 5 and w not in _GENERIC_NAME}
        whole = "".join(parts)
        if len(whole) >= 4 and whole not in _GENERIC_NAME:
            distinct.add(whole)  # a short name such as Vurm, said as its own word
        if distinct & vocabulary or (
            len(whole) >= 6 and whole not in _GENERIC_NAME and whole in squashed
        ):
            out.append(p)
    return out


def without_names(text: str, projects: list[dict[str, Any]]) -> str:
    """`text` minus the project names. Inside its own repo a name is on every
    import line, so searching for it buries the code that was asked about."""
    for p in projects:
        parts = _NAME_PART.findall(p["name"])
        text = re.sub(r"[\s_-]*".join(map(re.escape, parts)), " ", text, flags=re.I)
        for part in parts:
            if len(part) >= 5 and part.lower() not in _GENERIC_NAME:
                text = re.sub(rf"\b{re.escape(part)}\b", " ", text, flags=re.I)
    return text


async def has_scanned_code(session_id: str | None) -> bool:
    if not session_id:
        return False
    try:
        return any(p.get("repo_path") for p in await get_session_projects(session_id))
    except Exception as exc:  # never block a live answer on this
        log.warning("project_context.code_failed", session_id=session_id, error=str(exc))
        return False


async def find_session_code(
    session_id: str | None,
    question: str,
    *,
    contexts: tuple[ProjectContext, ...] = (),
    thread: str = "",
    transcript: str = "",
) -> tuple[CodeRef, ...]:
    """Code for a live question: from the projects in the prompt, plus any
    scanned repo being talked about. A repo nobody named is left out, since a
    keyword match in an unrelated codebase only misleads the answer."""
    if not session_id:
        return ()
    ids = [c.project_id for c in contexts if c.project_id]
    try:
        attached = await get_session_projects(session_id)
    except Exception as exc:  # never block a live answer on this
        log.warning("project_context.code_failed", session_id=session_id, error=str(exc))
        attached = []
    query = question
    if named := named_projects(attached, question) or named_projects(attached, thread):
        # Asked about by name: code from any other project would crowd it out.
        ids = [p["id"] for p in named]
        query = without_names(question, named)
    else:
        scanned = [p for p in attached if p.get("repo_path") and p["id"] not in ids]
        ids += [p["id"] for p in named_projects(scanned, transcript)]
    return await find_code_refs(
        ids,
        query,
        hints="\n".join(
            f"{c.brief or ''}\n{c.raw_text or ''}" for c in contexts if c.project_id in ids
        ),
    )
