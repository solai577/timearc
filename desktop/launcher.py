"""TimeArc packaged desktop entry point.

Modes:
  TimeArc.exe                 start the background supervisor and open the dashboard
  TimeArc.exe --background    start only the lightweight supervisor (login shortcut)
  TimeArc.exe --window        dashboard window child process (WebView2 lives here)
  TimeArc.exe --tracker       background sampler child process
  TimeArc.exe --focus         open or focus the dashboard of a running instance
  TimeArc.exe --quit          quit a running instance and wait for it to exit
  TimeArc.exe --version       print the version

The supervisor owns the local HTTP server, the tray icon and the tracker
child, and never imports WebView2.  The dashboard is a separate ``--window``
process that exits when its window is closed, so closing the dashboard frees
all WebView2 memory while tracking continues; quitting frees everything.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from logging.handlers import RotatingFileHandler

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from desktop import migrate, paths
from desktop.tray import TrayController

APP_NAME = "TimeArc"
ERROR_ALREADY_EXISTS = 183
CREATE_NO_WINDOW = 0x08000000
SW_SHOW = 5
SW_RESTORE = 9
WM_CLOSE = 0x0010
log = logging.getLogger("timearc")

# Keeps the local dashboard inside WebView2 cheap without disabling the GPU
# (which Microsoft explicitly recommends against).  Applied only by the
# separate window process, never by the background supervisor.
DASHBOARD_BROWSER_ARGS = " ".join([
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--disable-extensions",
    "--disable-default-apps",
    "--no-first-run",
    "--disable-domain-reliability",
    "--disable-client-side-phishing-detection",
    "--disable-features=msWebOOUI,msPdfOOUI",
])

if os.name == "nt":
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool,
                                       ctypes.c_wchar_p]
    _kernel32.CreateMutexW.restype = ctypes.c_void_p
    _kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    _kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_bool, ctypes.c_ulong]
    _kernel32.OpenProcess.restype = ctypes.c_void_p
    _kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p,
                                             ctypes.POINTER(ctypes.c_ulong)]
    _kernel32.GetExitCodeProcess.restype = ctypes.c_bool
else:
    _kernel32 = None

_mutex_handle = None


# ---------------------------------------------------------------------------
# Logging / utility
# ---------------------------------------------------------------------------

def setup_logging(data_dir: str, filename: str = "app.log") -> None:
    if log.handlers:
        return
    log.setLevel(logging.INFO)
    log.propagate = False
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    try:
        os.makedirs(os.path.join(data_dir, "logs"), exist_ok=True)
        handler = RotatingFileHandler(
            os.path.join(data_dir, "logs", filename),
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        handler.setFormatter(formatter)
        log.addHandler(handler)
    except OSError:
        pass
    if sys.stderr is not None:
        stream = logging.StreamHandler()
        stream.setFormatter(formatter)
        log.addHandler(stream)


def show_error(message: str) -> None:
    log.error("%s", message)
    if os.name == "nt":
        try:
            ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)
            return
        except Exception:
            pass
    if sys.stderr is not None:
        print(f"{APP_NAME}: {message}", file=sys.stderr)


def format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours, remainder = divmod(minutes, 60)
    return f"{hours}h {remainder:02d}m" if remainder else f"{hours}h"


def _post_json(port: int, route: str, payload: dict | None = None,
               timeout: float = 2.5) -> dict:
    body = json.dumps(payload or {}).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{int(port)}{route}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _get_json(port: int, route: str, timeout: float = 2.5) -> dict:
    request = urllib.request.Request(
        f"http://127.0.0.1:{int(port)}{route}", method="GET"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def read_runtime() -> dict:
    try:
        with open(paths.runtime_file(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def write_runtime(port: int) -> None:
    path = paths.runtime_file()
    temp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "port": int(port),
                       "version": paths.VERSION}, handle)
        os.replace(temp, path)
    except OSError:
        log.exception("could not write runtime file")


def _pid_running(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if _kernel32 is None:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    handle = _kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        if not _kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        _kernel32.CloseHandle(handle)


def request_existing(action: str, wait_seconds: float = 8.0) -> bool:
    """Send focus/quit to a running instance, waiting for startup."""
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        info = read_runtime()
        port = info.get("port")
        if port:
            try:
                result = _post_json(port, f"/api/{action}")
                if result.get("ok"):
                    return True
            except (OSError, ValueError):
                pass
        time.sleep(0.25)

    # A just-started instance may not have written runtime.json yet.  Probe
    # the standard loopback range as a fallback.
    for port in range(8787, 8812):
        try:
            health = _get_json(port, "/api/health", timeout=0.5)
            if health.get("ok"):
                result = _post_json(port, f"/api/{action}", timeout=1.0)
                return bool(result.get("ok"))
        except (OSError, ValueError):
            continue
    return False


def quit_existing(wait_seconds: float = 10.0) -> bool:
    """Ask the running instance to quit and wait until it has fully exited."""
    info = read_runtime()
    pid = info.get("pid")
    if not request_existing("quit", 3.0):
        return False
    if not pid:
        return True
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if not _pid_running(pid):
            remaining = read_runtime()
            if not remaining or remaining.get("pid") != pid:
                return True
        time.sleep(0.1)
    return False


# ---------------------------------------------------------------------------
# Window helpers (focus / close another TimeArc process' window)
# ---------------------------------------------------------------------------

def _user32():
    return ctypes.WinDLL("user32", use_last_error=True)


def _enum_pid_windows(pid: int, visible_only: bool = True) -> list[int]:
    if os.name != "nt":
        return []
    user32 = _user32()
    from ctypes import wintypes

    wndenumproc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.EnumWindows.argtypes = [wndenumproc, wintypes.LPARAM]
    found: list[int] = []

    def callback(hwnd, _lparam):
        wpid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if int(wpid.value) == int(pid):
            if not visible_only or user32.IsWindowVisible(hwnd):
                found.append(int(hwnd))
        return True

    user32.EnumWindows(wndenumproc(callback), 0)
    return found


def _focus_pid_window(pid: int) -> bool:
    """Bring the dashboard window owned by ``pid`` to the foreground."""
    if os.name != "nt":
        return False
    windows = _enum_pid_windows(pid, visible_only=True)
    if not windows:
        return False
    user32 = _user32()
    from ctypes import wintypes

    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    hwnd = windows[0]
    user32.ShowWindow(hwnd, SW_RESTORE if user32.IsIconic(hwnd) else SW_SHOW)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    return True


def _close_pid_windows(pid: int) -> None:
    """Politely close a window process' windows so WebView2 shuts down."""
    if os.name != "nt":
        return
    user32 = _user32()
    from ctypes import wintypes

    user32.PostMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    for hwnd in _enum_pid_windows(pid, visible_only=True):
        try:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        except Exception:
            pass


