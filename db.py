"""Storage layer for TimeArc.

Everything stays on this machine: a single SQLite file under ./data.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _resolve_data_dir() -> str:
    """Keep the source tree's data folder, but use AppData when packaged.

    The launcher sets ``TIMearc_DATA_DIR`` before importing this module.  The
    fallback matters for standalone runs of an installed executable: a frozen
    app must never try to write inside its read-only Program Files-style
    install directory.
    """
    override = (os.environ.get("TIMearc_DATA_DIR")
                or os.environ.get("STAYFREE_DATA_DIR"))
    if override:
        return os.path.abspath(os.path.expanduser(override))
    if getattr(sys, "frozen", False):
        local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(local, "TimeArc")
    return os.path.join(BASE_DIR, "data")


DATA_DIR = _resolve_data_dir()
DB_PATH = os.path.join(DATA_DIR, "usage.db")

CHANNELS = ("desktop", "web", "mobile", "mobileweb")
CHANNEL_LABELS = {
    "desktop": "Desktop",
    "web": "Web",
    "mobile": "Mobile",
    "mobileweb": "Mobile Web",
}

CATEGORY_COLORS = {
    "Work": "#6c4bf4",
    "Productivity": "#12b76a",
    "Social": "#f59e0b",
    "Entertainment": "#ec4899",
    "Other": "#8b8f98",
}

DEFAULT_APP_CATEGORIES = {
    "Visual Studio Code": "Work",
    "Cursor": "Work",
    "Windows Terminal": "Work",
    "PowerShell": "Work",
    "Command Prompt": "Work",
    "Obsidian": "Work",
    "Notion": "Work",
    "Microsoft Word": "Work",
    "Microsoft Excel": "Work",
    "Microsoft PowerPoint": "Work",
    "Microsoft Teams": "Work",
    "Slack": "Work",
    "Figma": "Work",
    "Android Studio": "Work",
    "File Explorer": "Productivity",
    "Settings": "Productivity",
    "Calculator": "Productivity",
    "Notepad": "Productivity",
    "Snipping Tool": "Productivity",
    "Google Calendar": "Productivity",
    "Discord": "Social",
    "WhatsApp": "Social",
    "Telegram": "Social",
    "Instagram": "Social",
    "Facebook": "Social",
    "LinkedIn": "Social",
    "X": "Social",
    "Reddit": "Social",
    "YouTube": "Entertainment",
    "Spotify": "Entertainment",
    "Netflix": "Entertainment",
    "Twitch": "Entertainment",
    "Steam": "Entertainment",
    "VLC media player": "Entertainment",
    "Media Player": "Entertainment",
    "Prime Video": "Entertainment",
    "Disney+": "Entertainment",
}

DEFAULT_SITE_CATEGORIES = {
    "YouTube": "Entertainment",
    "Netflix": "Entertainment",
    "Twitch": "Entertainment",
    "Spotify": "Entertainment",
    "Prime Video": "Entertainment",
    "Disney+": "Entertainment",
    "Instagram": "Social",
    "Facebook": "Social",
    "X": "Social",
    "Reddit": "Social",
    "LinkedIn": "Social",
    "Discord": "Social",
    "WhatsApp": "Social",
    "Telegram": "Social",
    "GitHub": "Work",
    "GitLab": "Work",
    "Stack Overflow": "Work",
    "Notion": "Work",
    "Figma": "Work",
    "Google Docs": "Work",
    "Gmail": "Work",
    "ChatGPT": "Work",
    "Claude": "Work",
    "Localhost": "Work",
    "Wikipedia": "Other",
}

DEFAULT_SETTINGS = {
    "sample_interval": "5",
    "idle_threshold": "120",
    "profile_name": "Local user",
    "profile_email": "",
    "collect_enabled": "1",
    "week_start": "monday",
    "app_categories": json.dumps(DEFAULT_APP_CATEGORIES),
    "site_categories": json.dumps(DEFAULT_SITE_CATEGORIES),
    "first_run_seeded": "0",
    "startup_disabled_by_user": "0",
    "auto_backup": "1",
    "auto_update_check": "1",
}

SESSION_REPAIR_VERSION = "1"


def ensure_dirs() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)


class _ClosingConnection(sqlite3.Connection):
    """Commit/rollback and close when leaving ``with connect() as conn:``."""

    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def connect() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(DB_PATH, timeout=10, factory=_ClosingConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    day       TEXT NOT NULL,
    app       TEXT NOT NULL,
    exe       TEXT,
    site      TEXT,
    title     TEXT,
    category  TEXT NOT NULL DEFAULT 'Other',
    channel   TEXT NOT NULL DEFAULT 'desktop',
    start_ts  INTEGER NOT NULL,
    end_ts    INTEGER NOT NULL,
    seconds   INTEGER NOT NULL,
    source    TEXT NOT NULL DEFAULT 'tracker'
);
CREATE INDEX IF NOT EXISTS idx_sessions_day  ON sessions(day);
CREATE INDEX IF NOT EXISTS idx_sessions_app  ON sessions(app, day);
CREATE INDEX IF NOT EXISTS idx_sessions_start ON sessions(start_ts);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS limits (
    app      TEXT PRIMARY KEY,
    seconds  INTEGER NOT NULL,
    enabled  INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS pomodoros (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    day        TEXT NOT NULL,
    started_ts INTEGER NOT NULL,
    ended_ts   INTEGER NOT NULL,
    minutes    INTEGER NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'focus'
);
CREATE TABLE IF NOT EXISTS dismissed (
    key TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS tracker_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    pid          INTEGER,
    started_ts   INTEGER NOT NULL,
    last_seen_ts INTEGER NOT NULL,
    ended_ts     INTEGER
);
CREATE INDEX IF NOT EXISTS idx_runs_started ON tracker_runs(started_ts);
"""


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (key, value)
            )
        conn.execute(
            "INSERT OR IGNORE INTO meta(key, value) VALUES('created_at', ?)",
            (str(int(time.time())),),
        )
    if get_meta("sessions_repaired", "") != SESSION_REPAIR_VERSION:
        repair_tracker_sessions()


