"""Monitoring on/off lifecycle: the tracker process is unloaded and respawned.

These tests use a real tracker subprocess in a temporary data directory so
they prove process-level behaviour (not just metadata): stopping monitoring
terminates the child, start monitoring opens a new coverage run, and the HTTP
API/diagnostics/tray payloads agree about the stopped state.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import uuid
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import server  # noqa: E402
import tracker  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_online(timeout: float = 12.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = tracker.status()
        if last.get("online") and last.get("alive"):
            return last
        time.sleep(0.1)
    raise AssertionError(f"tracker did not come online: {last}")


class MonitoringFixture(unittest.TestCase):
    def setUp(self):
        self.orig_data_dir = db.DATA_DIR
        self.orig_db_path = db.DB_PATH
        self.orig_server_db = server.DB_PATH
        self.orig_base_dir = server.BASE_DIR
        self.orig_port = server.PORT
        self.orig_env = {key: os.environ.get(key) for key in
                         ("TIMearc_DATA_DIR", "TIMearc_TRACKER_MUTEX")}
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-monitor-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        server.DB_PATH = db.DB_PATH
        os.environ["TIMearc_DATA_DIR"] = self.temp_dir
        os.environ["TIMearc_TRACKER_MUTEX"] = f"TimeArcTrackerTest-{uuid.uuid4()}"
        db.init_db()
        self._extra_procs: list[subprocess.Popen] = []

    def tearDown(self):
        try:
            server.set_monitoring(False)
        except Exception:
            pass
        for proc in self._extra_procs:
            if proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
        for key, value in self.orig_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        db.DATA_DIR = self.orig_data_dir
        db.DB_PATH = self.orig_db_path
        server.DB_PATH = self.orig_server_db
        server.BASE_DIR = self.orig_base_dir
        server.PORT = self.orig_port
        shutil.rmtree(self.temp_dir, ignore_errors=True)


class MonitoringLifecycleTests(MonitoringFixture):
    def _insert_history(self):
        now = int(time.time())
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO sessions(day, app, category, channel, start_ts, end_ts,"
                " seconds, source) VALUES(?,?,?,?,?,?,?,'tracker')",
                (date.today().isoformat(), "HistoryApp", "Other", "desktop",
                 now - 3600, now - 3500, 100),
            )

    def _history_total(self) -> int:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(seconds),0) s FROM sessions WHERE app='HistoryApp'"
            ).fetchone()
        return int(row["s"])

    def test_stop_unloads_tracker_and_start_spawns_new_coverage_run(self):
        self._insert_history()
        started = server.set_monitoring(True)
        self.assertTrue(started["started"])
        spawn_pid = started["pid"]
        self.assertTrue(tracker.pid_alive(spawn_pid))
        status = _wait_online()
        # The PID the tracker records is the real interpreter; on Windows a
        # venv python.exe is a launcher stub, so the Popen PID can differ in
        # source-tree runs (the frozen exe has no stub).
        first_pid = int(status["pid"])
        self.assertTrue(tracker.pid_alive(first_pid))
        self.assertEqual(db.get_setting("collect_enabled"), "1")
        runs_after_start = db.tracker_runs()
        self.assertEqual(len(runs_after_start), 1)
        self.assertIsNone(runs_after_start[0]["ended_ts"])

        # Starting again while it runs is a no-op, not a duplicate tracker.
        again = server.set_monitoring(True)
        self.assertFalse(again["started"])
        self.assertEqual(again["reason"], "already running")
        self.assertEqual(int(again["pid"]), first_pid)

        before = time.time()
        stopped = server.set_monitoring(False)
        elapsed = time.time() - before
        self.assertTrue(stopped["stopped"])
        self.assertTrue(stopped["graceful"])
        self.assertFalse(stopped["killed"])
        self.assertFalse(stopped["enabled"])
        self.assertLess(elapsed, 2.5)

        # The child process is really gone, not merely hidden.
        deadline = time.time() + 2.0
        while time.time() < deadline and tracker.pid_alive(spawn_pid):
            time.sleep(0.05)
        self.assertFalse(tracker.pid_alive(first_pid))
        self.assertFalse(tracker.pid_alive(spawn_pid))
        status = tracker.status()
        self.assertFalse(status["alive"])
        self.assertFalse(status["online"])
        self.assertFalse(status["enabled"])
        self.assertEqual(status["state"], "stopped")
        self.assertEqual(db.get_setting("collect_enabled"), "0")
        self.assertEqual(db.get_meta("tracker_pid"), "")

        # Coverage is closed at the last heartbeat and no 0-second row remains.
        runs = db.tracker_runs()
        self.assertEqual(len(runs), 1)
        self.assertIsNotNone(runs[0]["ended_ts"])
        self.assertLessEqual(runs[0]["started_ts"], runs[0]["ended_ts"])
        with db.connect() as conn:
            zero = conn.execute(
                "SELECT COUNT(*) c FROM sessions WHERE source='tracker'"
                " AND end_ts <= start_ts").fetchone()["c"]
        self.assertEqual(zero, 0)
        self.assertEqual(self._history_total(), 100)

        # Stopped payloads: summary, tray and diagnostics all agree.
        today = date.today().isoformat()
        summary = server.build_summary(today)
        tracking = summary["tracking"]
        self.assertFalse(tracking["enabled"])
        self.assertFalse(tracking["alive"])
        self.assertFalse(tracking["online"])
        self.assertEqual(tracking["state"], "stopped")
        tray = server.build_tray()
        self.assertFalse(tray["monitoring"])
        self.assertTrue(tray["paused"])
        self.assertEqual(tray["alerts"], [])
        self.assertFalse(tray["tracker"]["enabled"])
        diag = server.build_diagnostics()
        self.assertEqual(diag["fails"], 0)
        checks = {c["id"]: c for c in diag["checks"]}
        self.assertEqual(checks["tracker"]["status"], "info")
        self.assertEqual(checks["collect"]["action"], "Start monitoring")
        self.assertEqual(checks["idle"]["status"], "info")
        # A stale last-sample timestamp must not raise an offline alert while
        # monitoring is stopped on purpose.
        db.set_meta("last_sample", str(int(time.time()) - 100000))
        self.assertEqual(server.build_tray()["alerts"], [])
        self.assertEqual(server.build_diagnostics()["fails"], 0)

        # Restart is refused while monitoring is off (no respawn).
        restart = server.restart_tracker()
        self.assertFalse(restart["started"])
        self.assertEqual(restart["reason"], "monitoring stopped")
        self.assertFalse(tracker.pid_alive(first_pid))
        self.assertEqual(db.get_meta("tracker_pid"), "")

        # Starting again launches a fresh process and opens a second run so
        # the time while monitoring was off stays a visible coverage gap.
        time.sleep(1.1)
        restarted = server.set_monitoring(True)
        self.assertTrue(restarted["started"])
        second_spawn_pid = restarted["pid"]
        status = _wait_online()
        second_pid = int(status["pid"])
        self.assertNotEqual(first_pid, second_pid)
        self.assertTrue(tracker.pid_alive(second_pid))
        self.assertTrue(tracker.pid_alive(second_spawn_pid))
        self.assertEqual(db.get_setting("collect_enabled"), "1")
        runs = db.tracker_runs()
        self.assertEqual(len(runs), 2)
        self.assertIsNotNone(runs[0]["ended_ts"])
        self.assertIsNone(runs[1]["ended_ts"])
        self.assertGreaterEqual(runs[1]["started_ts"], runs[0]["ended_ts"])
        self.assertEqual(self._history_total(), 100)

        final = server.set_monitoring(False)
        self.assertTrue(final["stopped"])
        self.assertFalse(tracker.pid_alive(second_pid))
        deadline = time.time() + 2.0
        while time.time() < deadline and tracker.pid_alive(second_spawn_pid):
            time.sleep(0.05)
        self.assertFalse(tracker.pid_alive(second_spawn_pid))

    def test_force_kill_fallback_cleans_open_runs_and_zero_rows(self):
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._extra_procs.append(proc)
        now = int(time.time())
        db.set_meta("tracker_pid", str(proc.pid))
        db.set_meta("state", "tracking")
        db.set_meta("last_sample", str(now - 1))
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO tracker_runs(pid, started_ts, last_seen_ts, ended_ts)"
                " VALUES(?,?,?,NULL)", (proc.pid, now - 20, now - 5))
            conn.execute(
                "INSERT INTO sessions(day, app, category, channel, start_ts, end_ts,"
                " seconds, source) VALUES(?,?,?,?,?,?,?,'tracker')",
                (date.today().isoformat(), "ZeroRow", "Other", "desktop",
                 now - 1, now - 1, 0))
            conn.execute(
                "INSERT INTO sessions(day, app, category, channel, start_ts, end_ts,"
                 " seconds, source) VALUES(?,?,?,?,?,?,?,'tracker')",
                (date.today().isoformat(), "RealRow", "Other", "desktop",
                 now - 30, now - 10, 20))

        result = server._stop_tracker_locked(timeout=0.3)
        self.assertFalse(result["graceful"])
        self.assertTrue(result["killed"])
        self.assertTrue(result["stopped"])
        self.assertFalse(tracker.pid_alive(proc.pid))
        proc.wait(timeout=3)

        runs = db.tracker_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["ended_ts"], now - 5)
        with db.connect() as conn:
            apps = {r["app"] for r in conn.execute(
                "SELECT app FROM sessions WHERE source='tracker'")}
        self.assertEqual(apps, {"RealRow"})
        self.assertEqual(db.get_meta("tracker_pid"), "")
        self.assertEqual(db.get_meta("state"), "stopped")
        self.assertEqual(db.get_meta(tracker.STOP_PID_META), "")

    def test_supervise_tracker_respawns_killed_tracker_and_closes_coverage(self):
        started = server.set_monitoring(True)
        self.assertTrue(started["started"])
        first = _wait_online()
        first_pid = int(first["pid"])
        self.assertTrue(tracker.pid_alive(first_pid))

        # A healthy tracker is left alone.
        idle = server.supervise_tracker()
        self.assertEqual(idle["action"], "none")
        self.assertEqual(idle["reason"], "running")

        # Try to break it: kill the tracker while monitoring stays on.
        subprocess.run(["taskkill", "/PID", str(first_pid), "/F"],
                       capture_output=True, text=True, timeout=10)
        deadline = time.time() + 3.0
        while time.time() < deadline and tracker.pid_alive(first_pid):
            time.sleep(0.05)
        self.assertFalse(tracker.pid_alive(first_pid))
        self.assertFalse(tracker.status()["online"])
        self.assertEqual(db.get_setting("collect_enabled"), "1")

        result = server.supervise_tracker()
        self.assertEqual(result["action"], "restarted")
        self.assertTrue(result["started"])
        second = _wait_online()
        second_pid = int(second["pid"])
        self.assertNotEqual(first_pid, second_pid)
        self.assertTrue(tracker.pid_alive(second_pid))

        # Coverage: the killed run ends at its last heartbeat; a new run opens.
        runs = db.tracker_runs()
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[0]["pid"], first_pid)
        self.assertIsNotNone(runs[0]["ended_ts"])
        self.assertEqual(runs[1]["pid"], second_pid)
        self.assertIsNone(runs[1]["ended_ts"])
        diag = server.build_diagnostics()
        self.assertEqual(diag["fails"], 0, diag)
        checks = {c["id"]: c for c in diag["checks"]}
        self.assertEqual(checks["tracker"]["status"], "ok", checks["tracker"])
        self.assertEqual(checks["collect"]["status"], "ok", checks["collect"])
        # A second supervise call sees the fresh tracker and does nothing.
        self.assertEqual(server.supervise_tracker()["action"], "none")

    def test_supervise_tracker_never_respawns_while_monitoring_is_stopped(self):
        started = server.set_monitoring(True)
        self.assertTrue(started["started"])
        first_pid = int(_wait_online()["pid"])
        stopped = server.set_monitoring(False)
        self.assertTrue(stopped["stopped"])
        self.assertFalse(tracker.pid_alive(first_pid))

        for _ in range(3):
            result = server.supervise_tracker()
            self.assertEqual(result["action"], "none")
            self.assertEqual(result["reason"], "monitoring stopped")
        self.assertEqual(db.get_setting("collect_enabled"), "0")
        self.assertFalse(tracker.pid_alive(first_pid))
        self.assertEqual(len(db.tracker_runs()), 1)
        self.assertIsNotNone(db.tracker_runs()[0]["ended_ts"])

    def test_supervise_tracker_replaces_live_tracker_with_stale_heartbeat(self):
        started = server.set_monitoring(True)
        self.assertTrue(started["started"])
        first = _wait_online()
        old_pid = int(first["pid"])
        self.assertTrue(tracker.pid_alive(old_pid))

        # Simulate a hung tracker: process still alive, heartbeat stale.
        stale = dict(first)
        stale.update({"online": False, "ageSeconds": 999, "state": "tracking"})
        with mock.patch.object(tracker, "status", return_value=stale):
            result = server.supervise_tracker()
        self.assertEqual(result["action"], "restarted")
        self.assertTrue(result["started"])
        deadline = time.time() + 3.0
        while time.time() < deadline and tracker.pid_alive(old_pid):
            time.sleep(0.05)
        self.assertFalse(tracker.pid_alive(old_pid))
        second = _wait_online()
        new_pid = int(second["pid"])
        self.assertNotEqual(old_pid, new_pid)
        self.assertTrue(tracker.pid_alive(new_pid))
        runs = db.tracker_runs()
        self.assertEqual(len(runs), 2)
        self.assertIsNotNone(runs[0]["ended_ts"])
        self.assertIsNone(runs[1]["ended_ts"])
        self.assertEqual(server.build_diagnostics()["fails"], 0)

    def test_supervise_tracker_leaves_fresh_starting_tracker_alone(self):
        started = server.set_monitoring(True)
        self.assertTrue(started["started"])
        first = _wait_online()
        pid = int(first["pid"])
        starting = dict(first)
        starting.update({"online": False, "state": "starting", "ageSeconds": None})
        with mock.patch.object(tracker, "status", return_value=starting):
            result = server.supervise_tracker()
        self.assertEqual(result["action"], "none")
        self.assertEqual(result["reason"], "starting")
        self.assertEqual(int(result["pid"]), pid)
        self.assertTrue(tracker.pid_alive(pid))


class MonitoringHttpTests(MonitoringFixture):
    def setUp(self):
        super().setUp()
        self.httpd = None

    def tearDown(self):
        if getattr(self, "httpd", None) is not None:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
        super().tearDown()

    def _req(self, method: str, path: str, payload: dict | None = None) -> dict:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))

    def test_settings_endpoint_stops_and_starts_tracker_process(self):
        self.port = _free_port()
        server.PORT = self.port
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", self.port), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

        off = self._req("POST", "/api/settings", {"collect_enabled": "0"})
        self.assertTrue(off["ok"])
        self.assertEqual(off["data"]["collect_enabled"], "0")
        action = off["data"]["monitoringAction"]
        self.assertFalse(action["enabled"])
        self.assertTrue(action["stopped"])

        summary = self._req("GET", f"/api/summary?date={date.today().isoformat()}")
        self.assertFalse(summary["data"]["tracking"]["enabled"])
        self.assertFalse(summary["data"]["tracking"]["alive"])
        self.assertEqual(summary["data"]["tracking"]["state"], "stopped")
        tray = self._req("GET", "/api/tray")
        self.assertFalse(tray["data"]["monitoring"])
        self.assertTrue(tray["data"]["paused"])
        self.assertEqual(tray["data"]["alerts"], [])
        diag = self._req("GET", "/api/diagnostics")
        self.assertEqual(diag["data"]["fails"], 0)
        checks = {c["id"]: c for c in diag["data"]["checks"]}
        self.assertEqual(checks["collect"]["action"], "Start monitoring")

        restart = self._req("POST", "/api/tracker/restart", {})
        self.assertFalse(restart["result"]["started"])
        self.assertEqual(restart["result"]["reason"], "monitoring stopped")

        on = self._req("POST", "/api/settings", {"collect_enabled": "1"})
        self.assertTrue(on["ok"])
        self.assertEqual(on["data"]["collect_enabled"], "1")
        self.assertTrue(on["data"]["monitoringAction"]["started"])
        pid = on["data"]["monitoringAction"]["pid"]
        _wait_online()
        self.assertTrue(tracker.pid_alive(pid))

        summary = self._req("GET", f"/api/summary?date={date.today().isoformat()}")
        self.assertTrue(summary["data"]["tracking"]["enabled"])
        self.assertTrue(summary["data"]["tracking"]["alive"])
        self.assertTrue(summary["data"]["tracking"]["online"])
        tray = self._req("GET", "/api/tray")
        self.assertTrue(tray["data"]["monitoring"])
        self.assertTrue(tray["data"]["tracker"]["enabled"])
        diag = self._req("GET", "/api/diagnostics")
        checks = {c["id"]: c for c in diag["data"]["checks"]}
        self.assertEqual(checks["collect"]["status"], "ok")
        self.assertEqual(checks["tracker"]["status"], "ok")

        off_again = self._req("POST", "/api/settings", {"collect_enabled": "0"})
        self.assertTrue(off_again["data"]["monitoringAction"]["stopped"])
        deadline = time.time() + 2.0
        while time.time() < deadline and tracker.pid_alive(pid):
            time.sleep(0.05)
        self.assertFalse(tracker.pid_alive(pid))


class ApiBoundaryTests(MonitoringFixture):
    """Fuzzed API input must get a clear 4xx and never corrupt state."""

    def setUp(self):
        super().setUp()
        self.port = _free_port()
        server.PORT = self.port
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", self.port), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        if getattr(self, "httpd", None) is not None:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
        super().tearDown()

    def _raw(self, method: str, path: str, body: bytes | None = None):
        import urllib.error
        url = f"http://127.0.0.1:{self.port}{path}"
        headers = {"Content-Type": "application/json"} if (body is not None or method == "POST") else {}
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def _json(self, method: str, path: str, body: bytes | None = None):
        status, text = self._raw(method, path, body)
        return status, json.loads(text)

    def test_invalid_posts_are_rejected_with_4xx_and_state_stays_intact(self):
        started = server.set_monitoring(True)
        self.assertTrue(started["started"])
        pid = int(_wait_online()["pid"])

        bad_bodies = [
            b"[]", b"null", b'"foo"', b"{not json",
            b'{"collect_enabled":', b'{"collect_enabled":"banana"}',
            b'{"collect_enabled":2}', b'{"collect_enabled":null}',
            b'{"sample_interval":"abc"}', b'{"sample_interval":0}',
            b'{"idle_threshold":-5}', b'{"week_start":"funday"}',
            b'{"profile_name":123}', b'{"unknown_key":"x"}',
        ]
        for body in bad_bodies:
            status, data = self._json("POST", "/api/settings", body)
            self.assertEqual(status, 400, (body, status, data))
            self.assertFalse(data["ok"], (body, data))

        # An empty body or empty object has no settings to apply and is rejected.
        for body in (None, b"{}"):
            status, data = self._json("POST", "/api/settings", body)
            self.assertEqual(status, 400, (body, status, data))
            self.assertFalse(data["ok"], (body, data))

        # The typo above must not have stopped monitoring or changed settings.
        self.assertEqual(db.get_setting("collect_enabled"), "1")
        self.assertTrue(tracker.pid_alive(pid))
        self.assertEqual(db.get_setting("sample_interval"), "5")

        other_bad = [
            ("POST", "/api/limits", b'{"app":"TestApp","seconds":"abc"}'),
            ("POST", "/api/limits", b'{"app":"TestApp","seconds":-5}'),
            ("POST", "/api/limits", b'{"app":"TestApp","seconds":999999999999}'),
            ("POST", "/api/limits", b'{"app":"TestApp"}'),
            ("POST", "/api/limits", b'{"app":"","seconds":60}'),
            ("POST", "/api/limits", b'{"app":"TestApp","seconds":60,"enabled":"maybe"}'),
            ("POST", "/api/categories", b'{"app":"TestApp","category":"Nope"}'),
            ("POST", "/api/categories", b'{"app":"TestApp","category":"Distraction","kind":"weird"}'),
            ("POST", "/api/categories", b'{"app":7,"category":"Distraction"}'),
            ("POST", "/api/pomodoro", b'{"minutes":"abc"}'),
            ("POST", "/api/pomodoro", b'{"minutes":0}'),
            ("POST", "/api/pomodoro", b'{"minutes":25,"kind":"nap"}'),
            ("POST", "/api/startup", b"{}"),
            ("POST", "/api/startup", b'{"enable":"maybe"}'),
        ]
        for method, path, body in other_bad:
            status, data = self._json(method, path, body)
            self.assertEqual(status, 400, (path, body, status, data))
            self.assertFalse(data["ok"], (path, body, data))

        for path in ("/api/summary?date=banana", "/api/summary?date=2026-13-01",
                     "/api/calendar?month=banana", "/api/calendar?month=2026-1",
                     "/api/pomodoro?date=banana", "/api/export.csv?date=banana"):
            status, data = self._json("GET", path)
            self.assertEqual(status, 400, (path, status, data))
            self.assertFalse(data["ok"], (path, data))

        for method, path in (("GET", "/api/nope"), ("POST", "/api/nope"),
                             ("GET", "/..%2f..%2fserver.py")):
            status, data = self._json(method, path, b"{}" if method == "POST" else None)
            self.assertIn(status, (403, 404), (method, path, status, data))
            self.assertFalse(data["ok"])

        # No 500s above and the monitoring state is still healthy.
        self.assertEqual(db.get_setting("collect_enabled"), "1")
        self.assertTrue(tracker.pid_alive(pid))
        self.assertTrue(tracker.status()["online"])
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) c FROM limits").fetchone()["c"], 0)

    def test_valid_settings_and_limits_still_work(self):
        status, data = self._json("POST", "/api/settings", b'{"sample_interval":10}')
        self.assertEqual(status, 200, data)
        self.assertEqual(data["data"]["sample_interval"], "10")
        status, data = self._json("POST", "/api/limits",
                                  b'{"app":"TestApp","seconds":600,"enabled":true}')
        self.assertEqual(status, 200, data)
        with db.connect() as conn:
            row = conn.execute("SELECT seconds, enabled FROM limits WHERE app='TestApp'").fetchone()
        self.assertEqual((row["seconds"], row["enabled"]), (600, 1))
        status, data = self._json("POST", "/api/limits", b'{"app":"TestApp","seconds":0}')
        self.assertEqual(status, 200, data)
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) c FROM limits").fetchone()["c"], 0)


class ServerStartupMonitoringTests(MonitoringFixture):
    def test_create_server_does_not_spawn_tracker_when_monitoring_off(self):
        db.set_setting("collect_enabled", "0")
        port = _free_port()
        httpd = None
        with mock.patch.object(server, "find_port", return_value=port), \
                mock.patch.object(server, "ensure_startup"), \
                mock.patch.object(server, "migrate_startup_shortcut"), \
                mock.patch.object(server, "cleanup_stale_shortcuts"), \
                mock.patch.object(server, "start_tracker") as start_mock, \
                mock.patch.object(server, "stop_tracker") as stop_mock:
            httpd, bound = server.create_server(port, start_tracker_process=True)
            try:
                self.assertEqual(bound, port)
                start_mock.assert_not_called()
                # The server enforces the persisted off state (e.g. after an
                # upgrade from a version whose tracker did not exit by itself).
                stop_mock.assert_called_once()
                status = tracker.status()
                self.assertFalse(status["enabled"])
                self.assertFalse(status["alive"])
                self.assertEqual(status["state"], "stopped")
            finally:
                if httpd is not None:
                    httpd.server_close()

    def test_create_server_starts_tracker_when_monitoring_on(self):
        db.set_setting("collect_enabled", "1")
        port = _free_port()
        with mock.patch.object(server, "find_port", return_value=port), \
                mock.patch.object(server, "ensure_startup"), \
                mock.patch.object(server, "migrate_startup_shortcut"), \
                mock.patch.object(server, "cleanup_stale_shortcuts"), \
                mock.patch.object(server, "start_tracker", return_value={"started": True}) as start_mock, \
                mock.patch.object(server, "stop_tracker") as stop_mock:
            httpd, bound = server.create_server(port, start_tracker_process=True)
            try:
                self.assertEqual(bound, port)
                start_mock.assert_called_once()
                stop_mock.assert_not_called()
            finally:
                httpd.server_close()

    def test_create_server_does_not_seed_demo(self):
        db.set_setting("collect_enabled", "0")
        port = _free_port()
        httpd = None
        with mock.patch.object(server, "find_port", return_value=port), \
                mock.patch.object(server, "ensure_startup"), \
                mock.patch.object(server, "migrate_startup_shortcut"), \
                mock.patch.object(server, "cleanup_stale_shortcuts"), \
                mock.patch.object(server, "start_tracker") as start_mock, \
                mock.patch.object(server, "stop_tracker") as stop_mock:
            httpd, bound = server.create_server(port, start_tracker_process=True)
            try:
                self.assertEqual(bound, port)
                self.assertEqual(db.count_demo(), 0)
                with db.connect() as conn:
                    self.assertEqual(conn.execute("SELECT COUNT(*) c FROM sessions")
                                     .fetchone()["c"], 0)
                self.assertFalse(hasattr(server, "seed_first_run"))
                start_mock.assert_not_called()
                stop_mock.assert_called_once()
            finally:
                if httpd is not None:
                    httpd.server_close()


if __name__ == "__main__":
    unittest.main()
