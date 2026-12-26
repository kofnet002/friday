"""Interview preparation: job fit, practice questions and session review.

Each is one model call that returns JSON, checked before it is saved."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, TypeVar

import aiosqlite
from pydantic import BaseModel, Field, ValidationError

from app.db import _db_path, get_session, get_session_projects, list_qa, log_usage
from app.logging import log
from app.prompts.coach import (
    JOB_FIT_SYSTEM,
    PRACTICE_QUESTION_SYSTEM,
    PRACTICE_SCORE_SYSTEM,
    REVIEW_SYSTEM,
    tagged,
)
from app.services.claude_api import claude_usage_model
from app.services.project_brief import _complete as _default_complete
from app.services.project_context import find_session_code
from app.services.usage import _cost
from app.settings import settings
from app.transcripts import recent_transcript_entries

MAX_JOB_CHARS = 20_000
MAX_REVIEW_CHARS = 120_000
MAX_TOKENS = 5_000


class CoachError(ValueError):
    """Nothing to work from — maps to a 400."""


class SessionMissing(LookupError):
    """Maps to a 404."""


class FitProject(BaseModel):
    name: str
    why: str
    points: list[str] = Field(default_factory=list)


class FitGap(BaseModel):
    requirement: str
    say: str


class JobFit(BaseModel):
    role_focus: str
    projects: list[FitProject] = Field(default_factory=list)
    gaps: list[FitGap] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)


class PracticeQuestion(BaseModel):
    question: str = Field(min_length=5)
    topic: str = ""


class PracticeScore(BaseModel):
    score: int = Field(ge=1, le=10)
    verdict: str
    good: list[str] = Field(default_factory=list)
    improve: list[str] = Field(default_factory=list)
    better_answer: str = ""


class WeakAnswer(BaseModel):
    question: str
    problem: str
    better: str


class StudyTopic(BaseModel):
    topic: str
    why: str
    how: str


class Review(BaseModel):
    summary: str
    strengths: list[str] = Field(default_factory=list)
    weak: list[WeakAnswer] = Field(default_factory=list)
    study: list[StudyTopic] = Field(default_factory=list)


T = TypeVar("T", bound=BaseModel)


async def _ask(session_id: str, kind: str, system: str, user: str, shape: type[T]) -> T:
    """One call, retried once if the reply isn't the JSON we asked for."""
    model = claude_usage_model(settings.project_brief_model)
    problem = ""
    for _ in range(2):
        text, in_tok, out_tok = await _default_complete(system, user, MAX_TOKENS)
        try:
            await log_usage(
                session_id=session_id,
                kind=kind,
                provider="claude",
                model=model,
                input_tokens=in_tok or None,
                output_tokens=out_tok or None,
                cost_usd=_cost(model, in_tok, out_tok) if in_tok else None,
            )
        except Exception as exc:
            log.warning("coach.usage_log_failed", error=str(exc))
        found = re.search(r"\{.*\}", text, re.S)
        try:
            return shape.model_validate_json(found.group(0) if found else "")
        except ValidationError as exc:
            problem = str(exc)[:300]
            log.warning("coach.bad_reply", kind=kind, error=problem)
    raise RuntimeError("the model did not return a usable result")


async def _session(session_id: str) -> dict[str, Any]:
    row = await get_session(session_id)
    if row is None:
        raise SessionMissing("session not found")
    return row


async def _background(row: dict[str, Any]) -> str:
    """What is known about the candidate; empty when nothing is saved."""
    projects = await get_session_projects(row["session_id"])
    briefs = "\n\n".join(f"## {p['name']}\n{p['brief']}" for p in projects if p.get("brief"))
    return tagged(
        resume=row.get("resume_text"),
        portfolio=row.get("extra_instructions"),
        project_briefs=briefs[:60_000],
        project_names=", ".join(p["name"] for p in projects),
    )


def _load(raw: str | None) -> dict[str, Any] | None:
    return json.loads(raw) if raw else None


# ----------------------------------------------------------------- job fit


async def tailor_to_job(session_id: str, job_description: str) -> dict[str, Any]:
    row = await _session(session_id)
    job = job_description.strip()[:MAX_JOB_CHARS]
    if len(job) < 40:
        raise CoachError("paste the job description first")
    background = await _background(row)
    if not background:
        raise CoachError("add a resume, projects or a portfolio summary first")
    fit = await _ask(
        session_id,
        "job_fit",
        JOB_FIT_SYSTEM,
        f"{tagged(job_description=job)}\n\n{background}",
        JobFit,
    )
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            "UPDATE sessions SET job_description = ?, tailoring_json = ? WHERE session_id = ?",
            (job, fit.model_dump_json(), session_id),
        )
        await db.commit()
    return fit.model_dump()


async def clear_job(session_id: str) -> None:
    await _session(session_id)
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            "UPDATE sessions SET job_description = NULL, tailoring_json = NULL "
            "WHERE session_id = ?",
            (session_id,),
        )
        await db.commit()


async def saved_job(session_id: str) -> dict[str, Any]:
    row = await get_session(session_id) or {}
    return {
        "job_description": row.get("job_description"),
        "fit": _load(row.get("tailoring_json")),
    }