def get_setting(key: str, default: str = "") -> str:
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def get_settings() -> dict:
    with connect() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    return {r["key"]: r["value"] for r in rows}


def set_setting(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


def set_settings(values: dict) -> None:
    with connect() as conn:
        for key, value in values.items():
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )


def category_map(kind: str) -> dict:
    raw = get_setting("app_categories" if kind == "app" else "site_categories", "{}")
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def save_category_map(kind: str, mapping: dict) -> None:
    set_setting("app_categories" if kind == "app" else "site_categories", json.dumps(mapping))


def set_meta(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


def start_tracker_run(pid: int, started_ts: int) -> int:
    """Open a continuous coverage segment for a running tracker process."""
    with connect() as conn:
        # A tracker killed between opening a window and its next sample leaves
        # a 0-second row behind; it never represented observed time.
        conn.execute(
            "DELETE FROM sessions WHERE source='tracker' AND end_ts <= start_ts"
        )
        conn.execute(
            "UPDATE tracker_runs SET ended_ts = last_seen_ts WHERE ended_ts IS NULL"
        )
        cur = conn.execute(
            "INSERT INTO tracker_runs(pid, started_ts, last_seen_ts) VALUES(?,?,?)",
            (int(pid), int(started_ts), int(started_ts)),
        )
        return int(cur.lastrowid)


def touch_tracker_run(run_id: int, ts: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE tracker_runs SET last_seen_ts = CASE WHEN last_seen_ts < ?"
            " THEN ? ELSE last_seen_ts END WHERE id=? AND ended_ts IS NULL",
            (int(ts), int(ts), int(run_id)),
        )


def end_tracker_run(run_id: int, ts: int) -> None:
    ts = int(ts)
    with connect() as conn:
        conn.execute(
            "UPDATE tracker_runs SET ended_ts = CASE WHEN ? < started_ts THEN"
            " started_ts ELSE ? END, last_seen_ts = CASE WHEN last_seen_ts < ?"
            " THEN ? ELSE last_seen_ts END WHERE id=? AND ended_ts IS NULL",
            (ts, ts, ts, ts, int(run_id)),
        )


def close_open_tracker_runs() -> None:
    """Close runs left open by a tracker that was force-killed."""
    with connect() as conn:
        conn.execute(
            "UPDATE tracker_runs SET ended_ts = CASE WHEN last_seen_ts < started_ts"
            " THEN started_ts ELSE last_seen_ts END WHERE ended_ts IS NULL"
        )


def delete_zero_span_tracker_sessions() -> int:
    """Remove tracker rows that never observed any time (forced stop)."""
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM sessions WHERE source='tracker' AND end_ts <= start_ts"
        )
        return int(cur.rowcount)