def _process_image_path(pid: int) -> str:
    if os.name != "nt":
        return ""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_wchar_p,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if not kernel32.QueryFullProcessImageNameW(
                handle, 0, buf, ctypes.byref(size)):
            return ""
        return buf.value
    finally:
        kernel32.CloseHandle(handle)


def _is_timearc_dashboard_process(pid: int) -> bool:
    path = _process_image_path(pid)
    if not path:
        return False
    if getattr(sys, "frozen", False):
        return (os.path.normcase(os.path.abspath(path))
                == os.path.normcase(os.path.abspath(sys.executable)))
    return os.path.basename(path).lower().startswith("python")


def _find_existing_dashboard_pid() -> int | None:
    """PID of a visible TimeArc dashboard window left by an earlier supervisor."""
    if os.name != "nt":
        return None
    user32 = _user32()
    from ctypes import wintypes

    wndenumproc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [wndenumproc, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    found: list[int] = []

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        title = ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(hwnd, title, 64)
        if title.value != APP_NAME:
            return True
        cls = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls, 128)
        if not cls.value.startswith("WindowsForms10."):
            return True
        wpid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        pid = int(wpid.value)
        if pid != os.getpid() and _is_timearc_dashboard_process(pid):
            found.append(pid)
        return True

    user32.EnumWindows(wndenumproc(callback), 0)
    return found[0] if found else None


