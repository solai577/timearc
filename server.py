"""TimeArc - local API + dashboard server.

Run:  python server.py [--no-browser] [--port 8787]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import os
import platform
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import date, datetime, time as dtime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import db
import tracker
import updater
from desktop import paths as desktop_paths

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
DB_PATH = db.DB_PATH
VERSION = desktop_paths.VERSION
log = logging.getLogger("timearc")

# The packaged launcher registers callbacks for its pywebview window.  Keeping
# them in this module means the HTTP API works the same in dev and packaged
# builds without a second IPC channel.
FOCUS_HANDLER = None
QUIT_HANDLER = None
WINDOW_CLOSED_HANDLER = None
NOTIFIER = None


def set_window_handlers(focus=None, quit=None, window_closed=None) -> None:
    global FOCUS_HANDLER, QUIT_HANDLER, WINDOW_CLOSED_HANDLER
    FOCUS_HANDLER = focus
    QUIT_HANDLER = quit
    WINDOW_CLOSED_HANDLER = window_closed


def set_notifier(notifier) -> None:
    """Register the tray notifier ``(message, title="TimeArc") -> bool``."""
    global NOTIFIER
    NOTIFIER = notifier

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".txt": "text/plain; charset=utf-8",
    ".webmanifest": "application/manifest+json",
}

DAY_KEYS = ("desktop", "web", "mobile", "mobileweb")


def truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _short_duration(seconds) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours, remainder = divmod(minutes, 60)
    return f"{hours}h {remainder:02d}m" if remainder else f"{hours}h"


class ApiError(Exception):
    """Invalid API input; mapped to an HTTP error response, never a 500."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = int(status)


MAX_JSON_BYTES = 64 * 1024
MAX_LIMIT_SECONDS = 31_536_000  # one year of daily-limit headroom