def tracker_runs() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, pid, started_ts, last_seen_ts, ended_ts"
            " FROM tracker_runs ORDER BY started_ts, id"
        ).fetchall()
    return [dict(r) for r in rows]


def _next_midnight(ts: int) -> int:
    d = datetime.fromtimestamp(ts).date() + timedelta(days=1)
    return int(datetime(d.year, d.month, d.day).timestamp())


def _day_of(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _load_tracker_rows() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM sessions WHERE source='tracker' ORDER BY start_ts, id"
        ).fetchall()
    return [dict(r) for r in rows]


def _plan_tracker_repair(rows: list[dict]) -> tuple[list[dict], dict]:
    stats = {
        "rows_before": len(rows),
        "split_rows": 0,
        "duration_fixed": 0,
        "overlaps_trimmed": 0,
        "day_fixed": 0,
        "dropped": 0,
    }
    planned: list[dict] = []
    for row in rows:
        start = int(row["start_ts"])
        end = int(row["end_ts"])
        if end <= start:
            stats["dropped"] += 1
            continue
        if int(row["seconds"]) != end - start:
            stats["duration_fixed"] += 1
        chunks: list[tuple[int, int]] = []
        cur = start
        while cur < end:
            nxt = min(end, _next_midnight(cur))
            if nxt <= cur:  # defensive: never loop forever
                nxt = end
            chunks.append((cur, nxt))
            cur = nxt
        if len(chunks) > 1:
            stats["split_rows"] += 1
        if row["day"] != _day_of(start):
            stats["day_fixed"] += 1
        for index, (chunk_start, chunk_end) in enumerate(chunks):
            rec = dict(row)
            rec["day"] = _day_of(chunk_start)
            rec["start_ts"] = chunk_start
            rec["end_ts"] = chunk_end
            rec["seconds"] = chunk_end - chunk_start
            rec["_chunk"] = index
            rec["_existing"] = index == 0
            planned.append(rec)

    planned.sort(key=lambda r: (int(r["start_ts"]), int(r["id"]), int(r["_chunk"])))
    final: list[dict] = []
    prev_end = 0
    for rec in planned:
        start = int(rec["start_ts"])
        end = int(rec["end_ts"])
        if final and start < prev_end:
            start = prev_end
            stats["overlaps_trimmed"] += 1
        if start >= end:
            stats["dropped"] += 1
            continue
        rec["start_ts"] = start
        rec["end_ts"] = end
        rec["seconds"] = end - start
        rec["day"] = _day_of(start)
        final.append(rec)
        prev_end = end
    stats["rows_after"] = len(final)
    stats["changed"] = any(stats[k] for k in (
        "split_rows", "duration_fixed", "overlaps_trimmed", "day_fixed", "dropped"))
    return final, stats


def _apply_tracker_repair(conn: sqlite3.Connection, final: list[dict]) -> None:
    existing_ids = {int(r["id"]) for r in final if r["_existing"]}
    all_ids = [r[0] for r in conn.execute(
        "SELECT id FROM sessions WHERE source='tracker'").fetchall()]
    for row_id in all_ids:
        if int(row_id) not in existing_ids:
            conn.execute("DELETE FROM sessions WHERE id=?", (int(row_id),))
    for rec in final:
        if rec["_existing"]:
            conn.execute(
                "UPDATE sessions SET day=?, start_ts=?, end_ts=?, seconds=? WHERE id=?",
                (rec["day"], rec["start_ts"], rec["end_ts"], rec["seconds"], int(rec["id"])),
            )
        else:
            cur = conn.execute(
                "INSERT INTO sessions(day, app, exe, site, title, category, channel,"
                " start_ts, end_ts, seconds, source) VALUES(?,?,?,?,?,?,?,?,?,?,'tracker')",
                (rec["day"], rec["app"], rec["exe"], rec["site"], rec["title"],
                 rec["category"], rec["channel"], rec["start_ts"], rec["end_ts"],
                 rec["seconds"]),
            )
            rec["id"] = int(cur.lastrowid)
            rec["_existing"] = True


