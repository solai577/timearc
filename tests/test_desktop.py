"""Desktop helpers: native tray window, session-end messages, launcher utils."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import updater  # noqa: E402
from desktop import launcher, paths, tray  # noqa: E402


class LauncherHelperTests(unittest.TestCase):
    def test_pid_running_checks_real_process(self):
        self.assertTrue(launcher._pid_running(os.getpid()))
        proc = subprocess.Popen(
            [sys.executable, "-c", "pass"],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        proc.wait(timeout=10)
        self.assertFalse(launcher._pid_running(proc.pid))
        self.assertFalse(launcher._pid_running(0))
        self.assertFalse(launcher._pid_running("not-a-pid"))
        self.assertFalse(launcher._pid_running(None))

    def test_runtime_file_round_trip_in_data_dir(self):
        old = os.environ.get("TIMearc_DATA_DIR")
        with tempfile.TemporaryDirectory() as temp:
            os.environ["TIMearc_DATA_DIR"] = temp
            try:
                self.assertEqual(launcher.read_runtime(), {})
                launcher.write_runtime(12345)
                info = launcher.read_runtime()
                self.assertEqual(info["pid"], os.getpid())
                self.assertEqual(info["port"], 12345)
                self.assertEqual(info["version"], paths.VERSION)
                self.assertTrue(os.path.isfile(paths.runtime_file()))
            finally:
                if old is None:
                    os.environ.pop("TIMearc_DATA_DIR", None)
                else:
                    os.environ["TIMearc_DATA_DIR"] = old

    def test_mutex_name_can_be_isolated_for_tests(self):
        old = os.environ.get("TIMearc_MUTEX")
        os.environ["TIMearc_MUTEX"] = f"TimeArcTestMutex-{os.getpid()}-{id(self)}"
        try:
            launcher.release_mutex()
            self.assertTrue(launcher.acquire_mutex())
            self.assertFalse(launcher.acquire_mutex())
            launcher.release_mutex()
            # After release the name can be acquired again.
            self.assertTrue(launcher.acquire_mutex())
        finally:
            launcher.release_mutex()
            if old is None:
                os.environ.pop("TIMearc_MUTEX", None)
            else:
                os.environ["TIMearc_MUTEX"] = old

    def test_launcher_does_not_import_webview_at_module_level(self):
        # The background supervisor must stay light: importing the launcher
        # module in a fresh interpreter must not pull in pywebview.
        code = (
            "import sys; sys.path.insert(0, r'%s');"
            "import desktop.launcher;"
            "assert 'webview' not in sys.modules, 'webview imported eagerly';"
            "print('ok')" % paths.app_dir()
        )
        res = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True,
            timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "ok")


@unittest.skipUnless(os.name == "nt" and tray._API is not None, "Windows tray window")
class TrayWindowTests(unittest.TestCase):
    def test_session_end_messages_invoke_cleanup_callback(self):
        called = threading.Event()
        reasons: list[str] = []

        def on_end():
            reasons.append("ended")
            time.sleep(0.4)  # prove WM_ENDSESSION waits for cleanup to finish
            called.set()

        ctrl = tray.TrayController(
            port=1, data_dir=tempfile.gettempdir(), use_icon=False,
            on_session_end=on_end,
        )
        self.assertTrue(ctrl.start())
        try:
            hwnd = ctrl._hwnd
            self.assertTrue(hwnd)
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            send = user32.SendMessageW
            send.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
            send.restype = wt.LPARAM
            post = user32.PostMessageW
            post.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
            post.restype = wt.BOOL
            # WM_QUERYENDSESSION must allow shutdown (TRUE).
            reply = send(hwnd, 0x0011, 0, 0)
            self.assertEqual(int(reply), 1)
            # WM_ENDSESSION with wParam=TRUE must run cleanup synchronously
            # before returning, even though the hidden window has no visible
            # UI: Windows (notably on Modern Standby sleep) can kill the
            # process immediately after this message returns.
            reply = send(hwnd, 0x0016, 1, 0)
            self.assertEqual(int(reply), 0)
            self.assertTrue(called.is_set(),
                            "session-end cleanup did not finish before WM_ENDSESSION returned")
            self.assertEqual(reasons, ["ended"])
            # WM_ENDSESSION with wParam=FALSE (shutdown cancelled) must not.
            called.clear()
            self.assertTrue(post(hwnd, 0x0016, 0, 0))
            # Follow with a ping that is processed after the false message so
            # we know it was handled, and verify no callback arrived.
            send(hwnd, 0, 0, 0)
            self.assertFalse(called.is_set())
        finally:
            ctrl.stop()
        self.assertFalse(ctrl.loop_ok)
        self.assertTrue(ctrl._thread is None or not ctrl._thread.is_alive())

    def test_session_end_callback_can_stop_tray_inline_without_deadlock(self):
        called = threading.Event()
        holder = {}

        def on_end():
            holder["ctrl"].stop()
            called.set()

        ctrl = tray.TrayController(
            port=1, data_dir=tempfile.gettempdir(), use_icon=False,
            on_session_end=on_end,
        )
        holder["ctrl"] = ctrl
        self.assertTrue(ctrl.start())
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            send = user32.SendMessageTimeoutW
            send.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM,
                             wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t)]
            send.restype = wt.LPARAM
            res = ctypes.c_size_t(0)
            ok = send(ctrl._hwnd, 0x0016, 1, 0, 0x0002, 4000, ctypes.byref(res))
            self.assertTrue(ok, "inline session-end cleanup deadlocked")
            self.assertTrue(called.is_set())
            deadline = time.time() + 3.0
            while time.time() < deadline and ctrl._thread.is_alive():
                time.sleep(0.05)
            self.assertFalse(ctrl._thread.is_alive())
            self.assertFalse(ctrl.loop_ok)
        finally:
            ctrl.stop()

    def test_hidden_window_class_removed_after_stop(self):
        ctrl = tray.TrayController(
            port=1, data_dir=tempfile.gettempdir(), use_icon=False,
        )
        self.assertTrue(ctrl.start())
        hwnd = ctrl._hwnd
        self.assertTrue(hwnd)
        ctrl.stop()
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.IsWindow.argtypes = [wt.HWND]
        user32.IsWindow.restype = wt.BOOL
        self.assertFalse(bool(user32.IsWindow(hwnd)))

    def test_apply_state_updates_mode_without_icon(self):
        ctrl = tray.TrayController(port=1, data_dir=tempfile.gettempdir(),
                                   use_icon=False)
        ctrl._apply_state({"monitoring": False, "total": 10})
        self.assertFalse(ctrl._monitoring)
        ctrl._apply_state({"monitoring": True, "total": 95, "alerts": []})
        self.assertTrue(ctrl._monitoring)
        ctrl._apply_state({"paused": True, "total": 0})
        self.assertFalse(ctrl._monitoring)
        self.assertEqual(tray.format_duration(59), "59s")
        self.assertEqual(tray.format_duration(120), "2m")
        self.assertEqual(tray.format_duration(3660), "1h 01m")
        self.assertEqual(tray.format_duration(7200), "2h")


class BackgroundJobTests(unittest.TestCase):
    def setUp(self):
        self.orig_data_dir = db.DATA_DIR
        self.orig_db_path = db.DB_PATH
        self.orig_disable = os.environ.get("TIMearc_DISABLE_UPDATE_CHECK")
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-jobs-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        db.init_db()

    def tearDown(self):
        if self.orig_disable is None:
            os.environ.pop("TIMearc_DISABLE_UPDATE_CHECK", None)
        else:
            os.environ["TIMearc_DISABLE_UPDATE_CHECK"] = self.orig_disable
        db.DATA_DIR = self.orig_data_dir
        db.DB_PATH = self.orig_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_backup_once_creates_backup_then_skips_same_day(self):
        with self.assertLogs("timearc", level="INFO") as cm:
            first = launcher._backup_once()
        self.assertIsInstance(first, dict)
        self.assertTrue(first["name"].startswith("auto-usage-"))
        self.assertTrue(os.path.isfile(first["path"]))
        created = [line for line in cm.output
                   if "automatic backup created:" in line]
        self.assertEqual(len(created), 1, cm.output)
        self.assertIsNone(launcher._backup_once())
        backups = os.listdir(os.path.join(self.temp_dir, "backups"))
        self.assertEqual(len(backups), 1, backups)

    def test_update_once_disabled_by_env(self):
        os.environ["TIMearc_DISABLE_UPDATE_CHECK"] = "1"
        with mock.patch.object(updater, "check_for_update",
                               side_effect=AssertionError("network call")):
            self.assertIsNone(launcher._update_once())

    def test_update_once_calls_check_and_logs(self):
        os.environ.pop("TIMearc_DISABLE_UPDATE_CHECK", None)
        result = {"latest": "1.4.1", "available": True, "error": ""}
        with mock.patch.object(updater, "check_for_update",
                               return_value=result) as check:
            with self.assertLogs("timearc", level="INFO") as cm:
                got = launcher._update_once()
        self.assertEqual(got, result)
        check.assert_called_once_with()
        self.assertIn("update check: latest=1.4.1 available=True error=",
                      "\n".join(cm.output))


class TrayNotifyTests(unittest.TestCase):
    @unittest.skipUnless(tray._API is not None, "Windows tray API")
    def test_notify_returns_bool_and_logs_outcome(self):
        class FakeShell:
            def __init__(self):
                self.results = [1, 0]
                self.calls = []

            def Shell_NotifyIconW(self, action, ptr):
                self.calls.append(action)
                return self.results.pop(0) if self.results else 0

        fake_shell = FakeShell()
        orig_api = tray._API
        ctrl = tray.TrayController(port=1, data_dir=tempfile.gettempdir(), use_icon=False)
        ctrl.icon_ok = True
        ctrl._hwnd = 12345
        tray._API = (None, fake_shell, None)
        try:
            with self.assertLogs("timearc", level="INFO") as cm:
                first = ctrl.notify("hello", "Title")
            self.assertIs(first, True)
            self.assertIn("notification shown: Title ok=True", "\n".join(cm.output))
            self.assertEqual(fake_shell.calls, [tray.NIM_MODIFY])
            with self.assertLogs("timearc", level="WARNING") as cm:
                second = ctrl.notify("hello", "Title")
            self.assertIs(second, False)
            self.assertIn("notification failed: Title ok=False", "\n".join(cm.output))
            self.assertEqual(len(fake_shell.calls), 2)
            ctrl.icon_ok = False
            self.assertIs(ctrl.notify("hello", "Title"), False)
            self.assertIs(ctrl.notify("", "Title"), False)
            self.assertEqual(len(fake_shell.calls), 2)
        finally:
            tray._API = orig_api

    def test_apply_state_dedupes_alerts_by_id(self):
        from unittest import mock
        ctrl = tray.TrayController(port=1, data_dir=tempfile.gettempdir(), use_icon=False)
        original = ctrl.notify
        fake = mock.Mock(return_value=True)
        ctrl.notify = fake
        try:
            alert = {"id": "limit:TestApp", "title": "TimeArc limit",
                     "body": "TestApp reached its limit"}
            ctrl._apply_state({"monitoring": True, "total": 10, "alerts": [alert]})
            ctrl._apply_state({"monitoring": True, "total": 20, "alerts": [dict(alert)]})
            fake.assert_called_once_with("TestApp reached its limit", "TimeArc limit")
            ctrl._apply_state({"monitoring": True, "total": 20, "alerts": [
                dict(alert), {"id": "other", "title": "T", "body": "B"}]})
            self.assertEqual(fake.call_count, 2)
        finally:
            ctrl.notify = original


if __name__ == "__main__":
    unittest.main()
