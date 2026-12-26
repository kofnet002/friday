"""Scanned repos: indexed, searched only when named, re-read only when changed."""

from __future__ import annotations

import asyncio
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

import pytest

from app.backup import backup_db
from app.db import get_session_projects, init_db, list_projects, search_code_chunks
from app.prompts.answer_generation import AnswerContext, ProjectContext, answer_system_prompt
from app.services import portfolio_index, portfolio_session
from app.services.portfolio_index import pick_code_files
from app.services.portfolio_scan import repo_fingerprint
from app.services.project_context import (
    find_session_code,
    has_scanned_code,
    load_project_contexts,
    named_projects,
)

LEDGER = "def reconcile_ledger(entries):\n" + "    total = 0\n" * 8 + "    return total\n"


def _git(repo: Path, *args: str) -> None:
    ident = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(repo), *ident, *args], check=True, capture_output=True)


def _repo(root: Path, name: str, files: dict[str, str]) -> Path:
    repo = root / name
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "one")
    return repo


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / "projects"
    _repo(root, "zephyrPay", {"README.md": "# Zephyr\nPayments", "ledger.py": LEDGER})
    _repo(root, "lendery", {"README.md": "# Lendery\nLoans", "loans.py": LEDGER})
    _repo(root, "mapwise", {"README.md": "# Mapwise\nMaps", "maps.py": LEDGER})
    return root


class Model:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def __call__(self, system: str, user: str, max_tokens: int) -> tuple[str, int, int]:
        self.prompts.append(user)
        return f"summary {len(self.prompts)}", 100, 10


def test_rescan_only_pays_for_what_changed(folder: Path) -> None:
    model = Model()

    async def scan() -> dict[str, Any]:
        return await portfolio_session.create_session_from_projects(str(folder), None, model)

    async def run() -> None:
        await init_db()
        first = await scan()
        assert first["changed_count"] == 3 and "Loans" in model.prompts[0]

        again = await scan()  # nothing changed: no model call, same summary
        assert again["changed_count"] == 0 and len(model.prompts) == 1
        assert again["session"]["extra_instructions"] == "summary 1"
        assert len(await get_session_projects(again["session_id"])) == 3
        assert len(await list_projects()) == 3  # reused, not duplicated

        (folder / "lendery/loans.py").write_text(LEDGER.replace("ledger", "repayment"))
        _git(folder / "lendery", "commit", "-qam", "two")
        third = await scan()
        assert third["changed_count"] == 1
        assert "lendery" in model.prompts[1] and "Zephyr" not in model.prompts[1]
        assert "summary 1" in model.prompts[1]
        ids = [p["id"] for p in await list_projects()]
        assert await search_code_chunks(ids, '"reconcile_repayment"', 5)
        assert len(await search_code_chunks(ids, '"reconcile_ledger"', 5)) == 2  # old copy gone

    asyncio.run(run())


def test_only_the_named_repo_is_searched(folder: Path) -> None:
    async def run() -> None:
        await init_db()
        sid = (await portfolio_session.create_session_from_projects(str(folder), None, Model()))[
            "session_id"
        ]
        refs = await find_session_code(sid, "How does Lendery reconcile the ledger?")
        assert [r.path for r in refs] == ["loans.py"]
        assert await find_session_code(sid, "How would you reconcile a ledger?") == ()
        followup = await find_session_code(
            sid, "How do you reconcile the ledger?", thread="In zephyr pay we…"
        )
        assert [r.path for r in followup] == ["ledger.py"]
        # A project with a brief, attached as well, must not take the slots.
        other = next(p for p in await get_session_projects(sid) if p["name"] == "mapwise")
        brief = ProjectContext(
            project_id=other["id"], name="mapwise", brief="Ledger: `reconcile_ledger()` in maps.py"
        )
        refs = await find_session_code(
            sid, "How does Lendery reconcile the ledger?", contexts=(brief,)
        )
        assert [r.path for r in refs] == ["loans.py"]
        # Not pasted into the prompt, but the citing rules are there.
        assert await load_project_contexts(sid) == ()
        assert await has_scanned_code(sid)
        assert "CITING CODE" in answer_system_prompt(AnswerContext(has_code=True))
        assert "CITING CODE" not in answer_system_prompt(AnswerContext())

    asyncio.run(run())


def test_backup_leaves_scanned_code_out(folder: Path) -> None:
    async def seed() -> None:
        await init_db()
        await portfolio_session.create_session_from_projects(str(folder), None, Model())

    asyncio.run(seed())
    copy = backup_db()
    assert copy is not None
    with sqlite3.connect(copy) as db:
        assert db.execute("SELECT COUNT(*) FROM project_code_fts").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 3
        fingerprints = db.execute("SELECT DISTINCT repo_fingerprint FROM projects").fetchall()
        assert fingerprints == [(None,)]


def test_names_are_matched_as_spoken() -> None:
    projects = [{"name": n} for n in ("myHarbor", "acmepay-backend", "voyago-monorepo", "Vurm")]

    def names(text: str) -> list[str]:
        return [p["name"] for p in named_projects(projects, text)]

    assert names("Tell me about my harbor") == ["myHarbor"]
    assert names("How does Vurm score risk?") == ["Vurm"]
    assert names("the Voyago booking flow") == ["voyago-monorepo"]
    assert names("what is your backend experience with a monorepo?") == []


def test_a_projects_own_name_does_not_steer_the_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    imports = "".join(f"from zephyr.mod{i} import zephyr_{i}\n" for i in range(12))
    login = "def login(email, password):\n" + "    check(password)\n" * 8
    _repo(
        tmp_path / "projects",
        "zephyrPay",
        {"README.md": "# Zephyr", "app.py": imports, "login.py": login},
    )

    async def run() -> None:
        await init_db()
        res = await portfolio_session.create_session_from_projects(
            str(tmp_path / "projects"), None, Model()
        )
        refs = await find_session_code(res["session_id"], "In zephyr pay, how do people sign in?")
        assert [r.path for r in refs] == ["login.py"]

    asyncio.run(run())


def test_code_files_exclude_tests_secrets_and_ignored(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        "r",
        {
            ".gitignore": "ignored.py\n",
            "busy.py": "a = 1\n",
            "quiet.py": "b = 1\n",
            "tests/test_busy.py": "c = 1\n",
            "secrets.pem": "x",
            "style.css": "a{}",
        },
    )
    (repo / "ignored.py").write_text("d = 1\n")
    (repo / "busy.py").write_text("a = 2\n")
    _git(repo, "commit", "-qam", "two")
    assert [f.name for f in pick_code_files(repo)] == ["busy.py", "quiet.py"]
    assert [f.name for f in pick_code_files(repo, max_bytes=6)] == ["busy.py"]


def test_fingerprint_sees_uncommitted_edits(tmp_path: Path) -> None:
    repo = _repo(tmp_path, "r", {"a.py": "a = 1\n"})
    before = repo_fingerprint(repo)
    assert repo_fingerprint(repo) == before
    (repo / "a.py").write_text("a = 22\n")
    assert repo_fingerprint(repo) != before


def test_one_bad_repo_does_not_stop_the_rest(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = portfolio_index._read_repo

    def read(root: Path) -> Any:
        if root.name == "mapwise":
            raise OSError("unreadable")
        return real(root)

    monkeypatch.setattr(portfolio_index, "_read_repo", read)

    async def run() -> None:
        await init_db()
        res = await portfolio_session.create_session_from_projects(str(folder), None, Model())
        names = [p["name"] for p in await get_session_projects(res["session_id"])]
        assert names == ["lendery", "zephyrPay"]

    asyncio.run(run())