class _AdoptedWindow:
    """A dashboard window process that outlived its original supervisor."""

    def __init__(self, pid: int):
        self.pid = int(pid)

    def poll(self):
        return None if _pid_running(self.pid) else 0

    def wait(self, timeout=None):
        deadline = None if timeout is None else time.time() + float(timeout)
        while _pid_running(self.pid):
            if deadline is not None and time.time() >= deadline:
                raise subprocess.TimeoutExpired("TimeArc window", timeout)
            time.sleep(0.05)
        return 0

    def terminate(self) -> None:
        if _pid_running(self.pid):
            try:
                subprocess.run(["taskkill", "/PID", str(self.pid), "/F"],
                               capture_output=True, text=True)
            except OSError:
                pass

    kill = terminate


def _window_command(port: int) -> tuple[list[str], str]:
    if getattr(sys, "frozen", False):
        return ([sys.executable, "--window", "--port", str(int(port))],
                os.path.dirname(sys.executable))
    return ([sys.executable, os.path.abspath(__file__), "--window",
             "--port", str(int(port))], paths.app_dir())


def _server_port(explicit=None) -> int:
    if explicit:
        return int(explicit)
    deadline = time.time() + 4.0
    while time.time() < deadline:
        info = read_runtime()
        if info.get("port"):
            return int(info["port"])
        time.sleep(0.1)
    return 0


# ---------------------------------------------------------------------------
# Single instance
# ---------------------------------------------------------------------------

def acquire_mutex() -> bool:
    global _mutex_handle
    if _kernel32 is None:
        return True
    # TIMearc_MUTEX lets tests/sandboxes run their own supervisor without
    # colliding with an installed copy; normal launches use the fixed app id.
    name = os.environ.get("TIMearc_MUTEX") or paths.APP_ID
    handle = _kernel32.CreateMutexW(None, False, name)
    if not handle:
        log.error("CreateMutexW failed: %s", ctypes.get_last_error())
        return True
    last_error = ctypes.get_last_error()
    if last_error == ERROR_ALREADY_EXISTS:
        _kernel32.CloseHandle(handle)
        return False
    _mutex_handle = handle
    return True


def release_mutex() -> None:
    global _mutex_handle
    if _mutex_handle and _kernel32 is not None:
        try:
            _kernel32.CloseHandle(_mutex_handle)
        except Exception:
            pass
        _mutex_handle = None


# ---------------------------------------------------------------------------
# Tracker child
# ---------------------------------------------------------------------------

def run_tracker(once: bool = False) -> int:
    os.environ["TIMearc_DATA_DIR"] = paths.data_dir()
    import db
    import tracker

    db.init_db()
    tracker.run(once=once)
    return 0


# ---------------------------------------------------------------------------
# Dashboard window child process (the only process that loads WebView2)
# ---------------------------------------------------------------------------

def run_window(args) -> int:
    data_dir = paths.data_dir()
    os.environ["TIMearc_DATA_DIR"] = data_dir
    # Use a separate log so the supervisor and the window child never rotate
    # the same file at the same time.
    setup_logging(data_dir, "window.log")
    port = _server_port(args.port)
    if not port:
        show_error("TimeArc is not running.\n\nOpen TimeArc first, then try again.")
        return 1
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                          DASHBOARD_BROWSER_ARGS)
    try:
        import webview
    except Exception:
        log.exception("pywebview import failed")
        show_error("TimeArc's desktop window could not load.\n\n"
                   "Make sure Microsoft Edge WebView2 is installed.")
        return 1
    webview.create_window(
        APP_NAME,
        f"http://127.0.0.1:{port}/",
        width=1280,
        height=860,
        min_size=(900, 600),
        background_color="#f7f7f8",
    )
    try:
        webview.start(
            debug=False,
            private_mode=False,
            storage_path=os.path.join(data_dir, "WebView2"),
        )
    except Exception:
        log.exception("desktop window failed")
        show_error("TimeArc's desktop window could not start.\n\n"
                   "Make sure Microsoft Edge WebView2 is installed.")
        return 1
    finally:
        try:
            _post_json(port, "/api/window-closed", {"pid": os.getpid()},
                       timeout=1.0)
        except Exception:
            pass
    return 0


