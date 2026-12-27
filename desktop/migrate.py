"""One-time migration of existing TimeArc history into AppData."""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime

from desktop import paths


def _same_file(left: str, right: str) -> bool:
    try:
        return os.path.normcase(os.path.realpath(left)) == os.path.normcase(
            os.path.realpath(right)
        )
    except OSError:
        return False


def migrate_legacy_database(target_dir: str | None = None) -> dict:
    """Copy the first usable legacy DB through SQLite's backup API.

    The target is created atomically (``.migrating`` then ``os.replace``) and
    the source is opened read-only.  If the target already has a non-empty
    database, migration is a no-op so upgrades never overwrite history.
    """
    if str(os.environ.get("TIMearc_SKIP_MIGRATION", "")).strip().lower() in (
        "1", "true", "yes", "on",
    ):
        return {"migrated": False, "reason": "skipped"}

    data = os.path.abspath(target_dir or paths.data_dir())
    os.makedirs(data, exist_ok=True)
    target = os.path.join(data, "usage.db")
    if os.path.exists(target) and os.path.getsize(target) > 0:
        return {"migrated": False, "reason": "target-exists", "target": target}

    errors = []
    for source in paths.legacy_db_candidates():
        if not source or _same_file(source, target):
            continue
        if not os.path.isfile(source) or os.path.getsize(source) == 0:
            continue
        temp = target + ".migrating"
        try:
            if os.path.exists(temp):
                os.remove(temp)
            src = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=10)
            try:
                dst = sqlite3.connect(temp, timeout=10)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
            if os.path.getsize(temp) == 0:
                raise RuntimeError("backup produced an empty database")
            os.replace(temp, target)
            return {
                "migrated": True,
                "source": source,
                "target": target,
                "at": datetime.now().isoformat(timespec="seconds"),
            }
        except Exception as exc:  # keep trying other known locations
            errors.append(f"{source}: {type(exc).__name__}: {exc}")
            try:
                if os.path.exists(temp):
                    os.remove(temp)
            except OSError:
                pass

    return {
        "migrated": False,
        "reason": "no-legacy-db" if not errors else "failed",
        "target": target,
        "errors": errors,
    }
