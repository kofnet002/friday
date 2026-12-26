"""Portfolio scan: find repos under a folder and collect what each one is."""

from __future__ import annotations

import json
from pathlib import Path

from app.services.portfolio_scan import find_repos, scan_portfolio


def _repo(root: Path, rel: str, **files: str) -> Path:
    d = root / rel
    d.mkdir(parents=True)
    for name, text in files.items():
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return d


def test_finds_repos_one_and_two_levels_deep(tmp_path: Path) -> None:
    _repo(tmp_path, "solo", **{"package.json": "{}"})
    _repo(tmp_path, "client/app-one", **{"README.md": "# One"})
    _repo(tmp_path, "client/app-two", **{"pyproject.toml": ""})
    _repo(tmp_path, "client/node_modules/dep", **{"package.json": "{}"})
    _repo(tmp_path, ".hidden/thing", **{"package.json": "{}"})
    _repo(tmp_path, "client/app-one.worktrees/feat-x", **{"package.json": "{}"})
    (tmp_path / "empty-group" / "nothing").mkdir(parents=True)

    found = sorted(str(p.relative_to(tmp_path)) for p in find_repos(tmp_path))
    assert found == ["client/app-one", "client/app-two", "solo"]


def test_repo_marker_stops_descent(tmp_path: Path) -> None:
    # A monorepo's own apps/ folder is not a separate repo.
    _repo(tmp_path, "mono", **{"package.json": "{}", "apps/web/package.json": "{}"})
    found = [str(p.relative_to(tmp_path)) for p in find_repos(tmp_path)]
    assert found == ["mono"]


def test_scan_collects_package_readme_and_apps(tmp_path: Path) -> None:
    pkg = {
        "name": "lendery",
        "description": "Microfinance system",
        "dependencies": {"next": "15", "lodash": "4"},
        "devDependencies": {"typescript": "5"},
    }
    _repo(
        tmp_path,
        "play/lendery",
        **{
            "package.json": json.dumps(pkg),
            "README.md": "# Lendery\n\nSavings and loans. API_KEY=supersecretvalue123\n",
            "apps/api/x.ts": "",
            "apps/admin/x.ts": "",
        },
    )
    scan = scan_portfolio(tmp_path)
    assert scan.repo_count == 1
    text = scan.text
    assert "play/lendery" in text
    assert "Microfinance system" in text
    assert "next" in text and "typescript" in text and "lodash" not in text
    assert "admin, api" in text
    assert "Savings and loans" in text
    assert "supersecretvalue123" not in text  # redacted before it leaves the machine


def test_scan_truncates_to_budget(tmp_path: Path) -> None:
    for i in range(30):
        _repo(tmp_path, f"r{i:02d}", **{"README.md": "x" * 5000})
    scan = scan_portfolio(tmp_path, max_chars=20_000)
    assert len(scan.text) <= 20_000 + 200
    assert scan.repo_count == 30
