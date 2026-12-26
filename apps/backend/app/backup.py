"""Daily copies of the session database, kept next to it in `backups/`."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from app.db import _db_path
from app.logging import log

KEEP = 7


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
        partial.rename(target)
        for old in sorted(folder.glob(f"{source.stem}-*.db"))[:-KEEP]:
            old.unlink()
    except (OSError, sqlite3.Error) as exc:
        log.error("db.backup_failed", error=str(exc))
        return None
    log.info("db.backup_saved", path=str(target))
    return target
