"""Daily copies of the session database, kept next to it in `backups/`.

Code from scanned repos is left out: it is most of the file and the next
projects scan rebuilds it."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from app.db import _db_path
from app.logging import log

KEEP = 7


def _drop_scanned_code(db: sqlite3.Connection) -> None:
    columns = {row[1] for row in db.execute("PRAGMA table_info(projects)")}
    if "repo_path" not in columns:  # database from before portfolio indexing
        return
    db.execute(
        "DELETE FROM project_code_fts WHERE project_id IN "
        "(SELECT id FROM projects WHERE repo_path IS NOT NULL)"
    )
    db.execute("UPDATE projects SET repo_fingerprint = NULL")  # so a scan re-reads them
    db.commit()
    db.execute("INSERT INTO project_code_fts(project_code_fts) VALUES ('optimize')")
    db.commit()
    db.execute("VACUUM")


def backup_db() -> Path | None:
    """One consistent copy per day, taken before startup migrations run.
    Never raises: a full disk must not stop the app from starting."""
    source = _db_path()
    if not source.is_file():
        return None
    folder = source.parent / "backups"
    target = folder / f"{source.stem}-{date.today().isoformat()}.db"
    if target.exists():
        return None
    partial = target.with_suffix(".partial")
    try:
        folder.mkdir(exist_ok=True)
        partial.unlink(missing_ok=True)
        with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(partial)) as dst:
            src.backup(dst)
            _drop_scanned_code(dst)
        partial.rename(target)
        for old in sorted(folder.glob(f"{source.stem}-*.db"))[:-KEEP]:
            old.unlink()
    except (OSError, sqlite3.Error) as exc:
        log.error("db.backup_failed", error=str(exc))
        return None
    log.info("db.backup_saved", path=str(target))
    return target