def parse_bool(value, field: str) -> bool:
    """Accept real booleans and canonical 0/1-style strings only."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off"):
            return False
    raise ValueError(f"{field} must be true or false")


def parse_int(value, field: str, minimum: int | None = None,
               maximum: int | None = None) -> int:
    """Parse a strict integer (rejects booleans, fractions, junk strings)."""
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field} must be an integer")
    if isinstance(value, int):
        result = value
    elif isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"{field} must be an integer")
        result = int(value)
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            result = int(text, 10)
        except ValueError:
            raise ValueError(f"{field} must be an integer") from None
    else:
        raise ValueError(f"{field} must be an integer")
    if minimum is not None and result < minimum:
        raise ValueError(f"{field} must be at least {minimum}")
    if maximum is not None and result > maximum:
        raise ValueError(f"{field} must be at most {maximum}")
    return result


def require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    return value


def valid_day(value: str) -> bool:
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d") == value
    except (TypeError, ValueError):
        return False


def valid_month(value: str) -> bool:
    try:
        return datetime.strptime(value, "%Y-%m").strftime("%Y-%m") == value
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------

def _day_bounds(day: str) -> tuple[int, int]:
    day_dt = datetime.strptime(day, "%Y-%m-%d").date()
    start = int(datetime.combine(day_dt, dtime.min).timestamp())
    end = int(datetime.combine(day_dt + timedelta(days=1), dtime.min).timestamp())
    return start, end


def _sessions_for(day: str) -> list[dict]:
    """Rows for a day, clipped to that local day with seconds = real span.

    Legacy rows could extend past midnight or carry a stored ``seconds`` that
    disagreed with their timestamps.  Treating the clipped interval as the
    truth keeps totals and hourly buckets consistent even before repair.
    """
    day_start, day_end = _day_bounds(day)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM sessions WHERE day=? ORDER BY start_ts, id", (day,)
        ).fetchall()
    out: list[dict] = []
    for row in rows:
        rec = dict(row)
        start = max(int(rec["start_ts"]), day_start)
        end = min(int(rec["end_ts"]), day_end)
        if end <= start:
            continue
        rec["start_ts"] = start
        rec["end_ts"] = end
        rec["seconds"] = end - start
        out.append(rec)
    return out


def build_coverage(day: str) -> dict:
    """When the tracker was actually alive during ``day`` (local time)."""
    day_start, day_end = _day_bounds(day)
    day_dt = datetime.strptime(day, "%Y-%m-%d").date()
    now = int(time.time())
    clip_end = min(day_end, now)
    intervals: list[list[int]] = []
    if clip_end > day_start:
        for run in db.tracker_runs():
            start = int(run["started_ts"])
            end = int(run["ended_ts"] if run["ended_ts"] is not None
                      else run["last_seen_ts"])
            if end <= start:
                continue
            seg_start = max(start, day_start)
            seg_end = min(end, clip_end)
            if seg_end > seg_start:
                intervals.append([seg_start, seg_end])
    merged: list[list[int]] = []
    for seg_start, seg_end in sorted(intervals):
        if merged and seg_start <= merged[-1][1]:
            if seg_end > merged[-1][1]:
                merged[-1][1] = seg_end
        else:
            merged.append([seg_start, seg_end])
    seconds = sum(e - s for s, e in merged)
    first_ts = merged[0][0] if merged else None
    last_ts = merged[-1][1] if merged else None
    return {
        "known": bool(merged),
        "seconds": seconds,
        "firstTs": first_ts,
        "lastTs": last_ts,
        "partialStart": bool(merged and first_ts > day_start),
        "intervals": merged,
        "dayStart": day_start,
        "asOf": now,
    }


def _hour_series(sessions: list[dict]) -> dict:
    series = {key: [0] * 24 for key in DAY_KEYS}
    for s in sessions:
        channel = s["channel"] if s["channel"] in series else "desktop"
        t = int(s["start_ts"])
        end = int(s["end_ts"])
        while t < end:
            dt = datetime.fromtimestamp(t)
            hour_end = int(dt.replace(minute=0, second=0, microsecond=0).timestamp()) + 3600
            seg_end = min(end, hour_end)
            if seg_end <= t:
                break
            series[channel][dt.hour] += seg_end - t
            t = seg_end
    return series


def _aggregate(sessions: list[dict], key: str) -> list[dict]:
    buckets: dict[str, dict] = {}
    for s in sessions:
        name = s.get(key) or "Unknown"
        rec = buckets.get(name)
        if rec is None:
            rec = buckets[name] = {
                "name": name,
                "seconds": 0,
                "sessions": 0,
                "category": s["category"],
                "channel": s["channel"],
                "app": s["app"] if key == "site" else None,
                "lastUsed": 0,
                "titles": [],
            }
        rec["seconds"] += int(s["seconds"])
        rec["sessions"] += 1
        rec["lastUsed"] = max(rec["lastUsed"], int(s["end_ts"]))
        if s["seconds"] >= 60 and s.get("title") and s["title"] not in rec["titles"]:
            rec["titles"].append(s["title"][:120])
        if int(s["seconds"]) > rec.get("_top", 0):
            rec["_top"] = int(s["seconds"])
            rec["category"] = s["category"]
            rec["channel"] = s["channel"]

    out = []
    for rec in buckets.values():
        rec.pop("_top", None)
        rec["titles"] = rec["titles"][:3]
        rec["color"] = db.CATEGORY_COLORS.get(rec["category"], db.CATEGORY_COLORS["Other"])
        out.append(rec)
    out.sort(key=lambda r: r["seconds"], reverse=True)
    return out


def _day_total(day: str) -> int:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(seconds),0) s FROM sessions WHERE day=?", (day,)
        ).fetchone()
    return int(row["s"])


def _items(sessions: list[dict]) -> list[dict]:
    """Apps and websites as one list: web rows collapse into the website name."""
    buckets: dict[tuple, dict] = {}
    for s in sessions:
        if s.get("site"):
            key = ("site", s["site"])
            label = s["site"]
        else:
            key = ("app", s["app"])
            label = s["app"]
        rec = buckets.get(key)
        if rec is None:
            rec = buckets[key] = {
                "name": label,
                "kind": key[0],
                "app": s["app"],
                "site": s.get("site"),
                "seconds": 0,
                "sessions": 0,
                "category": s["category"],
                "channel": s["channel"],
                "lastUsed": 0,
                "titles": [],
                "_top": 0,
            }
        rec["seconds"] += int(s["seconds"])
        rec["sessions"] += 1
        rec["lastUsed"] = max(rec["lastUsed"], int(s["end_ts"]))
        if s["seconds"] >= 30 and s.get("title") and s["title"] not in rec["titles"]:
            rec["titles"].append(s["title"][:140])
        if int(s["seconds"]) > rec["_top"]:
            rec["_top"] = int(s["seconds"])
            rec["category"] = s["category"]
            rec["channel"] = s["channel"]
    rows = []
    for rec in buckets.values():
        rec.pop("_top", None)
        rec["titles"] = rec["titles"][:4]
        rec["categoryColor"] = db.CATEGORY_COLORS.get(
            rec["category"], db.CATEGORY_COLORS["Other"])
        rows.append(rec)
    rows.sort(key=lambda r: r["seconds"], reverse=True)
    return rows


def _int_meta(key: str) -> int:
    try:
        return int(db.get_meta(key, "0") or 0)
    except (TypeError, ValueError):
        return 0


def build_summary(day: str) -> dict:
    sessions = _sessions_for(day)
    series = _hour_series(sessions)
    channels = {key: sum(series[key]) for key in DAY_KEYS}
    total = sum(channels.values())

    apps = _aggregate(sessions, "app")
    sites = _aggregate([s for s in sessions if s.get("site")], "site")
    items = _items(sessions)

    categories: dict[str, int] = {}
    for s in sessions:
        categories[s["category"]] = categories.get(s["category"], 0) + int(s["seconds"])
    category_rows = [
        {"name": name, "seconds": secs,
         "color": db.CATEGORY_COLORS.get(name, db.CATEGORY_COLORS["Other"])}
        for name, secs in sorted(categories.items(), key=lambda kv: kv[1], reverse=True)
    ]

    activity = sorted(sessions, key=lambda s: s["end_ts"], reverse=True)[:24]
    activity = [
        {
            "app": s["app"],
            "site": s.get("site"),
            "title": s.get("title") or "",
            "category": s["category"],
            "channel": s["channel"],
            "start": int(s["start_ts"]),
            "end": int(s["end_ts"]),
            "seconds": int(s["seconds"]),
            "source": s.get("source", "tracker"),
        }
        for s in activity
    ]

    with db.connect() as conn:
        limits = [dict(r) for r in conn.execute(
            "SELECT app, seconds, enabled FROM limits ORDER BY seconds DESC")]
        pomo = conn.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(minutes),0) m FROM pomodoros"
            " WHERE day=? AND kind='focus'", (day,)).fetchone()

    by_item = {i["name"]: i for i in items}
    for limit in limits:
        used = by_item.get(limit["app"], {}).get("seconds", 0)
        limit["used"] = int(used)
        limit["enabled"] = bool(limit["enabled"])

    week = []
    day_dt = datetime.strptime(day, "%Y-%m-%d").date()
    start_day = (day_dt - timedelta(days=6)).isoformat()
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT day, channel, SUM(seconds) s FROM sessions"
            " WHERE day BETWEEN ? AND ? GROUP BY day, channel",
            (start_day, day),
        ).fetchall()
    per_day: dict[str, dict] = {}
    for row in rows:
        per_day.setdefault(row["day"], {k: 0 for k in DAY_KEYS})[row["channel"]] = int(row["s"])
    for offset in range(6, -1, -1):
        d = day_dt - timedelta(days=offset)
        chans = per_day.get(d.isoformat(), {k: 0 for k in DAY_KEYS})
        week.append({
            "day": d.isoformat(),
            "seconds": sum(chans.values()),
            "channels": chans,
        })

    peak_hour = 0
    peak_val = 0
    for hour in range(24):
        val = sum(series[key][hour] for key in DAY_KEYS)
        if val > peak_val:
            peak_val = val
            peak_hour = hour

    st = tracker.status()
    coverage = build_coverage(day)
    return {
        "date": day,
        "total": total,
        "channels": channels,
        "series": series,
        "apps": apps,
        "sites": sites,
        "items": items,
        "categories": category_rows,
        "activity": activity,
        "limits": limits,
        "pomodoro": {"sessions": pomo["c"], "minutes": pomo["m"]},
        "week": week,
        "peakHour": {"hour": peak_hour, "seconds": peak_val},
        "topApp": apps[0] if apps else None,
        "totalSessions": db.count_sessions(),
        "backup": {
            "auto": truthy(db.get_setting("auto_backup", "1")),
            "lastTs": _int_meta("last_auto_backup_ts"),
            "lastName": db.get_meta("last_auto_backup_name", ""),
        },
        "hasDemo": any(s.get("source") == "demo" for s in sessions),
        "demoTotal": db.count_demo(),
        "tracking": {
            "online": st["online"],
            "state": st["state"],
            "enabled": st.get("enabled", True),
            "alive": st.get("alive", st["online"]),
            "lastSample": st["lastSample"],
            "ageSeconds": st["ageSeconds"],
            "currentApp": st["currentApp"],
            "partial": coverage["partialStart"],
            "trackedFrom": coverage["firstTs"],
        },
        "coverage": coverage,
    }


def build_tray() -> dict:
    """Small polling payload for the optional Windows tray agent."""
    day = date.today().isoformat()
    sessions = _sessions_for(day)
    total = sum(int(s["seconds"]) for s in sessions)
    settings = db.get_settings()
    paused = not truthy(settings.get("collect_enabled", "1"))
    st = tracker.status()
    alerts = []

    if not paused:
        by_item = {item["name"]: item for item in _items(sessions)}
        with db.connect() as conn:
            limits = [dict(row) for row in conn.execute(
                "SELECT app, seconds FROM limits WHERE enabled=1 ORDER BY seconds DESC")]
        for limit in limits:
            used = int(by_item.get(limit["app"], {}).get("seconds", 0))
            if used < int(limit["seconds"]):
                continue
            alerts.append({
                "id": f"limit:{limit['app']}:{day}:{limit['seconds']}",
                "title": f"{limit['app']} limit reached",
                "body": (
                    f"You've used {_short_duration(used)} of your "
                    f"{_short_duration(limit['seconds'])} daily limit."
                ),
            })

        age = st.get("ageSeconds")
        if (not st["online"] and st["state"] != "starting"
                and age is not None and age > 120):
            alerts.append({
                "id": f"tracker:{day}",
                "title": "TimeArc tracker is offline",
                "body": "No recent activity is being recorded. Open Fix Problems to restart it.",
            })

    return {
        "date": day,
        "total": total,
        "paused": paused,
        "monitoring": not paused,
        "alerts": alerts,
        "tracker": {"online": st["online"], "state": st["state"],
                    "enabled": st.get("enabled", True)},
    }


def build_calendar(month: str) -> dict:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT day, SUM(seconds) s FROM sessions WHERE day LIKE ? GROUP BY day",
            (month + "%",),
        ).fetchall()
    return {"month": month, "days": {r["day"]: int(r["s"]) for r in rows}}


def build_diagnostics() -> dict:
    st = tracker.status()
    size = os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0
    with db.connect() as conn:
        counts = conn.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(seconds),0) s FROM sessions").fetchone()
        days = conn.execute("SELECT COUNT(DISTINCT day) d FROM sessions").fetchone()
    settings = db.get_settings()

    checks = []

    def add(cid, label, status, detail, action=""):
        checks.append({"id": cid, "label": label, "status": status,
                       "detail": detail, "action": action})

    age = st["ageSeconds"]
    monitoring = truthy(settings.get("collect_enabled", "1"))
    if not monitoring:
        add("tracker", "Background tracker", "info",
            "Stopped on purpose - the tracker process is unloaded to save memory.")
        add("collect", "Monitoring", "info",
            "Monitoring is stopped. Nothing is recorded while it is off; your history is kept.",
            "Start monitoring")
    else:
        if st["online"]:
            add("tracker", "Background tracker", "ok",
                f"Running (pid {st['pid']}), last sample {age}s ago.")
            add("collect", "Monitoring", "ok",
                "Monitoring is on - active apps are recorded in the background.")
        elif st["state"] == "starting":
            add("tracker", "Background tracker", "ok",
                "Starting - waiting for the first sample.")
            add("collect", "Monitoring", "ok",
                "Monitoring is on - the background tracker is starting.")
        elif age is None:
            add("tracker", "Background tracker", "warn",
                "Waiting for the first sample.", "Restart tracker")
            add("collect", "Monitoring", "warn",
                "Monitoring is on, but the background tracker is not running.")
        else:
            add("tracker", "Background tracker", "fail",
                f"Offline - last sample {age}s ago.", "Restart tracker")
            add("collect", "Monitoring", "warn",
                "Monitoring is on, but the background tracker is not running.")

    add("db", "Database", "ok",
        f"{counts['c']:,} sessions across {days['d']} day(s), {size/1024:.0f} KB.")
    if st["lastError"]:
        add("errors", "Last error", "warn", st["lastError"][:300],
            "Restart tracker" if monitoring else "")
    if not monitoring:
        add("idle", "Idle detection", "info",
            "Waiting while monitoring is stopped.")
    elif st["state"] == "idle":
        add("idle", "Idle detection", "ok",
            "Idle - nothing is being recorded until you use the keyboard or mouse.")
    else:
        add("idle", "Idle detection", "ok",
            f"Pauses after {settings.get('idle_threshold', '120')}s of inactivity.")
    add("port", "Local server", "ok", f"Serving on 127.0.0.1:{PORT}.")
    add("privacy", "Privacy", "ok",
        "Window titles stay in the local SQLite file. Nothing is uploaded.")
    startup = startup_status()
    if startup["enabled"]:
        add("startup", "Start with Windows", "ok",
            "TimeArc starts hidden in the tray when you sign in and tracks automatically while monitoring is on.")
    elif startup["exists"]:
        add("startup", "Start with Windows", "warn",
            startup["reason"] + " Enable it again to repair the shortcut.",
            "Fix startup")
    elif startup.get("optedOut"):
        add("startup", "Start with Windows", "info",
            "Off - activity before you open TimeArc on a given day is not recorded.",
            "Enable startup")
    else:
        add("startup", "Start with Windows", "warn",
            "Not enabled - activity before you open TimeArc on a given day is not recorded.",
            "Enable startup")

    today_cov = build_coverage(date.today().isoformat())
    if today_cov["known"] and today_cov["partialStart"] and today_cov["firstTs"]:
        started = datetime.fromtimestamp(today_cov["firstTs"]).strftime("%I:%M %p").lstrip("0")
        add("coverage", "Today's coverage", "info",
            f"Tracking today began at {started}; earlier activity was not recorded.")

    fails = sum(1 for c in checks if c["status"] == "fail")
    warns = sum(1 for c in checks if c["status"] == "warn")
    return {
        "checks": checks,
        "fails": fails,
        "warnings": warns,
        "tracker": st,
        "stats": {"sessions": counts["c"], "seconds": int(counts["s"]),
                  "days": days["d"], "dbBytes": size},
        "paths": {"database": DB_PATH, "base": BASE_DIR},
        "runtime": {"python": sys.version.split()[0], "os": platform.platform(),
                    "host": socket.gethostname(), "port": PORT},
    }


# ---------------------------------------------------------------------------
# Tracker supervision
# ---------------------------------------------------------------------------

MONITOR_LOCK = threading.RLock()
_TRACKER_PROCS: dict[int, subprocess.Popen] = {}
_TRACKER_STARTED_AT: dict[int, float] = {}
TRACKER_START_TIMEOUT = 20.0


def _prune_tracker_procs() -> None:
    """Reap Popen objects for trackers that already exited."""
    for child_pid in list(_TRACKER_PROCS):
        proc = _TRACKER_PROCS.get(child_pid)
        if proc is None:
            _TRACKER_PROCS.pop(child_pid, None)
            _TRACKER_STARTED_AT.pop(child_pid, None)
            continue
        if proc.poll() is not None:
            _TRACKER_PROCS.pop(child_pid, None)
            _TRACKER_STARTED_AT.pop(child_pid, None)


def _pid_alive(pid) -> bool:
    return tracker.pid_alive(pid)


def _monitoring_enabled() -> bool:
    return truthy(db.get_setting("collect_enabled", "1"))


def tracker_online() -> bool:
    st = tracker.status()
    return bool(st["online"] and _pid_alive(st.get("pid")))


def _tracker_command() -> tuple[list[str], str]:
    """Return the tracker command and working directory for this runtime.

    A frozen build re-launches its own executable with ``--tracker``; the
    source-tree build keeps using tracker.py so the C# launcher still works.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "--tracker"], os.path.dirname(sys.executable)
    return ([sys.executable, os.path.join(BASE_DIR, "tracker.py")],
            BASE_DIR)


