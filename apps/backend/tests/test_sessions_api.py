"""Sessions overview and fork."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api import sessions as sessions_api
from app.db import append_qa, list_qa, log_usage
from app.main import app
from app.settings import settings
from tests.fake_redis import install_fake_redis


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(settings, "sqlite_path", str(tmp_path / "test.db"))
    monkeypatch.setattr(settings, "session_audio_minute_limit", 120)

    async def audio(ids: list[str]) -> dict[str, float]:
        return {sid: 30.0 for sid in ids if sid == "busy"}

    monkeypatch.setattr(sessions_api, "audio_minutes_by_session", audio)
    with TestClient(app) as c:
        yield c


def _create(client: Any, session_id: str, **fields: Any) -> None:
    res = client.post("/api/sessions", json={"session_id": session_id, **fields})
    assert res.status_code == 200


def test_overview_reports_usage_per_session(client: Any) -> None:
    _create(client, "quiet", job_title="Backend")
    _create(client, "busy", job_title="Staff Engineer", company="Acme")

    async def activity() -> None:
        await append_qa(session_id="busy", question="q", answer="a", provider="claude")
        await log_usage(
            session_id="busy",
            kind="answer",
            provider="claude",
            model="m",
            input_tokens=10,
            output_tokens=5,
        )

    asyncio.run(activity())
    body = client.get("/api/sessions/overview").json()
    assert body["audio_minutes_limit"] == 120.0
    by_id = {s["session_id"]: s for s in body["sessions"]}
    assert by_id["busy"]["qa_count"] == 1
    assert by_id["busy"]["audio_minutes_used"] == 30.0
    assert by_id["quiet"]["qa_count"] == 0
    assert by_id["quiet"]["audio_minutes_used"] == 0.0
    # Most recently active first.
    assert body["sessions"][0]["session_id"] == "busy"
    assert "resume_text" not in by_id["busy"]


def test_fork_keeps_setup_and_projects(client: Any) -> None:
    _create(client, "old", job_title="Staff Engineer", company="Acme", interview_type="mixed")
    project = client.post("/api/projects", json={"name": "Friday"}).json()["project"]
    client.put("/api/sessions/old/projects", json={"project_ids": [project["id"]]})

    new_id = client.post("/api/sessions/old/fork").json()["session_id"]
    assert new_id != "old"
    detail = client.get(f"/api/sessions/{new_id}").json()["session"]
    assert detail["job_title"] == "Staff Engineer" and detail["company"] == "Acme"
    attached = client.get(f"/api/sessions/{new_id}/projects").json()["projects"]
    assert [p["id"] for p in attached] == [project["id"]]


def test_fork_unknown_session_is_404(client: Any) -> None:
    assert client.post("/api/sessions/nope/fork").status_code == 404


# --------------------------------------------------- new session from projects


def _projects_tree(home: Path) -> Path:
    root = home / "projects"
    (root / "client" / "shop").mkdir(parents=True)
    (root / "client" / "shop" / "package.json").write_text(
        '{"name": "shop", "description": "Online store"}'
    )
    return root


def test_from_projects_creates_session_with_summary(
    client: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import portfolio_session

    monkeypatch.setenv("HOME", str(tmp_path))
    root = _projects_tree(tmp_path)
    seen: dict[str, str] = {}

    async def fake_complete(system: str, user: str, max_tokens: int) -> tuple[str, int, int]:
        seen["user"] = user
        return "  Portfolio: shop — an online store.  ", 100, 50

    monkeypatch.setattr(portfolio_session, "_default_complete", fake_complete)
    res = client.post(
        "/api/sessions/from-projects", json={"path": str(root), "job_title": "Staff Engineer"}
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["repo_count"] == 1
    assert "Online store" in seen["user"]
    session = client.get(f"/api/sessions/{body['session_id']}").json()["session"]
    assert session["extra_instructions"] == "Portfolio: shop — an online store."
    assert session["job_title"] == "Staff Engineer"
    assert session["company"].startswith("Portfolio · ")


def test_from_projects_rejects_folder_outside_home(
    client: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    res = client.post("/api/sessions/from-projects", json={"path": str(tmp_path)})
    assert res.status_code == 400
    assert "home" in res.json()["detail"]


def test_from_projects_model_failure_saves_nothing(
    client: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import portfolio_session

    monkeypatch.setenv("HOME", str(tmp_path))
    root = _projects_tree(tmp_path)

    async def broken(system: str, user: str, max_tokens: int) -> tuple[str, int, int]:
        raise RuntimeError("no Claude credential configured")

    monkeypatch.setattr(portfolio_session, "_default_complete", broken)
    res = client.post("/api/sessions/from-projects", json={"path": str(root)})
    assert res.status_code == 502
    assert client.get("/api/sessions").json()["sessions"] == []


# -------------------------------------------------------------------- delete


def test_delete_removes_only_that_session(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = install_fake_redis(monkeypatch)
    fake.store = {"session:gone:transcript": "x", "session:gone2:transcript": "y"}
    project = client.post("/api/projects", json={"name": "Friday"}).json()["project"]
    for sid in ("gone", "gone2"):
        _create(client, sid, job_title="Backend")
        client.put(f"/api/sessions/{sid}/projects", json={"project_ids": [project["id"]]})
        asyncio.run(append_qa(session_id=sid, question="q", answer="a", provider="claude"))

    assert client.delete("/api/sessions/gone").status_code == 200

    assert client.get("/api/sessions/gone").status_code == 404
    assert asyncio.run(list_qa("gone", limit=10)) == []
    assert len(asyncio.run(list_qa("gone2", limit=10))) == 1
    assert list(fake.store) == ["session:gone2:transcript"]
    # The project itself stays in the library, still attached to the other one.
    attached = client.get("/api/sessions/gone2/projects").json()["projects"]
    assert [p["id"] for p in attached] == [project["id"]]
    assert client.get("/api/sessions/gone/projects").json()["projects"] == []


def test_delete_unknown_session_is_404(client: Any) -> None:
    assert client.delete("/api/sessions/nope").status_code == 404


def test_export_includes_old_transcripts(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import redis_client

    _create(client, "old", job_title="Backend")

    class Lists:
        async def lrange(self, key: str, start: int, end: int) -> list[str]:
            assert key == "session:old:transcript"
            return ['{"text": "said long ago", "timestamp": 1000}']

    async def get_redis() -> Any:
        return Lists()

    monkeypatch.setattr(redis_client, "get_redis", get_redis)
    assert "said long ago" in client.get("/api/sessions/old/export").text
