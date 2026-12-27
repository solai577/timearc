"""Lightweight native Windows tray icon and session-end window.

The background supervisor must stay small and must not load WebView2.  This
module talks to ``user32``/``shell32`` directly through ctypes instead of
pulling in a GUI toolkit (or Pillow), and it owns the hidden window that
receives Windows' ``WM_QUERYENDSESSION`` / ``WM_ENDSESSION`` messages during
logoff, shutdown or restart.  That is what lets TimeArc close the tracker's
session and remove its runtime file before the PC turns off.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import logging
import os
import threading
import urllib.request

log = logging.getLogger("timearc")

WM_NULL = 0x0000
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_QUERYENDSESSION = 0x0011
WM_ENDSESSION = 0x0016
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_APP = 0x8000

NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010
NIIF_INFO = 0x00000001

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
SM_CXSMICON = 49
SM_CYSMICON = 50
IDI_APPLICATION = 32512

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_RIGHTBUTTON = 0x0002
TPM_BOTTOMALIGN = 0x0020
TPM_RIGHTALIGN = 0x0008
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

ID_OPEN = 1
ID_TOGGLE = 2
ID_BACKUP = 3
ID_FOLDER = 4
ID_QUIT = 5

_WINDOWS: dict[int, "TrayController"] = {}


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.ULONG),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", wt.BYTE * 8),
    ]


class _NOTIFYICONDATAW(ctypes.Structure):
    class _VERSION_OR_TIMEOUT(ctypes.Union):
        _fields_ = [("uTimeout", wt.UINT), ("uVersion", wt.UINT)]

    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("version_or_timeout", _VERSION_OR_TIMEOUT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", _GUID),
        ("hBalloonIcon", wt.HICON),
    ]

    _anonymous_ = ["version_or_timeout"]


_WNDPROC = ctypes.WINFUNCTYPE(wt.LPARAM, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


def _load_api():
    if os.name != "nt":
        return None
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE

    user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    user32.DefWindowProcW.restype = wintypes.LPARAM
    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
    ]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = wintypes.LPARAM
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    user32.LoadIconW.restype = wintypes.HICON
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR,
    ]
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.TrackPopupMenuEx.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, ctypes.c_void_p,
    ]
    user32.TrackPopupMenuEx.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wintypes.UINT

    shell32.Shell_NotifyIconW.argtypes = [
        wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW),
    ]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL

    return user32, shell32, kernel32


_API = _load_api()


def format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours, remainder = divmod(minutes, 60)
    return f"{hours}h {remainder:02d}m" if remainder else f"{hours}h"


class TrayController:
    """Hidden message window with an optional notification-area icon."""

    CLASS_NAME = "TimeArcTrayWindow"
    _CALLBACK_MSG = WM_APP + 1
    _STOP_MSG = WM_APP + 2

    def __init__(self, port: int, data_dir: str, icon_path: str = "",
                 on_open=None, on_quit=None, on_session_end=None,
                 use_icon: bool = True) -> None:
        self.port = int(port)
        self.data_dir = data_dir
        self.icon_path = icon_path
        self.on_open = on_open
        self.on_quit = on_quit
        self.on_session_end = on_session_end
        self.use_icon = bool(use_icon)
        self.icon_ok = False
        self.loop_ok = False
        self._thread: threading.Thread | None = None
        self._poll_thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._hwnd = None
        self._hicon = None
        self._owns_icon = False
        self._hinst = None
        self._monitoring = True
        self._total = 0
        self._seen: set[str] = set()
        self._title = "TimeArc"
        self._lock = threading.Lock()

    # -- lifecycle ----------------------------------------------------------
    def start(self) -> bool:
        if _API is None:
            return False
        self._thread = threading.Thread(
            target=self._run, name="timearc-tray", daemon=True
        )
        self._thread.start()
        self._ready.wait(4.0)
        if self.loop_ok and self.use_icon:
            self._poll_thread = threading.Thread(
                target=self._poll_loop, name="timearc-tray-poll", daemon=True
            )
            self._poll_thread.start()
        return bool(self.loop_ok)

    def stop(self) -> None:
        self._stop.set()
        hwnd = self._hwnd
        if hwnd and _API is not None:
            if threading.current_thread() is self._thread:
                # Called synchronously from the session-end handler on the
                # tray thread; remove the icon now instead of waiting for the
                # posted stop message (the process may exit first).
                self._remove_icon()
            try:
                _API[0].PostMessageW(hwnd, self._STOP_MSG, 0, 0)
            except Exception:
                log.exception("could not post stop to tray window")
        thread = self._thread
        if (thread is not None and thread.is_alive()
                and thread is not threading.current_thread()):
            thread.join(timeout=2.0)
        self.icon_ok = False

    # -- message loop -------------------------------------------------------
    def _run(self) -> None:
        user32, shell32, kernel32 = _API
        self._hinst = kernel32.GetModuleHandleW(None)
        class_name = self.CLASS_NAME
        wndproc = _WNDPROC(self._wndproc)
        self._wndproc_ref = wndproc  # keep the callback alive for the window
        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = ctypes.cast(wndproc, ctypes.c_void_p)
        wc.hInstance = self._hinst
        wc.lpszClassName = class_name
        registered = bool(user32.RegisterClassExW(ctypes.byref(wc)))
        if not registered:
            log.warning("tray window class registration failed: %s",
                        ctypes.get_last_error())
        try:
            hwnd = user32.CreateWindowExW(
                0, class_name, "TimeArc", 0, 0, 0, 0, 0,
                None, None, self._hinst, None,
            )
            if not hwnd:
                log.error("could not create tray window: %s", ctypes.get_last_error())
                return
            self._hwnd = int(hwnd)
            _WINDOWS[self._hwnd] = self
            self._load_icon()
            if self.use_icon:
                self.icon_ok = self._add_icon()
                if self.icon_ok:
                    log.info("tray icon registered")
                else:
                    log.warning("Shell_NotifyIcon(NIM_ADD) failed: %s",
                                ctypes.get_last_error())
            self.loop_ok = True
            self._ready.set()
            msg = wt.MSG()
            while True:
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            log.exception("tray message loop failed")
        finally:
            self.loop_ok = False
            self._ready.set()
            if self._hwnd is not None:
                if self.icon_ok:
                    self._remove_icon()
                _WINDOWS.pop(self._hwnd, None)
                try:
                    user32.DestroyWindow(self._hwnd)
                except Exception:
                    pass
                self._hwnd = None
            if self._owns_icon and self._hicon:
                try:
                    user32.DestroyIcon(self._hicon)
                except Exception:
                    pass
                self._owns_icon = False
                self._hicon = None
            if registered:
                try:
                    user32.UnregisterClassW(class_name, self._hinst)
                except Exception:
                    pass

    def _wndproc(self, hwnd, msg, wparam, lparam):
        user32 = _API[0]
        try:
            ctrl = _WINDOWS.get(int(hwnd)) if hwnd else None
            if ctrl is not None:
                if msg == ctrl._CALLBACK_MSG:
                    if lparam == WM_LBUTTONUP:
                        ctrl._spawn(ctrl.open)
                    elif lparam == WM_RBUTTONUP:
                        ctrl._show_menu()
                    return 0
                if msg == WM_QUERYENDSESSION:
                    log.info("Windows session ending (query); allowing shutdown")
                    return 1
                if msg == WM_ENDSESSION:
                    if wparam:
                        log.info("Windows session ended; stopping TimeArc")
                        # Clean up synchronously: on Modern Standby sleep /
                        # fast logoff Windows may tear the process down right
                        # after this message returns, so a background thread
                        # would be cut off mid-cleanup.
                        ctrl._session_end()
                    return 0
                if msg == ctrl._STOP_MSG or msg == WM_CLOSE:
                    # Remove the notification-area icon before the window is
                    # destroyed; otherwise the shell can leave a ghost icon
                    # behind until the user hovers over it.
                    ctrl._remove_icon()
                    user32.DestroyWindow(hwnd)
                    return 0
                if msg == WM_DESTROY:
                    user32.PostQuitMessage(0)
                    return 0
                if _TASKBAR_CREATED and msg == _TASKBAR_CREATED:
                    if ctrl.use_icon:
                        ctrl.icon_ok = ctrl._add_icon()
                    return 0
        except Exception:
            log.exception("tray window message 0x%X failed", msg)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # -- icon ---------------------------------------------------------------
    def _load_icon(self) -> None:
        user32, _shell32, _kernel32 = _API
        handle = None
        if self.icon_path and os.path.exists(self.icon_path):
            cx = max(16, user32.GetSystemMetrics(SM_CXSMICON))
            cy = max(16, user32.GetSystemMetrics(SM_CYSMICON))
            handle = user32.LoadImageW(
                None, self.icon_path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE
            )
            if handle:
                self._owns_icon = True
        if not handle:
            handle = user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))
            self._owns_icon = False
        self._hicon = handle

    def _nid(self, flags: int) -> _NOTIFYICONDATAW:
        data = _NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        data.hWnd = self._hwnd
        data.uID = 1
        data.uFlags = flags
        return data

    def _add_icon(self) -> bool:
        if not self._hwnd or _API is None:
            return False
        _user32, shell32, _kernel32 = _API
        data = self._nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        data.uCallbackMessage = self._CALLBACK_MSG
        data.hIcon = self._hicon
        data.szTip = self._title[:127]
        return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data)))

    def _remove_icon(self) -> None:
        if not self.icon_ok:
            return
        self.icon_ok = False
        _user32, shell32, _kernel32 = _API
        data = self._nid(0)
        try:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(data))
        except Exception:
            pass

    def _update_title(self, title: str) -> None:
        self._title = title[:127]
        with self._lock:
            if not (self.icon_ok and self._hwnd) or _API is None:
                return
            _user32, shell32, _kernel32 = _API
            data = self._nid(NIF_TIP)
            data.szTip = self._title
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(data))

    def notify(self, message: str, title: str = "TimeArc") -> bool:
        if not message or _API is None:
            return False
        with self._lock:
            if not (self.icon_ok and self._hwnd):
                return False
            _user32, shell32, _kernel32 = _API
            data = self._nid(NIF_INFO)
            data.szInfo = str(message)[:255]
            data.szInfoTitle = str(title)[:63]
            data.dwInfoFlags = NIIF_INFO
            data.uTimeout = 10000
            try:
                ok = bool(shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(data)))
            except Exception:
                log.exception("tray notification failed")
                return False
            if ok:
                log.info("notification shown: %s ok=True", title)
            else:
                err = ctypes.get_last_error() if hasattr(ctypes, "get_last_error") else 0
                log.warning("notification failed: %s ok=False error=%s", title, err)
            return ok

    # -- menu ---------------------------------------------------------------
    def _show_menu(self) -> None:
        user32 = _API[0]
        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return
        try:
            user32.AppendMenuW(hmenu, MF_STRING, ID_OPEN, "Open TimeArc")
            toggle_label = "Stop monitoring" if self._monitoring else "Start monitoring"
            user32.AppendMenuW(hmenu, MF_STRING, ID_TOGGLE, toggle_label)
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, MF_STRING, ID_BACKUP, "Backup data now")
            user32.AppendMenuW(hmenu, MF_STRING, ID_FOLDER, "Open data folder")
            user32.AppendMenuW(hmenu, MF_STRING, ID_QUIT, "Quit TimeArc")
            user32.SetMenuDefaultItem(hmenu, ID_OPEN, 0)
            point = wt.POINT()
            user32.GetCursorPos(ctypes.byref(point))
            user32.SetForegroundWindow(self._hwnd)
            command = user32.TrackPopupMenuEx(
                hmenu,
                TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY
                | TPM_BOTTOMALIGN | TPM_RIGHTALIGN,
                point.x, point.y, self._hwnd, None,
            )
            user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)
        finally:
            user32.DestroyMenu(hmenu)
        if command:
            self._dispatch(command)

    def _dispatch(self, command: int) -> None:
        actions = {
            ID_OPEN: self.open,
            ID_TOGGLE: self.toggle_monitoring,
            ID_BACKUP: self.backup,
            ID_FOLDER: self.open_data_folder,
            ID_QUIT: self.quit,
        }
        action = actions.get(command)
        if action is not None:
            self._spawn(action)

    def _spawn(self, func) -> None:
        threading.Thread(target=func, name="timearc-tray-action", daemon=True).start()

    # -- actions ------------------------------------------------------------
    def open(self, icon=None, item=None) -> None:
        if self.on_open is not None:
            try:
                self.on_open()
                return
            except Exception:
                log.exception("tray open failed")
        try:
            self._post_json("/api/focus", {})
        except (OSError, ValueError):
            log.exception("tray open request failed")

    def _session_end(self) -> None:
        callback = self.on_session_end or self.on_quit
        if callback is not None:
            try:
                callback()
            except Exception:
                log.exception("session-end cleanup failed")

    def quit(self, icon=None, item=None) -> None:
        if self.on_quit is not None:
            try:
                self.on_quit()
                return
            except Exception:
                log.exception("tray quit failed")
        try:
            self._post_json("/api/quit", {})
        except (OSError, ValueError):
            log.exception("tray quit request failed")

    def toggle_monitoring(self, icon=None, item=None) -> None:
        target = not self._monitoring
        try:
            result = self._post_json(
                "/api/settings", {"collect_enabled": bool(target)}
            )
            data = result.get("data") or {}
            self._monitoring = str(data.get("collect_enabled", "1" if target else "0")) == "1"
            try:
                tray = self._get_json("/api/tray").get("data") or {}
                self._apply_state(tray)
            except (OSError, ValueError):
                self._update_title(
                    "TimeArc - monitoring stopped" if not self._monitoring
                    else "TimeArc - monitoring on"
                )
        except (OSError, ValueError):
            log.exception("monitoring toggle failed")

    def backup(self, icon=None, item=None) -> None:
        try:
            result = self._post_json("/api/backup", {})
            data = result.get("data") or {}
            name = data.get("name") or "backup"
            self.notify(f"Backup created: {name}", "TimeArc backup")
        except (OSError, ValueError):
            log.exception("backup failed")
            self.notify("Could not create a backup. Open Settings to try again.",
                        "TimeArc backup")

    def open_data_folder(self, icon=None, item=None) -> None:
        try:
            os.startfile(self.data_dir)
        except OSError:
            log.exception("could not open data folder")

    # -- polling ------------------------------------------------------------
    def _poll_loop(self) -> None:
        self._stop.wait(0.8)
        while not self._stop.is_set():
            try:
                data = self._get_json("/api/tray").get("data") or {}
                self._apply_state(data)
            except (OSError, ValueError):
                pass
            except Exception:
                log.exception("tray poll failed")
            self._stop.wait(15)

    def _apply_state(self, data: dict) -> None:
        monitoring = data.get("monitoring")
        if monitoring is None:
            monitoring = not bool(data.get("paused"))
        monitoring = bool(monitoring)
        total = int(data.get("total") or 0)
        self._monitoring = monitoring
        self._total = total
        if monitoring:
            title = f"TimeArc - {format_duration(total)} today"
        else:
            title = "TimeArc - monitoring stopped"
        self._update_title(title)
        for alert in data.get("alerts") or []:
            if not isinstance(alert, dict):
                continue
            key = str(alert.get("id") or f"{alert.get('title')}|{alert.get('body')}")
            if key in self._seen:
                continue
            self._seen.add(key)
            self.notify(str(alert.get("body") or ""),
                        str(alert.get("title") or "TimeArc"))

    # -- HTTP ---------------------------------------------------------------
    def _post_json(self, route: str, payload: dict, timeout: float = 12.0) -> dict:
        body = json.dumps(payload or {}).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{route}",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def _get_json(self, route: str, timeout: float = 3.0) -> dict:
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{route}", method="GET"
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))


_TASKBAR_CREATED = 0
if _API is not None:
    try:
        _TASKBAR_CREATED = _API[0].RegisterWindowMessageW("TaskbarCreated")
    except Exception:
        _TASKBAR_CREATED = 0