def start_tracker() -> dict:
    """Spawn the tracker child if monitoring is on and none is running."""
    with MONITOR_LOCK:
        _prune_tracker_procs()
        if not _monitoring_enabled():
            return {"started": False, "reason": "monitoring stopped"}
        st = tracker.status()
        pid = st.get("pid")
        if pid and _pid_alive(pid):
            if st["online"] or st.get("state") == "starting":
                return {"started": False, "reason": "already running",
                        "pid": int(pid)}
            # A live process with a stale heartbeat: replace it.
            _stop_tracker_locked()
        db.set_meta(tracker.STOP_PID_META, "")
        creation = 0
        if os.name == "nt":
            creation = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        command, cwd = _tracker_command()
        proc = subprocess.Popen(
            command,
            cwd=cwd,
            creationflags=creation,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        _TRACKER_PROCS[proc.pid] = proc
        _TRACKER_STARTED_AT[proc.pid] = time.monotonic()
        db.set_meta("tracker_pid", str(proc.pid))
        db.set_meta("state", "starting")
        db.set_meta("last_sample", "0")
        db.set_meta("current_app", "")
        return {"started": True, "pid": proc.pid}


def _stop_tracker_locked(timeout: float = 2.5) -> dict:
    """Ask the tracker to stop gracefully, then force it only as a fallback."""
    st = tracker.status()
    raw_pid = str(st.get("pid") or "").strip()
    pid = int(raw_pid) if raw_pid.isdigit() else raw_pid
    alive = bool(pid) and _pid_alive(pid)
    graceful = False
    killed = False
    if alive:
        db.set_meta(tracker.STOP_PID_META, str(pid))
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not _pid_alive(pid):
                graceful = True
                break
            time.sleep(0.05)
        if not graceful and _pid_alive(pid):
            try:
                subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                               capture_output=True, text=True)
            except OSError:
                pass
            deadline = time.time() + 2.0
            while time.time() < deadline and _pid_alive(pid):
                time.sleep(0.05)
            killed = not _pid_alive(pid)
    still_alive = bool(pid) and _pid_alive(pid)
    if not still_alive:
        if isinstance(pid, int):
            _TRACKER_STARTED_AT.pop(pid, None)
        child = _TRACKER_PROCS.pop(pid, None) if isinstance(pid, int) else None
        if child is not None:
            try:
                child.wait(timeout=0.5)
            except Exception:
                pass
        # A force-killed tracker cannot clean up after itself; make sure its
        # coverage run is closed and no 0-second row is left behind.
        db.close_open_tracker_runs()
        db.delete_zero_span_tracker_sessions()
        db.set_meta("tracker_pid", "")
        db.set_meta("state", "stopped")
        db.set_meta("current_app", "")
        db.set_meta(tracker.STOP_PID_META, "")
    _prune_tracker_procs()
    return {
        "pid": pid or None,
        "alive": alive,
        "graceful": graceful,
        "killed": killed,
        "stopped": not still_alive,
    }