# ---------------------------------------------------------------------------
# Background supervisor (HTTP server + tray + session-end window)
# ---------------------------------------------------------------------------

def _backup_once() -> dict | None:
    """Run one due automatic backup.  Never raises into the job thread."""
    try:
        import db
        return db.auto_backup_if_due()
    except Exception as exc:
        # db.auto_backup_if_due logs its own failures; this covers import or
        # unexpected errors outside it.
        log.warning("automatic backup failed: %s", exc)
        return {"error": str(exc)}


def _update_once() -> dict | None:
    """Check GitHub Releases for a newer version.  Never raises."""
    if os.environ.get("TIMearc_DISABLE_UPDATE_CHECK") == "1":
        return None
    try:
        import updater
        state = updater.check_for_update()
    except Exception as exc:
        log.warning("update check failed: %s", exc)
        return None
    if isinstance(state, dict):
        log.info("update check: latest=%s available=%s error=%s",
                 state.get("latest", ""), state.get("available", False),
                 state.get("error", ""))
    return state


def run_app(args) -> int:
    data_dir = paths.data_dir()
    os.environ["TIMearc_DATA_DIR"] = data_dir
    os.environ["TIMearc_HOST_PID"] = str(os.getpid())
    setup_logging(data_dir)
    log.info("starting TimeArc %s; data=%s frozen=%s", paths.VERSION,
             data_dir, bool(getattr(sys, "frozen", False)))

    migration = migrate.migrate_legacy_database(data_dir)
    if migration.get("migrated"):
        log.info("migrated history from %s", migration.get("source"))
    elif migration.get("reason") == "failed":
        log.warning("history migration failed: %s", migration.get("errors"))
    else:
        log.info("no history migration: %s", migration.get("reason"))

    try:
        import db
        import server
    except Exception:
        log.exception("backend import failed")
        show_error("TimeArc could not load its local service.\n\n"
                   "See the log in the TimeArc data folder for details.")
        return 1

    if migration.get("migrated"):
        # The copied DB may predate the current schema, so create/upgrade the
        # tables before writing runtime metadata.  It also carries the source
        # installation's tracker PID, which may be alive; clear it so this
        # installation can spawn its own tracker.
        db.init_db()
        db.reset_tracker_runtime()

    port_arg = args.port if args.port else 8787
    try:
        httpd, port = server.create_server(
            port_arg, start_tracker_process=not args.no_tracker
        )
    except Exception:
        log.exception("server startup failed")
        show_error("TimeArc could not start its local service.\n\n"
                   "The port may be in use. See logs/app.log for details.")
        return 1
    threading.Thread(
        target=httpd.serve_forever,
        name="timearc-http",
        daemon=True,
    ).start()
    write_runtime(port)
    log.info("local service listening on 127.0.0.1:%s (pid %s)",
             port, os.getpid())

    state: dict = {
        "quitting": False, "cleaned": False, "reason": "",
        "tray": None, "window": None, "window_pid": None,
        "watchdog_stop": threading.Event(), "watchdog_thread": None,
        "background_threads": [],
    }
    cleanup_lock = threading.Lock()
    cleanup_done = threading.Event()
    quit_event = threading.Event()
    window_lock = threading.Lock()

    def _window_alive(proc) -> bool:
        return proc is not None and proc.poll() is None

    def _focus_when_ready(pid: int, timeout: float = 12.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            with window_lock:
                proc = state.get("window")
            if proc is None or proc.pid != pid or not _window_alive(proc):
                return
            if _focus_pid_window(pid):
                return
            time.sleep(0.2)

    def ensure_window() -> bool:
        with window_lock:
            proc = state.get("window")
            if _window_alive(proc):
                pid = proc.pid
                if not _focus_pid_window(pid):
                    threading.Thread(target=_focus_when_ready, args=(pid,),
                                     name="timearc-focus", daemon=True).start()
                return True
            existing_pid = _find_existing_dashboard_pid()
            if existing_pid is not None:
                # A window can outlive a crashed/killed supervisor.  Adopt it
                # instead of opening a second window on the same WebView2
                # profile, and close it again on Quit/session end.
                state["window"] = _AdoptedWindow(existing_pid)
                state["window_pid"] = existing_pid
                log.info("adopted existing dashboard window (pid %s)",
                         existing_pid)
                threading.Thread(target=_focus_when_ready,
                                 args=(existing_pid,),
                                 name="timearc-focus", daemon=True).start()
                return True
            command, cwd = _window_command(port)
            creation = CREATE_NO_WINDOW if os.name == "nt" else 0
            try:
                proc = subprocess.Popen(
                    command,
                    cwd=cwd,
                    creationflags=creation,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                )
            except Exception:
                log.exception("could not start the dashboard window")
                return False
            state["window"] = proc
            state["window_pid"] = proc.pid
            log.info("dashboard window started (pid %s)", proc.pid)
            threading.Thread(target=_focus_when_ready, args=(proc.pid,),
                             name="timearc-focus", daemon=True).start()
            return True

    def cleanup() -> None:
        with cleanup_lock:
            if state["cleaned"]:
                return
            state["cleaned"] = True
        try:
            quit_event.set()
            state["watchdog_stop"].set()
            log.info("stopping TimeArc (%s)", state.get("reason") or "quit")
            watchdog_thread = state.get("watchdog_thread")
            if watchdog_thread is not None and watchdog_thread.is_alive():
                watchdog_thread.join(timeout=3.0)
            for job in list(state.get("background_threads") or []):
                if job is not None and job.is_alive():
                    job.join(timeout=0.5)
            tray = state.get("tray")
            if tray is not None:
                try:
                    tray.stop()
                except Exception:
                    log.exception("tray cleanup failed")
            try:
                server.stop_tracker()
            except Exception:
                log.exception("tracker cleanup failed")
            with window_lock:
                proc = state.get("window")
                state["window"] = None
                state["window_pid"] = None
            if proc is not None and _window_alive(proc):
                pid = proc.pid
                try:
                    _close_pid_windows(pid)
                except Exception:
                    log.exception("could not close dashboard window politely")
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    try:
                        proc.terminate()
                        proc.wait(timeout=2.0)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                except Exception:
                    log.exception("window cleanup failed")
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:
                log.exception("server cleanup failed")
            try:
                info = read_runtime()
                if not info or int(info.get("pid") or 0) == os.getpid():
                    os.remove(paths.runtime_file())
            except (OSError, ValueError, TypeError):
                pass
            log.info("TimeArc stopped")
        finally:
            cleanup_done.set()

    def request_quit(reason: str = "quit", inline: bool = False) -> None:
        if state["quitting"]:
            return
        state["quitting"] = True
        state["reason"] = reason
        log.info("quit requested (%s)", reason)
        if inline:
            cleanup()
        else:
            threading.Thread(target=cleanup, name="timearc-quit", daemon=True).start()

    def window_closed(payload: dict | None = None) -> None:
        tray = state.get("tray")
        has_tray = bool(tray is not None and tray.icon_ok)
        pid = (payload or {}).get("pid")
        log.info("dashboard window closed (pid %s, tray=%s)", pid, has_tray)
        if not has_tray:
            request_quit("window closed")

    def session_end() -> None:
        log.info("Windows session is ending; closing TimeArc cleanly")
        # Run inline on the tray window thread: Windows can end the session
        # right after WM_ENDSESSION returns, so cleanup must already be done.
        request_quit("session-end", inline=True)

    server.set_window_handlers(
        focus=ensure_window, quit=request_quit, window_closed=window_closed
    )

    tray = None
    if os.name == "nt":
        tray = TrayController(
            port,
            data_dir,
            icon_path=paths.icon_path(),
            on_open=ensure_window,
            on_quit=request_quit,
            on_session_end=session_end,
            use_icon=not args.no_tray,
        )
        state["tray"] = tray
        if not tray.start():
            log.error("tray/session window could not start")
        elif tray.use_icon and not tray.icon_ok:
            log.warning("tray icon unavailable; closing the dashboard will quit TimeArc")
    tray_ok = bool(tray is not None and tray.icon_ok)
    server.set_notifier(tray.notify if tray_ok else None)

    stop_jobs = state["watchdog_stop"]

    def backup_job() -> None:
        while not state["quitting"] and not stop_jobs.is_set():
            try:
                _backup_once()
            except Exception:
                log.exception("backup job failed")
            if stop_jobs.wait(1800):
                return

    def update_job() -> None:
        while not state["quitting"] and not stop_jobs.is_set():
            try:
                _update_once()
            except Exception:
                log.exception("update job failed")
            if stop_jobs.wait(6 * 3600):
                return

    for job_name, job_target in (("timearc-backup", backup_job),
                                 ("timearc-update", update_job)):
        job_thread = threading.Thread(target=job_target, name=job_name, daemon=True)
        state["background_threads"].append(job_thread)
        job_thread.start()

    if not args.no_window:
        if not args.background:
            ensure_window()
        elif not args.no_tray and not tray_ok:
            # A startup launch must not become invisible if the tray failed.
            log.warning("tray unavailable on startup launch; opening the dashboard")
            ensure_window()

    if not args.no_tracker:
        def tracker_watchdog() -> None:
            """Respawn a tracker that died or hung while monitoring is on."""
            delay = 2.0
            stop = state["watchdog_stop"]
            while not stop.wait(delay):
                if state["quitting"]:
                    return
                restarted = False
                try:
                    result = server.supervise_tracker()
                    if result.get("action") == "restarted":
                        restarted = True
                        log.info("tracker watchdog restarted tracker (pid %s)",
                                 result.get("pid"))
                    elif result.get("reason") not in (
                            "running", "starting", "monitoring stopped"):
                        log.warning("tracker watchdog could not start tracker: %s",
                                    result)
                except Exception:
                    log.exception("tracker watchdog check failed")
                delay = 8.0 if restarted else 2.0

        watchdog = threading.Thread(
            target=tracker_watchdog, name="timearc-tracker-watchdog", daemon=True
        )
        state["watchdog_thread"] = watchdog
        watchdog.start()

    try:
        while not quit_event.wait(0.5):
            pass
    except KeyboardInterrupt:
        request_quit("keyboard")
    cleanup()
    cleanup_done.wait(10.0)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=APP_NAME)
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--window", action="store_true")
    parser.add_argument("--tracker", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--focus", action="store_true")
    parser.add_argument("--quit", action="store_true")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--data-dir", default="")
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--no-window", action="store_true")
    parser.add_argument("--no-tracker", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.version:
        print(f"{APP_NAME} {paths.VERSION}")
        return 0
    if args.data_dir:
        os.environ["TIMearc_DATA_DIR"] = os.path.abspath(
            os.path.expanduser(args.data_dir)
        )
    if args.window:
        return run_window(args)
    if args.tracker:
        return run_tracker(once=args.once)
    if args.quit:
        return 0 if quit_existing() else 1
    if args.focus:
        return 0 if request_existing("focus", 8.0) else 1

    setup_logging(paths.data_dir())
    if not acquire_mutex():
        if args.background:
            return 0
        if request_existing("focus", 8.0):
            return 0
        show_error("TimeArc is already running, but its local service is not "
                   "responding.\n\nUse Task Manager to close TimeArc.exe and "
                   "try again.")
        return 1

    try:
        return run_app(args)
    except Exception:
        log.exception("unhandled startup error")
        show_error("TimeArc could not start.\n\n"
                   "See logs/app.log in the TimeArc data folder for details.")
        return 1
    finally:
        release_mutex()


if __name__ == "__main__":
    sys.exit(main())