def repair_tracker_sessions(backup: bool = True) -> dict:
    """Make legacy tracker rows honest and non-overlapping.

    Older versions could overlap consecutive sessions by 1 s, shrink a row's
    ``seconds`` when merging, and extend a session past midnight.  The span
    ``[start_ts, end_ts)`` is authoritative: split it per local day, set
    ``seconds = end_ts - start_ts``, and trim each row's start to the previous
    row's end.  A backup is written before anything changes.
    """
    rows = _load_tracker_rows()
    final, stats = _plan_tracker_repair(rows)
    report = dict(stats)
    report["backup"] = None
    if not stats["changed"]:
        set_meta("sessions_repaired", SESSION_REPAIR_VERSION)
        return report

    backup_path = None
    if backup:
        backup_path = backup_database()["path"]
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        fresh_rows = _load_tracker_rows()
        final, stats = _plan_tracker_repair(fresh_rows)
        if stats["changed"]:
            _apply_tracker_repair(conn, final)
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('sessions_repaired', ?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (SESSION_REPAIR_VERSION,),
        )
        conn.commit()
        report.update(stats)
        report["backup"] = backup_path
        return report
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def reset_tracker_runtime() -> None:
    """Clear a heartbeat copied from another installation.

    A migrated database contains the old tracker's PID.  If the source app is
    still open, that PID can look alive and make the new app skip spawning its
    own tracker.  Reset only the runtime metadata, never recorded sessions.
    """
    values = {
        "tracker_pid": "",
        "last_sample": "0",
        "state": "starting",
        "current_app": "",
        "last_error": "",
    }
    with connect() as conn:
        for key, value in values.items():
            conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )


def get_meta(key: str, default: str = "") -> str:
    with connect() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def dismiss(key: str) -> None:
    with connect() as conn:
        conn.execute("INSERT OR IGNORE INTO dismissed(key) VALUES(?)", (key,))


def is_dismissed(key: str) -> bool:
    with connect() as conn:
        return (
            conn.execute("SELECT 1 FROM dismissed WHERE key=?", (key,)).fetchone()
            is not None
        )


# --------------------------------------------------------------------------
# Demo data
# --------------------------------------------------------------------------

DEMO_SESSIONS = [
    # app, site, category, channel, duration seconds, gap before seconds, title
    ("Google Chrome", "YouTube", "Entertainment", "desktop", 54 * 60, 0,
     "Lo-fi beats to study to - YouTube"),
    ("Visual Studio Code", None, "Work", "desktop", 31 * 60, 10 * 60,
     "timearc - main.py - Visual Studio Code"),
    ("Google Chrome", "GitHub", "Work", "desktop", 25 * 60, 90 * 60,
     "solai577 / timearc - GitHub"),
    ("Spotify", None, "Entertainment", "desktop", 18 * 60, 12 * 60,
     "Spotify Premium"),
    ("Google Chrome", "Stack Overflow", "Work", "desktop", 12 * 60, 8 * 60,
     "Python ctypes GetForegroundWindow - Stack Overflow"),
]
DEMO_SPAN_SECONDS = 15600  # 4 h 20 m including gaps