def stop_tracker() -> dict:
    """Stop the background tracker process and clear its runtime metadata."""
    with MONITOR_LOCK:
        return _stop_tracker_locked()


def set_monitoring(enabled: bool) -> dict:
    """Turn monitoring on (spawn tracker) or off (unload tracker process)."""
    with MONITOR_LOCK:
        db.set_setting("collect_enabled", "1" if enabled else "0")
        if enabled:
            result = start_tracker()
        else:
            result = _stop_tracker_locked()
        result["enabled"] = bool(enabled)
        return result


def restart_tracker() -> dict:
    with MONITOR_LOCK:
        if not _monitoring_enabled():
            return {"started": False, "reason": "monitoring stopped"}
        _stop_tracker_locked()
        return start_tracker()


def supervise_tracker() -> dict:
    """Keep one tracker alive while monitoring is on.

    Called periodically by the supervisor.  A dead tracker is respawned; a
    live tracker whose heartbeat went stale (hung) or that never wrote a first
    heartbeat within TRACKER_START_TIMEOUT is replaced.  Monitoring stopped on
    purpose (collect_enabled=0) is never respawned.
    """
    with MONITOR_LOCK:
        _prune_tracker_procs()
        if not _monitoring_enabled():
            return {"action": "none", "reason": "monitoring stopped"}
        st = tracker.status()
        raw_pid = str(st.get("pid") or "").strip()
        if raw_pid.isdigit():
            pid = int(raw_pid)
            if _pid_alive(pid):
                if st["online"]:
                    _TRACKER_STARTED_AT.pop(pid, None)
                    return {"action": "none", "reason": "running", "pid": pid}
                if st.get("state") == "starting":
                    started_at = _TRACKER_STARTED_AT.setdefault(
                        pid, time.monotonic()
                    )
                    if time.monotonic() - started_at < TRACKER_START_TIMEOUT:
                        return {"action": "none", "reason": "starting", "pid": pid}
                # Alive but stale/hung heartbeat or stuck in starting: replace.
        result = start_tracker()
        if not result.get("started"):
            return {"action": "none",
                    "reason": result.get("reason", "not started"),
                    "pid": result.get("pid")}
        return {"action": "restarted", **result}


