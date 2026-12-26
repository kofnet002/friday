"""Interview preparation endpoints: job fit, practice, session review."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Any, TypeVar

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.logging import log
from app.services import coach

router = APIRouter(prefix="/api/sessions/{session_id}")
T = TypeVar("T")


class JobPayload(BaseModel):
    job_description: str = Field(max_length=100_000)


class QuestionPayload(BaseModel):
    # Questions shown but not answered, so "another one" really is another.
    skip: list[str] = Field(default_factory=list, max_length=50)


class AnswerPayload(BaseModel):
    question: str = Field(min_length=1, max_length=4_000)
    answer: str = Field(max_length=40_000)
    topic: str = Field(default="", max_length=200)


async def _run(work: Awaitable[T]) -> T:
    try:
        return await work
    except coach.SessionMissing as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except coach.CoachError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # model or transport failure
        log.warning("coach.failed", error=str(exc))
        raise HTTPException(status_code=502, detail=str(exc)[:300]) from exc


@router.get("/job")
async def job_get(session_id: str) -> dict[str, Any]:
    return await coach.saved_job(session_id)


@router.post("/job")
async def job_tailor(session_id: str, payload: JobPayload) -> dict[str, Any]:
    return {"fit": await _run(coach.tailor_to_job(session_id, payload.job_description))}


@router.delete("/job")
async def job_clear(session_id: str) -> dict[str, Any]:
    await _run(coach.clear_job(session_id))
    return {"ok": True}


@router.get("/practice")
async def practice_list(session_id: str) -> dict[str, Any]:
    return {"attempts": await coach.practice_history(session_id)}


@router.post("/practice/question")
async def practice_ask(session_id: str, payload: QuestionPayload) -> dict[str, Any]:
    return await _run(coach.practice_question(session_id, payload.skip))


@router.post("/practice/answer")
async def practice_answer(session_id: str, payload: AnswerPayload) -> dict[str, Any]:
    return await _run(
        coach.score_answer(session_id, payload.question, payload.answer, payload.topic)
    )


@router.get("/review")
async def review_get(session_id: str) -> dict[str, Any]:
    return await coach.saved_review(session_id)


@router.post("/review")
async def review_create(session_id: str) -> dict[str, Any]:
    return await _run(coach.review_session(session_id))