def job_fit_text(raw: str | None) -> str | None:
    """The saved fit as prompt text for live answers. Same input, same text,
    so the cached system prompt stays valid all session."""
    try:
        fit = JobFit.model_validate_json(raw or "")
    except ValidationError:
        return None
    lines = [f"What this role is about: {fit.role_focus}"]
    if fit.projects:
        lines.append("Prefer these projects as examples:")
        lines += [f"- {p.name}: {p.why} {'; '.join(p.points)}" for p in fit.projects]
    if fit.gaps:
        lines.append("Known gaps. Be honest about them and never claim the experience:")
        lines += [f"- {g.requirement}: {g.say}" for g in fit.gaps]
    return "\n".join(lines)


# ---------------------------------------------------------------- practice


async def practice_history(session_id: str, limit: int = 50) -> list[dict[str, Any]]:
    async with aiosqlite.connect(_db_path()) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, question, topic, answer, score, feedback_json, created_at "
            "FROM practice_attempts WHERE session_id = ? ORDER BY created_at DESC LIMIT ?",
            (session_id, limit),
        ) as cursor:
            rows = [dict(r) for r in await cursor.fetchall()]
    for r in rows:
        r["feedback"] = _load(r.pop("feedback_json"))
    return rows


async def practice_question(session_id: str, skip: list[str] | None = None) -> dict[str, Any]:
    row = await _session(session_id)
    background = await _background(row)
    if not background:
        raise CoachError("add a resume, projects or a portfolio summary first")
    asked = [a["question"] for a in await practice_history(session_id)] + (skip or [])
    # Rotate through the attached projects so practice covers all of them.
    projects = await get_session_projects(session_id)
    code = ""
    if projects:
        focus = projects[len(asked) % len(projects)]["name"]
        refs = await find_session_code(session_id, f"{focus} service handler create process")
        code = "\n\n".join(f"{r.root}/{r.path}\n{r.code}" for r in refs)
    user = "\n\n".join(
        x
        for x in (
            background,
            tagged(
                job=job_fit_text(row.get("tailoring_json")),
                code=code,
                already_asked="\n".join(f"- {q}" for q in asked[:40]),
            ),
        )
        if x
    )
    result = await _ask(
        session_id, "practice_question", PRACTICE_QUESTION_SYSTEM, user, PracticeQuestion
    )
    return result.model_dump()


async def score_answer(
    session_id: str, question: str, answer: str, topic: str = ""
) -> dict[str, Any]:
    row = await _session(session_id)
    if len(answer.split()) < 3:
        raise CoachError("say or type an answer first")
    refs = await find_session_code(session_id, question)
    user = "\n\n".join(
        x
        for x in (
            await _background(row),
            tagged(
                code="\n\n".join(f"{r.root}/{r.path}\n{r.code}" for r in refs),
                question=question,
                answer=answer,
            ),
        )
        if x
    )
    result = await _ask(session_id, "practice_score", PRACTICE_SCORE_SYSTEM, user, PracticeScore)
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            "INSERT INTO practice_attempts "
            "(session_id, question, topic, answer, score, feedback_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                question,
                topic,
                answer,
                result.score,
                result.model_dump_json(),
                time.time(),
            ),
        )
        await db.commit()
    return result.model_dump()


# ------------------------------------------------------------------ review


async def saved_review(session_id: str) -> dict[str, Any]:
    qa = await list_qa(session_id, limit=500)
    async with (
        aiosqlite.connect(_db_path()) as db,
        db.execute(
            "SELECT review_json, qa_count, created_at FROM session_reviews WHERE session_id = ?",
            (session_id,),
        ) as cursor,
    ):
        row = await cursor.fetchone()
    if row is None:
        return {"review": None}
    return {
        "review": _load(row[0]),
        "created_at": row[2],
        "outdated": len(qa) != row[1],  # questions were answered since
    }


async def review_session(session_id: str) -> dict[str, Any]:
    await _session(session_id)
    qa, spoken = await asyncio.gather(
        list_qa(session_id, limit=500),
        recent_transcript_entries(session_id, float("inf")),
    )
    if not qa:
        raise CoachError("this session has no answered questions to review")
    # Newest first from the database; read it in order, and when a session is
    # too long keep the latest part.
    pairs = "\n\n".join(f"Q: {r['question']}\nSuggested: {r['answer']}" for r in reversed(qa))
    said = "\n".join(str(e["text"]) for e in spoken if e.get("source") == "candidate")
    user = tagged(qa=pairs[-MAX_REVIEW_CHARS:], candidate_said=said[-MAX_REVIEW_CHARS:])
    result = await _ask(session_id, "session_review", REVIEW_SYSTEM, user, Review)
    async with aiosqlite.connect(_db_path()) as db:
        await db.execute(
            "INSERT OR REPLACE INTO session_reviews "
            "(session_id, review_json, qa_count, created_at) VALUES (?, ?, ?, ?)",
            (session_id, result.model_dump_json(), len(qa), time.time()),
        )
        await db.commit()
    return await saved_review(session_id)