# ---------------------------------------------------------------------------
# Windows startup shortcut
# ---------------------------------------------------------------------------

def startup_dir() -> str:
    return os.path.join(
        os.environ.get("APPDATA", ""),
        "Microsoft", "Windows", "Start Menu", "Programs", "Startup",
    )


def start_menu_programs_dir() -> str:
    return os.path.join(
        os.environ.get("APPDATA", ""),
        "Microsoft", "Windows", "Start Menu", "Programs",
    )


def startup_shortcut() -> str:
    return os.path.join(startup_dir(), "TimeArc.lnk")


def legacy_startup_shortcut() -> str:
    return os.path.join(startup_dir(), "StayFree Local.lnk")


def _ps_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _norm_path(value: str) -> str:
    if not value:
        return ""
    try:
        return os.path.normcase(os.path.abspath(os.path.expandvars(value.strip())))
    except (OSError, ValueError):
        return os.path.normcase(value.strip())


def _norm_args(value: str) -> str:
    return " ".join(str(value or "").split()).lower()


def _read_shortcut(path: str) -> dict | None:
    if not os.path.exists(path):
        return None
    script = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$ErrorActionPreference='Stop';"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut(" + _ps_quote(path) + ");"
        "[pscustomobject]@{target=$s.TargetPath;arguments=$s.Arguments;"
        "workdir=$s.WorkingDirectory}|ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    return {
        "target": str(data.get("target") or ""),
        "arguments": str(data.get("arguments") or ""),
        "workdir": str(data.get("workdir") or ""),
    }


def _startup_marker() -> str | None:
    """Installer/toggle preference written to HKCU\\Software\\TimeArc."""
    if os.name != "nt":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\TimeArc") as key:
            value, _ = winreg.QueryValueEx(key, "StartupTask")
            return str(value)
    except (ImportError, OSError):
        return None


def _write_startup_marker(enabled: bool) -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, r"Software\TimeArc", 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, "StartupTask", 0, winreg.REG_SZ,
                              "1" if enabled else "0")
        return True
    except (ImportError, OSError):
        return False


def _startup_spec() -> dict:
    if getattr(sys, "frozen", False):
        target = os.path.abspath(sys.executable)
        return {"target": target, "arguments": "--background",
                "workdir": os.path.dirname(target)}
    exe = os.path.join(BASE_DIR, "TimeArc.exe")
    bat = os.path.join(BASE_DIR, "run.bat")
    target = exe if os.path.exists(exe) else bat
    return {"target": target, "arguments": "", "workdir": BASE_DIR}


def _opted_out() -> bool:
    if _startup_marker() == "0":
        return True
    try:
        return db.get_setting("startup_disabled_by_user", "0") == "1"
    except Exception:
        return False


def startup_status() -> dict:
    spec = _startup_spec()
    path = startup_shortcut()
    exists = os.path.exists(path)
    info = _read_shortcut(path) if exists else None
    target = info["target"] if info else ""
    arguments = info["arguments"] if info else ""
    expected_target = spec["target"]
    expected_args = spec["arguments"]
    target_exists = os.path.exists(expected_target)
    matching = bool(
        info
        and _norm_path(target) == _norm_path(expected_target)
        and _norm_args(arguments) == _norm_args(expected_args)
    )
    valid = bool(exists and info and matching and target_exists)
    if valid:
        reason = "Startup shortcut points to this TimeArc install."
    elif not exists:
        reason = "No startup shortcut."
    elif info is None:
        reason = "Could not read the startup shortcut."
    elif not target_exists:
        reason = f"Expected launcher not found at {expected_target}."
    elif not matching:
        reason = f"Startup shortcut points to another copy ({target or 'unknown target'})."
    else:
        reason = "Startup shortcut is not valid."
    return {
        "enabled": valid,
        "valid": valid,
        "exists": exists,
        "installed": bool(getattr(sys, "frozen", False)),
        "shortcut": path,
        "target": target,
        "arguments": arguments,
        "workdir": info["workdir"] if info else "",
        "expectedTarget": expected_target,
        "expectedArguments": expected_args,
        "reason": reason,
        "optedOut": _opted_out(),
    }


def startup_enabled() -> bool:
    return bool(startup_status()["enabled"])


