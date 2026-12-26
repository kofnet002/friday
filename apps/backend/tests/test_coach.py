"""Job fit, practice and session review, with the model faked."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import append_qa
from app.main import app
from app.prompts.answer_generation import AnswerContext, answer_system_prompt
from app.services import coach
from app.transcripts import append_transcript

JOB = "We need a senior engineer with Kubernetes and payments experience in Python."
FIT = {
    "role_focus": "Payments platform",
    "projects": [{"name": "Zephyr", "why": "Real payments work", "points": ["Ledger"]}],
    "gaps": [{"requirement": "Kubernetes", "say": "I have used ECS."}],
    "questions": ["How did you reconcile?"],
}


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        c.post(
            "/api/sessions",
            json={"session_id": "s", "extra_instructions": "Built Zephyr, a payments app."},
        )
        yield c


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Replies to hand out in order; prompts are appended after them."""
    replies: list[Any] = []
    prompts: list[str] = []

    async def fake(system: str, user: str, max_tokens: int) -> tuple[str, int, int]:
        prompts.append(user)
        reply = replies.pop(0)
        return (reply if isinstance(reply, str) else json.dumps(reply)), 10, 5

    monkeypatch.setattr(coach, "_default_complete", fake)
    return [replies, prompts]


def test_job_fit_is_saved_used_and_carried_to_new_sessions(client: Any, model: Any) -> None:
    model[0].append("Here you go:\n```json\n" + json.dumps(FIT) + "\n```")
    res = client.post("/api/sessions/s/job", json={"job_description": JOB})
    assert res.status_code == 200, res.text
    assert "payments app" in model[1][0] and JOB in model[1][0]
    fork = client.post("/api/sessions/s/fork").json()["session_id"]
    assert client.get(f"/api/sessions/{fork}/job").json()["fit"]["projects"][0]["name"] == "Zephyr"

    text = coach.job_fit_text(json.dumps(FIT))
    prompt = answer_system_prompt(AnswerContext(job_fit=text))
    assert "Prefer these projects" in prompt and "never claim" in prompt
    assert coach.job_fit_text(None) is None and coach.job_fit_text("junk") is None

    assert client.delete("/api/sessions/s/job").status_code == 200
    assert client.get("/api/sessions/s/job").json()["fit"] is None


def test_input_errors(client: Any, model: Any) -> None:
    assert client.post("/api/sessions/s/job", json={"job_description": "x"}).status_code == 400
    assert client.post("/api/sessions/no/job", json={"job_description": JOB}).status_code == 404
    client.post("/api/sessions", json={"session_id": "bare"})
    assert client.post("/api/sessions/bare/job", json={"job_description": JOB}).status_code == 400
    assert client.post("/api/sessions/s/review").status_code == 400
    assert model[1] == []  # none of these paid for a call


def test_bad_reply_is_retried_once_then_reported(client: Any, model: Any) -> None:
    model[0] += ["sorry", FIT]
    assert client.post("/api/sessions/s/job", json={"job_description": JOB}).status_code == 200
    model[0] += ["sorry", '{"role_focus": 3}']
    assert client.post("/api/sessions/s/job", json={"job_description": JOB}).status_code == 502
    # The failed run left the earlier result alone.
    assert client.get("/api/sessions/s/job").json()["fit"]["role_focus"] == "Payments platform"


def test_practice_round(client: Any, model: Any) -> None:
    model[0].append({"question": "How does Zephyr reconcile?", "topic": "ledger"})
    asked = client.post("/api/sessions/s/practice/question", json={"skip": ["Old one?"]}).json()
    assert "Old one?" in model[1][0]
    model[0].append({"score": 7, "verdict": "Solid", "improve": ["Mention scale"]})
    res = client.post(
        "/api/sessions/s/practice/answer", json={**asked, "answer": "We compare both sides daily."}
    )
    assert res.json()["score"] == 7
    attempts = client.get("/api/sessions/s/practice").json()["attempts"]
    assert attempts[0]["feedback"]["improve"] == ["Mention scale"]

    short = client.post("/api/sessions/s/practice/answer", json={**asked, "answer": "um"})
    assert short.status_code == 400
    model[0].append({"question": "What broke in Zephyr?", "topic": "bugs"})
    client.post("/api/sessions/s/practice/question", json={})
    assert "How does Zephyr reconcile?" in model[1][-1]  # not asked twice


def test_review_uses_what_was_said_and_notices_new_answers(client: Any, model: Any) -> None:
    async def seed(question: str) -> None:
        await append_qa(session_id="s", question=question, answer="Suggested", provider="claude")

    asyncio.run(seed("First?"))
    asyncio.run(seed("Second?"))
    for source, text in (("candidate", "I used Redis"), ("interviewer", "Moving on")):
        asyncio.run(append_transcript("s", {"text": text, "source": source, "timestamp": 1}))
    model[0].append({"summary": "Fine", "weak": [], "study": []})
    body = client.post("/api/sessions/s/review").json()
    assert body["review"]["summary"] == "Fine" and body["outdated"] is False
    prompt = model[1][0]
    assert "I used Redis" in prompt and "Moving on" not in prompt
    assert prompt.index("First?") < prompt.index("Second?")
    asyncio.run(seed("Third?"))
    assert client.get("/api/sessions/s/review").json()["outdated"] is True

    # Deleting the session deletes its preparation too.
    client.delete("/api/sessions/s")
    assert client.get("/api/sessions/s/review").json() == {"review": None}
