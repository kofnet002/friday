"""Scan a projects folder into a compact digest of what each repo is.

Feeds "New session from projects": the digest goes to one model call that
writes the session's portfolio summary. No model here, only files: each
repo's package.json, README/CLAUDE.md opening, apps/ folders and last commit
date. Text is redacted before it is returned, so nothing secret-shaped is
sent to the model."""

from __future__ import annotations

import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from app.services.context_sources.folder import _walk
from app.services.context_sources.redact import redact

# Any of these makes a folder a repo, and the scan does not descend into it.
REPO_MARKERS = (
    ".git",
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "manage.py",
    "go.mod",
    "Cargo.toml",
    "pubspec.yaml",
    "README.md",
)
SKIP_DIRS = {"node_modules", "dist", "build", "venv", "__pycache__", "vendor"}
DOC_FILES = ("README.md", "readme.md", "CLAUDE.md", "AGENTS.md")
# Frameworks worth naming in a summary; the rest of the dependency list is noise.
NOTABLE_DEPS = (
    "next", "react", "react-native", "expo", "vue", "nuxt", "svelte", "astro", "vite",
    "electron", "express", "@nestjs/core", "fastify", "hono", "socket.io", "prisma",
    "@prisma/client", "drizzle-orm", "mongoose", "typeorm", "@supabase/supabase-js",
    "firebase", "convex", "stripe", "tailwindcss", "turbo", "nx", "typescript",
    "@anthropic-ai/sdk", "openai", "bullmq", "graphql",
)  # fmt: skip
PY_NOTABLE = (
    "fastapi",
    "django",
    "flask",
    "celery",
    "sqlalchemy",
    "anthropic",
    "openai",
    "pydantic",
)

MAX_DEPTH = 3
DOC_EXCERPT_CHARS = 1_500
DEFAULT_MAX_CHARS = 150_000


@dataclass
class Repo:
    name: str  # path relative to the scanned folder
    path: Path
    fingerprint: str
    text: str


@dataclass
class PortfolioScan:
    root: str
    repo_count: int
    text: str
    repos: list[Repo] = field(default_factory=list)


def _is_repo(d: Path) -> bool:
    return any((d / m).exists() for m in REPO_MARKERS)


def find_repos(root: Path, max_depth: int = MAX_DEPTH) -> list[Path]:
    """Repos under root, up to max_depth folders down. A repo's own
    subfolders (a monorepo's apps/) are not searched."""
    found: list[Path] = []

    def walk(d: Path, depth: int) -> None:
        try:
            children = sorted(p for p in d.iterdir() if p.is_dir() and not p.is_symlink())
        except OSError:
            return
        for c in children:
            if c.name.startswith(".") or c.name in SKIP_DIRS or c.name.endswith(".worktrees"):
                continue
            if _is_repo(c):
                found.append(c)
            elif depth < max_depth:
                walk(c, depth + 1)

    walk(root, 1)
    return found


def _last_commit(d: Path) -> str | None:
    if not (d / ".git").exists():
        return None
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "-C", str(d), "log", "-1", "--format=%ad", "--date=short"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def repo_fingerprint(d: Path, digest: str = "") -> str:
    """Changes when the repo does: a new commit, or edits not yet committed.
    A folder without git falls back to its description and file times."""
    parts = [digest]
    if (d / ".git").exists():
        for args in (["rev-parse", "HEAD"], ["status", "--porcelain", "-z"]):
            try:
                out = subprocess.run(  # noqa: S603 - fixed argv, no shell
                    ["git", "-C", str(d), *args],  # noqa: S607
                    capture_output=True,
                    timeout=20,
                )
            except (OSError, subprocess.SubprocessError):
                continue
            parts.append(out.stdout.decode(errors="replace"))
        changed = [d / entry[3:] for entry in parts[-1].split("\0") if len(entry) > 3]
    else:
        changed = _walk(d)
    for f in changed:
        try:
            parts.append(f"{f}:{f.stat().st_mtime_ns}")
        except OSError:
            continue
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:20]


def _package(d: Path) -> list[str]:
    lines: list[str] = []
    pkg_path = d / "package.json"
    if pkg_path.is_file():
        try:
            pkg = json.loads(pkg_path.read_text(errors="replace"))
        except (OSError, ValueError):
            pkg = {}
        if isinstance(pkg, dict):
            name, desc = pkg.get("name"), pkg.get("description")
            if name or desc:
                lines.append(f"package: {name or ''}{' — ' + desc if desc else ''}")
            deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
            notable = [k for k in NOTABLE_DEPS if k in deps]
            if notable:
                lines.append(f"stack: {', '.join(notable)}")
    py_text = ""
    for f in ("pyproject.toml", "requirements.txt"):
        p = d / f
        if p.is_file():
            try:
                py_text += p.read_text(errors="replace").lower()
            except OSError:
                pass
    if py_text:
        notable = [k for k in PY_NOTABLE if k in py_text]
        lines.append(f"python: {', '.join(notable) or 'yes'}")
    return lines


def _apps(d: Path) -> str | None:
    names: list[str] = []
    for group in ("apps", "packages", "services"):
        g = d / group
        if g.is_dir():
            names += sorted(
                p.name for p in g.iterdir() if p.is_dir() and not p.name.startswith(".")
            )
    return ", ".join(names[:20]) if names else None


def _doc_excerpt(d: Path) -> str | None:
    for f in DOC_FILES:
        p = d / f
        if p.is_file():
            try:
                text = p.read_text(errors="replace")
            except OSError:
                continue
            kept = [
                ln
                for ln in text.splitlines()
                if ln.strip() and not ln.lstrip().startswith(("![", "<", "[!", "```", "|"))
            ]
            excerpt = "\n".join(kept)[:DOC_EXCERPT_CHARS].strip()
            if excerpt:
                return f"{f}:\n{excerpt}"
    return None


def describe_repo(root: Path, d: Path) -> str:
    parts = [f"## {d.relative_to(root)}"]
    when = _last_commit(d)
    if when:
        parts.append(f"last commit: {when}")
    parts += _package(d)
    apps = _apps(d)
    if apps:
        parts.append(f"apps/packages: {apps}")
    doc = _doc_excerpt(d)
    if doc:
        parts.append(doc)
    return "\n".join(parts)


def scan_portfolio(root: Path, max_chars: int = DEFAULT_MAX_CHARS) -> PortfolioScan:
    found = find_repos(root)

    def read(d: Path) -> Repo:
        text = redact(describe_repo(root, d))
        return Repo(d.relative_to(root).as_posix(), d, repo_fingerprint(d, text), text)

    with ThreadPoolExecutor(max_workers=8) as pool:  # mostly waiting on git
        repos = list(pool.map(read, found))
    entries = [r.text for r in repos]
    # Keep every repo in, trimming each evenly when the whole is over budget.
    if entries and sum(len(e) + 2 for e in entries) > max_chars:
        per = max(200, max_chars // len(entries) - 2)
        entries = [e[:per] for e in entries]
    return PortfolioScan(root=str(root), repo_count=len(repos), text="\n\n".join(entries), repos=repos)