def set_startup(enable: bool) -> bool:
    path = startup_shortcut()
    legacy = legacy_startup_shortcut()
    if not enable:
        for item in (path, legacy):
            if os.path.exists(item):
                os.remove(item)
        try:
            db.set_setting("startup_disabled_by_user", "1")
        except Exception:
            pass
        _write_startup_marker(False)
        return False
    spec = _startup_spec()
    target = spec["target"]
    arguments = spec["arguments"]
    workdir = spec["workdir"]
    os.makedirs(startup_dir(), exist_ok=True)
    icon = os.path.join(BASE_DIR, "TimeArc.ico")
    if not os.path.exists(icon):
        icon = target
    script = (
        "$ErrorActionPreference='Stop';"
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut(" + _ps_quote(path) + ");"
        "$s.TargetPath = " + _ps_quote(target) + ";"
        "$s.Arguments = " + _ps_quote(arguments) + ";"
        "$s.WorkingDirectory = " + _ps_quote(workdir) + ";"
        "$s.IconLocation = " + _ps_quote(icon) + ";"
        "$s.WindowStyle = 1;"
        "$s.Description = 'TimeArc - local screen time tracker';"
        "$s.Save()"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if result.returncode != 0 or not os.path.exists(path):
        return False
    if os.path.exists(legacy):
        os.remove(legacy)
    _write_startup_marker(True)
    try:
        db.set_setting("startup_disabled_by_user", "0")
    except Exception:
        pass
    return startup_enabled()


def ensure_startup() -> dict:
    """Make an installed copy start at sign-in unless the user opted out."""
    status = startup_status()
    if not getattr(sys, "frozen", False):
        return status
    if os.environ.get("TIMearc_DISABLE_AUTOSTART", "").strip().lower() in (
        "1", "true", "yes", "on",
    ):
        return status
    if status.get("optedOut"):
        return status
    if not status["enabled"]:
        if set_startup(True):
            return startup_status()
    return status


def cleanup_stale_shortcuts() -> None:
    """Remove the old top-level Start Menu shortcut from source-tree builds."""
    if not getattr(sys, "frozen", False):
        return
    stale = os.path.join(start_menu_programs_dir(), "TimeArc.lnk")
    if not os.path.exists(stale):
        return
    spec = _startup_spec()
    installed_dir = os.path.normcase(os.path.dirname(os.path.abspath(spec["target"])))
    info = _read_shortcut(stale)
    target = info["target"] if info else ""
    target_dir = (os.path.normcase(os.path.dirname(os.path.abspath(target)))
                  if target else "")
    if not info or not target or not os.path.exists(target) or target_dir != installed_dir:
        try:
            os.remove(stale)
        except OSError:
            pass


def migrate_startup_shortcut() -> None:
    legacy = legacy_startup_shortcut()
    if not os.path.exists(legacy):
        return
    if os.path.exists(startup_shortcut()):
        os.remove(legacy)
    else:
        set_startup(True)


def open_folder(which: str) -> dict:
    path = startup_dir() if which == "startup" else db.DATA_DIR
    os.makedirs(path, exist_ok=True)
    subprocess.Popen(["explorer", os.path.normpath(path)])
    return {"opened": path}


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = f"TimeArc/{VERSION}"

    def log_message(self, fmt, *args):  # keep the console readable
        if "/api/" in (args[0] if args else ""):
            return
        # A windowed (console=False) PyInstaller build has sys.stderr = None.
        # Never let access logging break static file responses in that build.
        stream = sys.stderr
        if stream is None:
            return
        try:
            stream.write("%s - %s\n" % (self.address_string(), fmt % args))
        except (OSError, ValueError):
            pass

    # -- helpers ------------------------------------------------------------
    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def json(self, data, status: int = 200):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def error(self, message: str, status: int = 400):
        self.json({"ok": False, "error": message}, status)

    def read_json(self) -> dict:
        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length or 0)
        except (TypeError, ValueError):
            raise ApiError("Invalid Content-Length header") from None
        if length < 0:
            raise ApiError("Invalid Content-Length header")
        if length > MAX_JSON_BYTES:
            raise ApiError("Request body is too large", 413)
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ApiError("Incomplete request body")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ApiError("Request body must be valid JSON") from None
        if not isinstance(data, dict):
            raise ApiError("Request body must be a JSON object")
        return data

    # -- request guard ------------------------------------------------------
    def _bound_port(self) -> int:
        try:
            return int(self.server.server_address[1])
        except (AttributeError, IndexError, TypeError, ValueError):
            return PORT

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        port = self._bound_port()
        return origin.strip().lower() in {
            f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    def _discard_body(self, limit: int = 256 * 1024) -> None:
        """Drain a bounded request body before rejecting, so the client
        receives the error response instead of a connection reset."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            return
        remaining = min(max(length, 0), limit)
        while remaining > 0:
            chunk = self.rfile.read(min(65536, remaining))
            if not chunk:
                break
            remaining -= len(chunk)

    def _reject(self, message: str, status: int) -> bool:
        self._discard_body()
        self.error(message, status)
        return False

    def _check_request(self, require_json: bool) -> bool:
        port = self._bound_port()
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            return self._reject("Forbidden host", 403)
        if not self._origin_allowed():
            return self._reject("Forbidden origin", 403)
        if require_json:
            media = (self.headers.get("Content-Type") or "").split(";", 1)[0]
            if media.strip().lower() != "application/json":
                return self._reject("Content-Type must be application/json", 415)
        return True

    # -- routes -------------------------------------------------------------
    def do_GET(self):
        if not self._check_request(False):
            return
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path.startswith("/api/"):
                return self.api_get(path, query)
            return self.serve_static(path)
        except Exception as exc:
            # log.exception writes to app.log through the launcher's handler
            # and never touches sys.stderr (which is None in a windowed build).
            log.exception("GET %s failed", path)
            return self.json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        if not self._check_request(True):
            return
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            payload = self.read_json() if path.startswith("/api/") else {}
            return self.api_post(path, payload)
        except ApiError as exc:
            return self.error(exc.message, exc.status)
        except Exception as exc:
            log.exception("POST %s failed", path)
            return self.json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)

    def api_get(self, path: str, query: dict):
        if path == "/api/health":
            return self.json({"ok": True, "tracker": tracker.status()})

        if path == "/api/tray":
            return self.json({"ok": True, "data": build_tray()})

        if path == "/api/summary":
            day = (query.get("date") or [date.today().isoformat()])[0]
            if not valid_day(day):
                return self.error("date must be YYYY-MM-DD")
            return self.json({"ok": True, "data": build_summary(day)})

        if path == "/api/calendar":
            month = (query.get("month") or [date.today().strftime("%Y-%m")])[0]
            if not valid_month(month):
                return self.error("month must be YYYY-MM")
            return self.json({"ok": True, "data": build_calendar(month)})

        if path == "/api/diagnostics":
            return self.json({"ok": True, "data": build_diagnostics()})

        if path == "/api/settings":
            return self.json({"ok": True, "data": public_settings()})

        if path == "/api/categories":
            return self.json({"ok": True, "data": {
                "apps": db.category_map("app"),
                "sites": db.category_map("site"),
                "colors": db.CATEGORY_COLORS,
            }})

        if path == "/api/pomodoro":
            day = (query.get("date") or [date.today().isoformat()])[0]
            if not valid_day(day):
                return self.error("date must be YYYY-MM-DD")
            with db.connect() as conn:
                rows = [dict(r) for r in conn.execute(
                    "SELECT * FROM pomodoros WHERE day=? ORDER BY ended_ts DESC", (day,))]
            today = date.today().isoformat()
            with db.connect() as conn:
                focus = conn.execute(
                    "SELECT COUNT(*) c, COALESCE(SUM(minutes),0) m FROM pomodoros"
                    " WHERE day=? AND kind='focus'", (today,)).fetchone()
                week = conn.execute(
                    "SELECT day, COALESCE(SUM(minutes),0) m FROM pomodoros"
                    " WHERE kind='focus' GROUP BY day ORDER BY day DESC LIMIT 7"
                ).fetchall()
            return self.json({"ok": True, "data": {
                "sessions": rows,
                "todayFocus": focus["c"],
                "todayMinutes": focus["m"],
                "week": [dict(r) for r in week],
            }})

        if path == "/api/export.csv":
            return self.export_csv(query)

        if path == "/api/startup":
            return self.json({"ok": True, "data": startup_status()})

        if path == "/api/update":
            return self.json({"ok": True, "data": updater.get_state()})

        return self.error("Not found", 404)

    def api_post(self, path: str, payload: dict):
        if path == "/api/settings":
            if not payload:
                return self.error("No settings provided")
            clean = {}
            for key, value in payload.items():
                if key in ("sample_interval", "idle_threshold"):
                    try:
                        clean[key] = str(parse_int(value, key, 1, 3600))
                    except ValueError as exc:
                        return self.error(str(exc))
                elif key in ("collect_enabled", "auto_backup", "auto_update_check"):
                    try:
                        clean[key] = "1" if parse_bool(value, key) else "0"
                    except ValueError as exc:
                        return self.error(str(exc))
                elif key in ("profile_name", "profile_email"):
                    try:
                        clean[key] = require_text(value, key)[:160]
                    except ValueError as exc:
                        return self.error(str(exc))
                elif key == "week_start":
                    if value not in ("monday", "sunday"):
                        return self.error("week_start must be monday or sunday")
                    clean[key] = value
                else:
                    return self.error(f"Unknown setting: {key}")
            db.set_settings(clean)
            action = None
            if "collect_enabled" in clean:
                action = set_monitoring(clean["collect_enabled"] == "1")
            data = public_settings()
            if action is not None:
                data["monitoringAction"] = action
            return self.json({"ok": True, "data": data})

        if path == "/api/limits":
            app = payload.get("app")
            if not isinstance(app, str) or not app.strip():
                return self.error("app is required")
            app = app.strip()
            if len(app) > 200:
                return self.error("app must be at most 200 characters")
            if "seconds" not in payload:
                return self.error("seconds is required")
            try:
                seconds = parse_int(payload.get("seconds"), "seconds",
                                    0, MAX_LIMIT_SECONDS)
                enabled = 1 if parse_bool(payload.get("enabled", True),
                                          "enabled") else 0
            except ValueError as exc:
                return self.error(str(exc))
            if seconds == 0:
                with db.connect() as conn:
                    conn.execute("DELETE FROM limits WHERE app=?", (app,))
            else:
                with db.connect() as conn:
                    conn.execute(
                        "INSERT INTO limits(app, seconds, enabled) VALUES(?,?,?)"
                        " ON CONFLICT(app) DO UPDATE SET seconds=excluded.seconds,"
                        " enabled=excluded.enabled",
                        (app, seconds, enabled),
                    )
            return self.json({"ok": True})

        if path == "/api/categories":
            app = payload.get("app")
            category = payload.get("category")
            kind = payload.get("kind", "app")
            if kind not in ("app", "site"):
                return self.error("kind must be app or site")
            if not isinstance(app, str) or not app.strip():
                return self.error("app is required")
            app = app.strip()
            if not isinstance(category, str) or category not in db.CATEGORY_COLORS:
                return self.error("app and a known category are required")
            mapping = db.category_map(kind)
            mapping[app] = category
            db.save_category_map(kind, mapping)
            with db.connect() as conn:
                if kind == "site":
                    conn.execute("UPDATE sessions SET category=? WHERE site=?", (category, app))
                else:
                    conn.execute("UPDATE sessions SET category=? WHERE app=?", (category, app))
            return self.json({"ok": True})

        if path == "/api/pomodoro":
            try:
                minutes = parse_int(payload.get("minutes", 25), "minutes", 1, 240)
                kind = payload.get("kind", "focus")
                if kind not in ("focus", "break"):
                    return self.error("kind must be focus or break")
                raw_started = payload.get("started_ts")
                if raw_started is None:
                    started = int(time.time()) - minutes * 60
                else:
                    started = parse_int(raw_started, "started_ts", 0, 4102444800)
            except ValueError as exc:
                return self.error(str(exc))
            now = int(time.time())
            with db.connect() as conn:
                conn.execute(
                    "INSERT INTO pomodoros(day, started_ts, ended_ts, minutes, kind)"
                    " VALUES(?,?,?,?,?)",
                    (date.today().isoformat(), started, now, minutes, kind),
                )
            return self.json({"ok": True})

        if path == "/api/backup":
            return self.json({"ok": True, "data": db.backup_database()})

        if path == "/api/data/add-demo":
            res = db.seed_demo()
            return self.json({"ok": True, "added": res["added"], "day": res["day"]})

        if path == "/api/data/clear-demo":
            removed = db.clear_demo()
            return self.json({"ok": True, "removed": removed})

        if path == "/api/data/reset":
            db.wipe_sessions()
            return self.json({"ok": True})

        if path == "/api/onboarding/dismiss":
            db.dismiss(str(payload.get("key", "welcome")))
            return self.json({"ok": True})

        if path == "/api/tracker/restart":
            return self.json({"ok": True, "result": restart_tracker()})

        if path == "/api/startup":
            if "enable" not in payload:
                return self.error("enable is required")
            try:
                enable = parse_bool(payload.get("enable"), "enable")
            except ValueError as exc:
                return self.error(str(exc))
            ok = set_startup(enable)
            if enable and not ok:
                return self.error("Could not create the startup shortcut", 500)
            return self.json({"ok": True, "data": startup_status()})

        if path == "/api/open-folder":
            return self.json({"ok": True, "data": open_folder(str(payload.get("which", "data")))})

        if path == "/api/focus":
            if FOCUS_HANDLER is not None:
                FOCUS_HANDLER()
            return self.json({"ok": True})

        if path == "/api/window-closed":
            if WINDOW_CLOSED_HANDLER is not None:
                WINDOW_CLOSED_HANDLER(payload if isinstance(payload, dict) else {})
            return self.json({"ok": True})

        if path == "/api/update/check":
            return self.json({"ok": True, "data": updater.check_for_update(force=True)})

        if path == "/api/update/install":
            res = updater.begin_install(QUIT_HANDLER or (lambda: None))
            if not res.get("ok"):
                return self.error(res.get("error", "Could not start the update"),
                                  int(res.get("status", 500)))
            return self.json({"ok": True, "installing": True,
                              "version": res["version"]})

        if path == "/api/notify-test":
            notifier = NOTIFIER
            if notifier is None:
                return self.error("Notifications are not available", 503)
            try:
                shown = notifier(
                    "Notifications are on - TimeArc will nudge you like this.", "TimeArc")
            except Exception as exc:
                log.warning("notification test failed: %s", exc)
                return self.error("Notifications are not available", 503)
            if shown is False:
                return self.error("Notifications are not available", 503)
            return self.json({"ok": True})

        if path == "/api/quit":
            if QUIT_HANDLER is not None:
                QUIT_HANDLER()
            return self.json({"ok": True})

        return self.error("Not found", 404)

    def export_csv(self, query: dict):
        day = (query.get("date") or [""])[0]
        if day and not valid_day(day):
            return self.error("date must be YYYY-MM-DD")
        with db.connect() as conn:
            if day:
                rows = conn.execute(
                    "SELECT * FROM sessions WHERE day=? ORDER BY start_ts", (day,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM sessions ORDER BY start_ts").fetchall()
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["day", "start", "end", "seconds", "app", "site", "category",
                         "channel", "title", "source"])
        for r in rows:
            writer.writerow([
                r["day"],
                datetime.fromtimestamp(r["start_ts"]).isoformat(timespec="seconds"),
                datetime.fromtimestamp(r["end_ts"]).isoformat(timespec="seconds"),
                r["seconds"], r["app"], r["site"] or "", r["category"],
                r["channel"], r["title"] or "", r["source"],
            ])
        body = buf.getvalue().encode("utf-8-sig")
        name = f"timearc-{day or 'all'}.csv"
        self._send(200, body, "text/csv; charset=utf-8",
                   {"Content-Disposition": f'attachment; filename="{name}"'})

    # -- static -------------------------------------------------------------
    def serve_static(self, path: str):
        if path in ("", "/"):
            path = "/index.html"
        rel = path.lstrip("/").replace("\\", "/")
        web_root = os.path.realpath(WEB_DIR)
        target = os.path.realpath(os.path.join(WEB_DIR, rel))
        try:
            inside = os.path.commonpath([web_root, target]) == web_root
        except ValueError:
            inside = False
        if not inside:
            return self.error("Forbidden", 403)
        if os.path.isdir(target):
            target = os.path.join(target, "index.html")
        if not os.path.exists(target):
            # single page app fallback
            if "." not in os.path.basename(rel):
                target = os.path.join(WEB_DIR, "index.html")
            else:
                return self.error("Not found", 404)
        ext = os.path.splitext(target)[1].lower()
        ctype = MIME.get(ext, "application/octet-stream")
        with open(target, "rb") as handle:
            body = handle.read()
        self._send(200, body, ctype)


def public_settings() -> dict:
    settings = db.get_settings()
    safe = {k: v for k, v in settings.items() if k not in ("app_categories", "site_categories")}
    safe["collect_enabled"] = "1" if truthy(settings.get("collect_enabled", "1")) else "0"
    safe["app_categories"] = json.loads(settings.get("app_categories", "{}"))
    safe["site_categories"] = json.loads(settings.get("site_categories", "{}"))
    safe["database"] = DB_PATH
    safe["version"] = VERSION
    safe["notifications"] = NOTIFIER is not None
    return safe


PORT = 8787


def find_port(start: int = 8787, attempts: int = 25) -> int:
    for port in range(start, start + attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free port found")


def create_server(port: int = 8787, start_tracker_process: bool = True):
    """Prepare the database and return an HTTP server bound to loopback.

    The packaged launcher starts this server in a thread; the source-tree
    ``main()`` serves it on the main thread.  Port selection and the tracker
    heartbeat are shared by both paths.
    """
    global PORT
    db.init_db()
    migrate_startup_shortcut()
    cleanup_stale_shortcuts()
    ensure_startup()
    PORT = find_port(port or 8787)
    if start_tracker_process:
        if _monitoring_enabled():
            start_tracker()
        else:
            # Monitoring was stopped explicitly; enforce it even if an older
            # tracker process survived an upgrade or crash.
            stop_tracker()
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    return httpd, PORT


def main() -> None:
    global PORT
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-tracker", action="store_true")
    args = parser.parse_args()

    server, port = create_server(args.port, not args.no_tracker)
    url = f"http://127.0.0.1:{port}/"
    print("TimeArc")
    print(f"  dashboard : {url}")
    print(f"  database  : {DB_PATH}")
    print("  stop      : Ctrl+C")

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server (tracker keeps running in the background).")
        server.shutdown()


if __name__ == "__main__":
    main()
