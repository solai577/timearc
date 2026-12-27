"""Foreground-window tracker for TimeArc (Windows).

Samples the active window every few seconds and appends to ./data/usage.db.
No network access, no keystrokes, no screenshots - only app name, process,
window title (used to label websites) and timing.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import time
from datetime import datetime, timedelta

import db

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetLastInputInfo.argtypes = [ctypes.c_void_p]
user32.GetLastInputInfo.restype = wt.BOOL

kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)
]
kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
kernel32.GetExitCodeProcess.restype = wt.BOOL
kernel32.GetTickCount64.restype = ctypes.c_ulonglong

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
TRACKER_MUTEX = "TimeArcTracker"
STOP_PID_META = "tracker_stop_pid"

BROWSERS = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
    "vivaldi.exe", "arc.exe", "chromium.exe", "thorium.exe", "librewolf.exe",
}

APP_NAMES = {
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "brave.exe": "Brave",
    "opera.exe": "Opera",
    "vivaldi.exe": "Vivaldi",
    "arc.exe": "Arc",
    "chromium.exe": "Chromium",
    "code.exe": "Visual Studio Code",
    "cursor.exe": "Cursor",
    "devenv.exe": "Visual Studio",
    "windowsterminal.exe": "Windows Terminal",
    "powershell.exe": "PowerShell",
    "pwsh.exe": "PowerShell",
    "cmd.exe": "Command Prompt",
    "conhost.exe": "Command Prompt",
    "explorer.exe": "File Explorer",
    "notepad.exe": "Notepad",
    "notepad++.exe": "Notepad++",
    "calc.exe": "Calculator",
    "snippingtool.exe": "Snipping Tool",
    "mspaint.exe": "Paint",
    "systemsettings.exe": "Settings",
    "applicationframehost.exe": "Windows app",
    "spotify.exe": "Spotify",
    "vlc.exe": "VLC media player",
    "discord.exe": "Discord",
    "telegram.exe": "Telegram",
    "whatsapp.exe": "WhatsApp",
    "slack.exe": "Slack",
    "teams.exe": "Microsoft Teams",
    "ms-teams.exe": "Microsoft Teams",
    "excel.exe": "Microsoft Excel",
    "winword.exe": "Microsoft Word",
    "powerpnt.exe": "Microsoft PowerPoint",
    "outlook.exe": "Outlook",
    "obsidian.exe": "Obsidian",
    "notion.exe": "Notion",
    "steam.exe": "Steam",
    "steamwebhelper.exe": "Steam",
    "figma.exe": "Figma",
    "androidstudio64.exe": "Android Studio",
    "idea64.exe": "IntelliJ IDEA",
    "pycharm64.exe": "PyCharm",
    "git-bash.exe": "Git Bash",
    "mintty.exe": "Git Bash",
    "wsl.exe": "WSL",
    "taskmgr.exe": "Task Manager",
    "control.exe": "Control Panel",
    "photos.exe": "Photos",
    "music.ui.exe": "Media Player",
    "zune.exe": "Media Player",
    "video.ui.exe": "Media Player",
    "wmplayer.exe": "Media Player",
    "gamebar.exe": "Game Bar",
    "searchhost.exe": "Windows Search",
    "startmenuexperiencehost.exe": "Start Menu",
    "shellexperiencehost.exe": "Windows Shell",
    "lockapp.exe": "Lock Screen",
    "logonui.exe": "Lock Screen",
    "dwm.exe": "Desktop",
    "postman.exe": "Postman",
    "docker desktop.exe": "Docker Desktop",
    "obs64.exe": "OBS Studio",
    "zoom.exe": "Zoom",
    "skype.exe": "Skype",
}

SITE_KEYWORDS = [
    ("youtube", "YouTube"),
    ("netflix", "Netflix"),
    ("twitch", "Twitch"),
    ("prime video", "Prime Video"),
    ("disney+", "Disney+"),
    ("hulu", "Hulu"),
    ("spotify", "Spotify"),
    ("soundcloud", "SoundCloud"),
    ("instagram", "Instagram"),
    ("facebook", "Facebook"),
    ("reddit", "Reddit"),
    ("linkedin", "LinkedIn"),
    ("discord", "Discord"),
    ("whatsapp", "WhatsApp"),
    ("telegram", "Telegram"),
    ("twitter", "X"),
    ("x.com", "X"),
    ("github", "GitHub"),
    ("gitlab", "GitLab"),
    ("stack overflow", "Stack Overflow"),
    ("stackoverflow", "Stack Overflow"),
    ("notion", "Notion"),
    ("figma", "Figma"),
    ("google docs", "Google Docs"),
    ("google sheets", "Google Sheets"),
    ("google slides", "Google Slides"),
    ("gmail", "Gmail"),
    ("outlook", "Outlook"),
    ("chatgpt", "ChatGPT"),
    ("claude", "Claude"),
    ("localhost", "Localhost"),
    ("127.0.0.1", "Localhost"),
    ("wikipedia", "Wikipedia"),
    ("hacker news", "Hacker News"),
    ("news.ycombinator", "Hacker News"),
    ("medium", "Medium"),
    ("substack", "Substack"),
    ("coursera", "Coursera"),
    ("udemy", "Udemy"),
    ("amazon", "Amazon"),
    ("ebay", "eBay"),
    ("tiktok", "TikTok"),
    ("bilibili", "Bilibili"),
    ("google search", "Google"),
    ("google", "Google"),
]

BROWSER_SUFFIXES = [
    " - Google Chrome",
    " - Microsoft\u200b Edge",
    " - Microsoft Edge",
    " - Mozilla Firefox",
    " — Mozilla Firefox",
    " - Brave",
    " - Opera",
    " - Vivaldi",
    " - Arc",
    " - Chromium",
    " and 1 more page - Personal - Microsoft Edge",
]

SKIP_TITLES = {"Program Manager", "Windows Default Lock Screen", ""}
SKIP_EXES = {"lockapp.exe", "logonui.exe", "searchhost.exe", "startmenuexperiencehost.exe",
             "shellexperiencehost.exe", "dwm.exe", "textinputhost.exe",
             "windowsinputexperience.exe"}
SELF_EXES = {"timearc.exe"}


def _is_self_window(exe_file: str, title: str) -> bool:
    """True for TimeArc's own dashboard window.

    The packaged app is a native pywebview/WebView2 window, so its process is
    ``TimeArc.exe`` rather than a browser.  The source-tree build still uses a
    Chrome/Edge app window; keep that title-based check for it.
    """
    low_exe = exe_file.lower()
    if low_exe in SELF_EXES:
        return True
    if low_exe not in BROWSERS:
        return False
    low = " ".join(title.lower().split())
    return (low == "timearc" or low.endswith(" \u00b7 timearc")
            or low.endswith(" - timearc"))


def _window_title(hwnd) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def _window_pid(hwnd) -> int:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _process_path(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wt.DWORD(2048)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
    finally:
        kernel32.CloseHandle(handle)
    return ""


def _now() -> int:
    return int(time.time())


def _idle_ms_from_ticks(tick64: int, dw_time: int) -> int:
    """GetLastInputInfo stores a 32-bit tick count; GetTickCount64 keeps growing.

    After ~49.7 days of uptime the raw subtraction wraps by 2**32 and the
    tracker would think the user has been idle forever.  Mask the delta.
    """
    return (int(tick64) - int(dw_time)) & 0xFFFFFFFF


def _idle_seconds() -> float:
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    return max(0.0, _idle_ms_from_ticks(kernel32.GetTickCount64(), info.dwTime) / 1000.0)


def _friendly_name(exe_file: str, title: str) -> str:
    exe_file = exe_file.lower()
    if exe_file in APP_NAMES:
        name = APP_NAMES[exe_file]
    else:
        stem = os.path.splitext(exe_file)[0]
        name = stem.replace("_", " ").replace("-", " ").strip().title()
    if exe_file == "explorer.exe" and title and title != "Program Manager":
        return "File Explorer"
    if exe_file == "applicationframehost.exe" and title:
        head = title.split(" - ")[0].strip()
        if head:
            return head
    return name


def _strip_browser_suffix(title: str) -> str:
    out = title
    for suffix in BROWSER_SUFFIXES:
        if out.endswith(suffix):
            out = out[: -len(suffix)]
            break
    for tail in (" - Personal", " - Work", " - InPrivate"):
        if out.endswith(tail):
            out = out[: -len(tail)]
    return out.strip()


def _detect_site(title: str) -> str | None:
    low = title.lower()
    for needle, label in SITE_KEYWORDS:
        if needle in low:
            return label
    return None


def probe() -> dict | None:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    title = _window_title(hwnd)
    pid = _window_pid(hwnd)
    path = _process_path(pid)
    exe_file = os.path.basename(path).lower() if path else ""
    app = _friendly_name(exe_file, title)
    idle = _idle_seconds()

    host_pid = os.environ.get("TIMearc_HOST_PID", "")
    if host_pid and str(pid) == host_pid:
        return {"skip": True, "self": True, "idle": idle, "app": app,
                "exe": exe_file, "title": title, "pid": pid}

    if not title or title in SKIP_TITLES or exe_file in SKIP_EXES:
        return {"skip": True, "idle": idle, "app": app, "exe": exe_file,
                "title": title, "pid": pid}

    # Never count TimeArc looking at its own dashboard as browser time.
    if _is_self_window(exe_file, title):
        return {"skip": True, "self": True, "idle": idle, "app": app,
                "exe": exe_file, "title": title, "pid": pid}

    # Browsers are desktop apps too; the tab title is kept as website metadata.
    channel = "desktop"
    site = None
    clean_title = title
    if exe_file in BROWSERS:
        clean_title = _strip_browser_suffix(title)
        site = _detect_site(clean_title)

    return {
        "skip": False,
        "app": app,
        "exe": exe_file,
        "title": clean_title[:400],
        "site": site,
        "channel": channel,
        "idle": round(idle, 1),
        "pid": pid,
    }


def _category_for(app: str, site: str | None, app_map: dict, site_map: dict) -> str:
    if site:
        key = site.lower()
        if key in site_map:
            return site_map[key]
    key = app.lower()
    if key in app_map:
        return app_map[key]
    return "Other"


def _lower_keys(mapping: dict) -> dict:
    return {str(k).lower(): v for k, v in mapping.items()}


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _day_of(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _day_start(ts: int) -> int:
    d = datetime.fromtimestamp(ts).date()
    return int(datetime(d.year, d.month, d.day).timestamp())


def _next_midnight(ts: int) -> int:
    d = datetime.fromtimestamp(ts).date() + timedelta(days=1)
    return int(datetime(d.year, d.month, d.day).timestamp())


def _gap_limit(interval: int) -> int:
    """Seconds without a sample before the gap is treated as absent time."""
    return max(25, int(interval) * 2 + 5)


class Recorder:
    def __init__(self, run_id: int | None = None) -> None:
        self.session: dict | None = None
        self.last_sample = 0
        self.config = {}
        self.run_id = run_id

    def refresh_config(self) -> None:
        try:
            settings = db.get_settings()
            self.config = {
                "interval": max(1, int(float(settings.get("sample_interval", "5")))),
                "idle": max(15, int(float(settings.get("idle_threshold", "120")))),
                "enabled": _truthy(settings.get("collect_enabled", "1")),
                "app_map": _lower_keys(json.loads(settings.get("app_categories", "{}"))),
                "site_map": _lower_keys(json.loads(settings.get("site_categories", "{}"))),
            }
        except Exception:
            self.config = {
                "interval": 5, "idle": 120, "enabled": True,
                "app_map": {}, "site_map": {},
            }

    # -- db helpers ---------------------------------------------------------
    def _open(self, info: dict, start_ts: int) -> None:
        category = _category_for(info["app"], info.get("site"), self.config["app_map"],
                                 self.config["site_map"])
        with db.connect() as conn:
            cur = conn.execute(
                "INSERT INTO sessions(day, app, exe, site, title, category, channel,"
                " start_ts, end_ts, seconds, source)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,'tracker')",
                (_day_of(start_ts), info["app"], info["exe"], info.get("site"),
                 info.get("title"), category, info["channel"], start_ts, start_ts, 0),
            )
            row_id = cur.lastrowid
        self.session = {
            "id": row_id, "key": (info["app"], info.get("site"), info["channel"]),
            "start": start_ts, "day": _day_of(start_ts), "info": info,
        }

    def _extend(self, end_ts: int) -> None:
        if not self.session:
            return
        end_ts = max(end_ts, self.session["start"])
        with db.connect() as conn:
            conn.execute(
                "UPDATE sessions SET end_ts=?, seconds=? WHERE id=?",
                (end_ts, end_ts - self.session["start"], self.session["id"]),
            )

    def _close(self, end_ts: int) -> None:
        if not self.session:
            return
        start = self.session["start"]
        end_ts = max(end_ts, start)
        with db.connect() as conn:
            if end_ts > start:
                conn.execute(
                    "UPDATE sessions SET end_ts=?, seconds=? WHERE id=?",
                    (end_ts, end_ts - start, self.session["id"]),
                )
            else:
                # Nothing was observed for this window; don't leave a 0s row.
                conn.execute("DELETE FROM sessions WHERE id=?", (self.session["id"],))
        self.session = None

    def _finish(self, now: int, state: str, current_app: str = "") -> None:
        db.set_meta("last_sample", str(now))
        db.set_meta("state", state)
        db.set_meta("current_app", current_app)
        if state == "tracking":
            db.set_meta("tracker_pid", str(os.getpid()))
        if self.run_id:
            db.touch_tracker_run(self.run_id, now)
        self.last_sample = now

    def stop(self, now: int | None = None) -> None:
        """Close the current session and heartbeat as intentionally stopped.

        Called when the user stops monitoring.  A sleep/suspend gap ends at the
        last heartbeat, exactly like a normal tick, so time the PC was asleep is
        never credited or covered by a tracker run.
        """
        now = _now() if now is None else int(now)
        interval = max(1, int(self.config.get("interval", 5)))
        if self.last_sample and now - self.last_sample > _gap_limit(interval):
            self._close(self.last_sample)
            if self.run_id:
                db.end_tracker_run(self.run_id, self.last_sample)
                self.run_id = None
            db.set_meta("last_sample", str(self.last_sample))
            db.set_meta("state", "stopped")
            db.set_meta("current_app", "")
        else:
            self._close(now)
            self._finish(now, "stopped", "")

    # -- main ---------------------------------------------------------------
    def tick(self) -> None:
        now = _now()
        cfg = self.config
        interval = max(1, int(cfg.get("interval", 5)))

        had_gap = False
        if self.last_sample and now - self.last_sample > _gap_limit(interval):
            # Machine slept / process was suspended: end at the last known
            # heartbeat and start a fresh coverage run; never credit the gap.
            self._close(self.last_sample)
            had_gap = True
            if self.run_id:
                db.end_tracker_run(self.run_id, self.last_sample)
                self.run_id = db.start_tracker_run(os.getpid(), now)

        info = probe()

        if not cfg.get("enabled", True):
            self._close(now)
            self._finish(now, "stopped")
            return

        midnight_carry = 0
        if self.session and self.session["day"] != _day_of(now):
            boundary = _day_start(now)
            if not had_gap and self.session["day"] == _day_of(boundary - 1):
                midnight_carry = boundary
            self._close(boundary)

        if not info or info.get("skip"):
            self._close(now)
            if not info:
                state = "no-window"
            elif info.get("self"):
                state = "excluded"
            else:
                state = "idle"
            self._finish(now, state)
            return

        if info.get("idle", 0) >= cfg["idle"]:
            if self.session:
                last_input = int(now - info["idle"]) + 2
                end = max(self.session["start"], min(now, last_input))
                self._close(end)
            self._finish(now, "idle")
            return

        key = (info["app"], info.get("site"), info["channel"])
        if self.session and self.session["key"] == key:
            self._extend(now)
        else:
            self._close(now)
            if midnight_carry:
                self._open(info, midnight_carry)
                self._extend(now)
            else:
                self._open(info, now)
        self._finish(now, "tracking", info["app"])


def _acquire_tracker_mutex():
    """One sampler per desktop session, even after a launcher restart."""
    name = os.environ.get("TIMearc_TRACKER_MUTEX") or TRACKER_MUTEX
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return None
    return handle


def _stop_requested(pid: int | None = None) -> bool:
    """True when the server asked this specific tracker process to stop."""
    target = os.getpid() if pid is None else int(pid)
    try:
        return db.get_meta(STOP_PID_META, "") == str(target)
    except Exception:
        return False


def _wait_or_stop(seconds: float, should_stop, sleep=time.sleep,
                  step: float = 0.25) -> bool:
    """Sleep up to ``seconds`` but wake quickly to honor a stop request."""
    deadline = time.monotonic() + max(0.0, float(seconds))
    while True:
        if should_stop():
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        sleep(min(step, remaining))


def _loop(recorder, sleep=time.sleep, should_stop=None) -> bool:
    """Sample until stopped; re-read settings every tick.

    Returns True when monitoring was stopped intentionally (``stop()`` was
    recorded) and False only if a test double aborts the loop another way.
    ``should_stop`` is polled during the wait so stopping monitoring closes the
    session and unloads the tracker in well under a second instead of waiting
    for the next full sample interval.
    """
    while True:
        try:
            recorder.refresh_config()
            if should_stop is not None and should_stop():
                recorder.stop()
                return True
            if not recorder.config.get("enabled", True):
                recorder.stop()
                return True
            recorder.tick()
        except Exception as exc:  # keep the daemon alive no matter what
            db.set_meta("last_error", f"{type(exc).__name__}: {exc}")
            db.set_meta("last_sample", str(_now()))
        interval = recorder.config.get("interval", 5)
        if should_stop is None:
            sleep(interval)
        elif _wait_or_stop(interval, should_stop, sleep=sleep):
            try:
                recorder.stop()
            except Exception as exc:
                db.set_meta("last_error", f"{type(exc).__name__}: {exc}")
            return True


def run(once: bool = False) -> None:
    handle = None
    if not once:
        handle = _acquire_tracker_mutex()
        if handle is None:
            return
    recorder = None
    try:
        db.init_db()
        recorder = Recorder()
        recorder.refresh_config()

        if once:
            info = probe()
            print(json.dumps(info, indent=2, ensure_ascii=False))
            return

        if not recorder.config.get("enabled", True):
            # Monitoring is off: never touch runtime metadata, open a coverage
            # run or sample anything.  The server normally refuses to spawn a
            # tracker while monitoring is off; this is the second line of
            # defence for direct launches.
            if db.get_meta("tracker_pid", "") == str(os.getpid()):
                db.set_meta("tracker_pid", "")
                db.set_meta("state", "stopped")
                db.set_meta("current_app", "")
            return

        started = _now()
        db.set_meta("tracker_pid", str(os.getpid()))
        db.set_meta("tracker_started", str(started))
        db.set_meta("state", "starting")
        pid = os.getpid()
        recorder.run_id = db.start_tracker_run(pid, started)
        _loop(recorder, should_stop=lambda: _stop_requested(pid))
    finally:
        if recorder is not None and recorder.run_id:
            try:
                db.end_tracker_run(recorder.run_id, recorder.last_sample or _now())
            except Exception:
                pass
        try:
            own_pid = str(os.getpid())
            if db.get_meta("tracker_pid", "") == own_pid:
                db.set_meta("tracker_pid", "")
                db.set_meta("state", "stopped")
                db.set_meta("current_app", "")
            if db.get_meta(STOP_PID_META, "") == own_pid:
                db.set_meta(STOP_PID_META, "")
        except Exception:
            pass
        if handle:
            kernel32.CloseHandle(handle)


def pid_alive(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = wt.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


_pid_alive = pid_alive


def status() -> dict:
    db.init_db()
    now = _now()
    last = int(float(db.get_meta("last_sample", "0") or 0))
    pid = db.get_meta("tracker_pid", "")
    enabled = _truthy(db.get_setting("collect_enabled", "1"))
    try:
        interval = max(1, int(float(db.get_setting("sample_interval", "5") or 5)))
    except (TypeError, ValueError):
        interval = 5
    online_window = max(30, interval * 2 + 10)
    alive = _pid_alive(pid)
    state = db.get_meta("state", "unknown")
    if not enabled:
        # Stopping monitoring unloads the tracker; derive the effective state
        # from the setting so callers agree immediately, even before/without
        # the process writing its last heartbeat.
        state = "stopped"
    elif not alive:
        state = "offline"
    elif state in ("stopped", "paused", "offline", "unknown"):
        # A fresh process has been spawned but has not written its first tick.
        state = "starting"
    online = bool(enabled and alive and last and now - last <= online_window)
    return {
        "pid": pid,
        "lastSample": last,
        "ageSeconds": now - last if last else None,
        "state": state,
        "currentApp": db.get_meta("current_app", ""),
        "lastError": db.get_meta("last_error", ""),
        "online": online,
        "alive": alive,
        "enabled": enabled,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TimeArc tracker")
    parser.add_argument("--once", action="store_true", help="print one foreground sample and exit")
    parser.add_argument("--status", action="store_true", help="print tracker heartbeat and exit")
    args = parser.parse_args()
    if args.once:
        db.init_db()
        print(json.dumps(probe(), indent=2, ensure_ascii=False))
    elif args.status:
        print(json.dumps(status(), indent=2))
    else:
        run()
