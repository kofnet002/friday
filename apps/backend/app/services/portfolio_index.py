"""Turn scanned repos into library projects whose code can be cited.

No model calls. Whole repos are too big to keep (35 of them came to ~180 MB
of code), so each contributes the files its recent commits touched most:
that is the code the candidate worked on and will be asked about."""

from __future__ import annotations

import asyncio
import subprocess
import uuid
from collections import Counter
from pathlib import Path

from app.db import (
    create_project,
    delete_project_source,
    list_project_sources,
    projects_by_folder,
    set_project_repo,
)
from app.logging import log
from app.services.code_search import TEST_PATH
from app.services.context_sources import Ingested, IngestError
from app.services.context_sources.code_index import (
    CODE_EXTENSIONS,
    MAX_FILE_BYTES,
    SKIP_NAMES,
    CodeChunk,
    chunk_files,
)
from app.services.context_sources.folder import _is_secret, _walk, ingest_folder
from app.services.portfolio_scan import Repo
from app.services.project_sources import store_source

MAX_REPO_CODE_BYTES = 1_500_000
RECENT_COMMITS = 400
# Config and styling match keywords but never answer "how did you build X".
_CODE = CODE_EXTENSIONS - {".css", ".scss", ".toml", ".yaml", ".yml", ".sh"}


def _git_paths(root: Path, *args: str) -> list[str]:
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "-C", str(root), *args, "-z"],  # noqa: S607
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return [p.strip("\n") for p in out.stdout.decode(errors="replace").split("\0") if p.strip()]


def pick_code_files(root: Path, max_bytes: int = MAX_REPO_CODE_BYTES) -> list[Path]:
    """Source files (no tests, nothing git-ignored), most-worked-on first,
    until `max_bytes` is reached."""
    if (root / ".git").exists():
        names = _git_paths(root, "ls-files", "--cached", "--others", "--exclude-standard")
        # The path guard drops links and names that climb out of the repo.
        files = [root / n for n in names]
        touched = Counter(
            _git_paths(root, "log", f"-{RECENT_COMMITS}", "--name-only", "--format=", "--relative")
        )
    else:
        files, touched = _walk(root, limit=30_000), Counter()

    sized: list[tuple[int, str, Path, int]] = []
    for f in files:
        rel = f.relative_to(root).as_posix()
        if (
            f.suffix.lower() not in _CODE
            or f.name in SKIP_NAMES
            or f.name.endswith(".d.ts")
            or f.is_symlink()
            or _is_secret(f)
            or TEST_PATH.search(rel)
            or any(part in {"node_modules", "vendor", "dist", "build"} for part in f.parts)
        ):
            continue
        try:
            size = f.stat().st_size
        except OSError:
            continue
        if 0 < size <= MAX_FILE_BYTES:
            sized.append((-touched[rel], rel, f, size))
    sized.sort()
    picked: list[Path] = []
    total = 0
    for _, _, f, size in sized:
        if total + size > max_bytes:
            break
        picked.append(f)
        total += size
    return picked


def _read_repo(root: Path) -> tuple[Ingested, list[CodeChunk]]:
    return ingest_folder(str(root)), chunk_files(root, pick_code_files(root))


async def index_repos(repos: list[Repo]) -> list[str]:
    """Project ids for `repos`, re-reading only those whose fingerprint
    changed. A folder the user already added by hand is reused untouched.
    One unreadable repo never fails the rest."""
    known = await projects_by_folder()
    ids: list[str] = []
    indexed = 0
    for repo in repos:
        path = str(repo.path)
        have = known.get(path)
        if have and (not have["repo_path"] or have["repo_fingerprint"] == repo.fingerprint):
            ids.append(have["id"])
            continue
        try:
            item, chunks = await asyncio.to_thread(_read_repo, repo.path)
            project_id = have["id"] if have else uuid.uuid4().hex
            old = await list_project_sources(project_id) if have else []
            if not have:
                await create_project(project_id, repo.path.name, None)
            await set_project_repo(project_id, path, None)
            await store_source(project_id, "folder", item, path, chunks)
            for source in old:
                if source["kind"] == "folder" and source["origin"] == path:
                    await delete_project_source(project_id, source["id"])
            # Last, so an interrupted run is redone next time.
            await set_project_repo(project_id, path, repo.fingerprint)
        except (IngestError, OSError) as exc:
            log.warning("portfolio.index_failed", repo=repo.name, error=str(exc))
            continue
        ids.append(project_id)
        indexed += 1
    log.info("portfolio.indexed", repos=len(ids), reread=indexed)
    return ids