def seed_demo(now: float | None = None) -> dict:
    """Insert the opt-in five-session sample day, always anchored in the past."""
    now_ts = int(now if now is not None else time.time())
    today = datetime.fromtimestamp(now_ts).date()
    today0 = int(datetime(today.year, today.month, today.day).timestamp())
    if now_ts - 60 - DEMO_SPAN_SECONDS >= today0:
        demo_day = today.isoformat()
        cursor_end = now_ts - 60
    else:
        demo_day = (today - timedelta(days=1)).isoformat()
        cursor_end = today0 - 600
    with connect() as conn:
        existing = conn.execute(
            "SELECT COUNT(*) c FROM sessions WHERE day=? AND source='demo'", (demo_day,)
        ).fetchone()["c"]
        if existing:
            return {"added": 0, "day": demo_day}
        cursor = cursor_end
        added = 0
        for app, site, category, channel, duration, gap_before, title in reversed(DEMO_SESSIONS):
            start = cursor - duration
            conn.execute(
                "INSERT INTO sessions(day, app, exe, site, title, category, channel,"
                " start_ts, end_ts, seconds, source) VALUES(?,?,?,?,?,?,?,?,?,?,'demo')",
                (demo_day, app, None, site, title, category, channel,
                 start, cursor, duration),
            )
            added += 1
            cursor = start - gap_before
    return {"added": added, "day": demo_day}


def clear_demo() -> int:
    with connect() as conn:
        cur = conn.execute("DELETE FROM sessions WHERE source='demo'")
        return cur.rowcount


def count_demo() -> int:
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) c FROM sessions WHERE source='demo'").fetchone()["c"]


def count_sessions() -> int:
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) c FROM sessions").fetchone()["c"]


def wipe_sessions() -> None:
    with connect() as conn:
        conn.execute("DELETE FROM sessions")
        conn.execute("DELETE FROM pomodoros")


AUTO_BACKUP_KEEP = 14
AUTO_BACKUP_RE = re.compile(r"^auto-usage-\d{8}-\d{6}(?:-\d+)?\.db$")


def backup_database(prefix: str = "usage") -> dict:
    """Make a consistent SQLite backup, including pending WAL pages."""
    ensure_dirs()
    backup_dir = os.path.join(DATA_DIR, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = os.path.join(backup_dir, f"{prefix}-{stamp}.db")
    suffix = 1
    while os.path.exists(target):
        target = os.path.join(backup_dir, f"{prefix}-{stamp}-{suffix}.db")
        suffix += 1

    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    except Exception:
        dst.close()
        src.close()
        if os.path.exists(target):
            os.remove(target)
        raise
    else:
        dst.close()
        src.close()

    return {
        "path": target,
        "name": os.path.basename(target),
        "size": os.path.getsize(target),
    }


def auto_backup_if_due(now: float | None = None) -> dict | None:
    """Create at most one automatic backup per local day (20 h clock guard)."""
    log = logging.getLogger("timearc")
    try:
        if get_setting("auto_backup", "1") == "0":
            return None
        now_ts = int(now if now is not None else time.time())
        today = datetime.fromtimestamp(now_ts).date().isoformat()
        if get_meta("last_auto_backup_date") == today:
            return None
        try:
            last = int(get_meta("last_auto_backup_ts") or 0)
        except ValueError:
            last = 0
        if last and abs(now_ts - last) < 20 * 3600:
            return None
        created = backup_database("auto-usage")
        backup_dir = os.path.join(DATA_DIR, "backups")
        autos = sorted(f for f in os.listdir(backup_dir) if AUTO_BACKUP_RE.match(f))
        pruned = 0
        for name in autos[:max(0, len(autos) - AUTO_BACKUP_KEEP)]:
            try:
                os.remove(os.path.join(backup_dir, name))
                pruned += 1
            except OSError:
                pass
        set_meta("last_auto_backup_date", today)
        set_meta("last_auto_backup_ts", str(now_ts))
        set_meta("last_auto_backup_name", created["name"])
        log.info("automatic backup created: %s", created["name"])
        return {"path": created["path"], "name": created["name"],
                "size": created["size"], "pruned": pruned}
    except Exception as exc:  # never raise into the supervisor loop
        log.warning("automatic backup failed: %s", exc)
        return {"error": str(exc)}


def month_days(prefix: str) -> list[str]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT day FROM sessions WHERE day LIKE ? ORDER BY day",
            (prefix + "%",),
        ).fetchall()
    return [r["day"] for r in rows]
