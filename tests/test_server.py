"""Server aggregation, coverage and Windows startup shortcut tests."""
from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime, time as dtime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import server  # noqa: E402
import updater  # noqa: E402


class DurationTests(unittest.TestCase):
    def test_short_duration_ranges(self):
        self.assertEqual(server._short_duration(1), "1s")
        self.assertEqual(server._short_duration(60), "1m")
        self.assertEqual(server._short_duration(3600), "1h")
        self.assertEqual(server._short_duration(3660), "1h 01m")


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.orig_data_dir = db.DATA_DIR
        self.orig_db_path = db.DB_PATH
        self.orig_server_db = server.DB_PATH
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-server-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        server.DB_PATH = db.DB_PATH
        db.init_db()
        self.yesterday = (date.today() - timedelta(days=1))
        self.day = self.yesterday.isoformat()
        self.day_start = int(datetime.combine(self.yesterday, dtime.min).timestamp())

    def tearDown(self):
        db.DATA_DIR = self.orig_data_dir
        db.DB_PATH = self.orig_db_path
        server.DB_PATH = self.orig_server_db
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _insert_session(self, day, app, start, end, seconds):
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO sessions(day, app, category, channel, start_ts, end_ts,"
                " seconds, source) VALUES(?,?,?,?,?,?,?,'tracker')",
                (day, app, "Other", "desktop", start, end, seconds),
            )

    def test_summary_exposes_coverage_from_tracker_runs(self):
        t0 = self.day_start
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO tracker_runs(pid, started_ts, last_seen_ts, ended_ts)"
                " VALUES(?,?,?,?)", (123, t0 + 3600, t0 + 3660, t0 + 3660)
            )
            conn.execute(
                "INSERT INTO tracker_runs(pid, started_ts, last_seen_ts, ended_ts)"
                " VALUES(?,?,?,NULL)", (124, t0 + 7200, t0 + 7300)
            )
        self._insert_session(self.day, "A", t0 + 3600, t0 + 3610, 10)
        summary = server.build_summary(self.day)
        cov = summary["coverage"]
        self.assertTrue(cov["known"])
        self.assertEqual(cov["firstTs"], t0 + 3600)
        self.assertEqual(cov["seconds"], 160)
        self.assertTrue(cov["partialStart"])
        self.assertEqual(cov["intervals"], [[t0 + 3600, t0 + 3660], [t0 + 7200, t0 + 7300]])
        self.assertEqual(summary["total"], 10)

    def test_summary_without_runs_is_not_marked_partial(self):
        summary = server.build_summary(self.day)
        cov = summary["coverage"]
        self.assertFalse(cov["known"])
        self.assertFalse(cov["partialStart"])
        self.assertIsNone(cov["firstTs"])

    def test_summary_clips_rows_to_the_requested_day(self):
        t0 = self.day_start
        midnight = t0 + 86400
        self._insert_session(self.day, "D", midnight - 10, midnight + 10, 20)
        summary = server.build_summary(self.day)
        self.assertEqual(summary["total"], 10)
        self.assertEqual(summary["series"]["desktop"][23], 10)
        self.assertTrue(all(v == 0 for v in summary["series"]["desktop"][:23]))
        self.assertEqual(summary["items"][0]["seconds"], 10)
        self.assertEqual(summary["activity"][0]["end"], midnight)

    def test_summary_reports_total_sessions(self):
        self.assertEqual(server.build_summary(self.day)["totalSessions"], 0)
        self._insert_session(self.day, "A", self.day_start, self.day_start + 10, 10)
        self.assertEqual(server.build_summary(self.day)["totalSessions"], 1)

    def test_summary_recomputes_from_real_span(self):
        t0 = self.day_start + 100
        self._insert_session(self.day, "Bad", t0, t0 + 67, 20)
        summary = server.build_summary(self.day)
        self.assertEqual(summary["total"], 67)
        self.assertEqual(summary["items"][0]["seconds"], 67)


def _run_ps(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.orig_appdata = os.environ.get("APPDATA")
        self.orig_base_dir = server.BASE_DIR
        self.orig_exe = sys.executable
        self.orig_data_dir = db.DATA_DIR
        self.orig_db_path = db.DB_PATH
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-startup-")
        os.environ["APPDATA"] = self.temp_dir
        os.makedirs(os.path.join(self.temp_dir, "Microsoft", "Windows", "Start Menu",
                                 "Programs", "Startup"), exist_ok=True)
        server.BASE_DIR = self.temp_dir
        with open(os.path.join(self.temp_dir, "run.bat"), "w", encoding="utf-8") as fh:
            fh.write("@echo off\r\n")
        db.DATA_DIR = os.path.join(self.temp_dir, "data")
        db.DB_PATH = os.path.join(db.DATA_DIR, "usage.db")
        db.init_db()
        self.marker = {"value": None}

        def read_marker():
            return self.marker["value"]

        def write_marker(enabled):
            self.marker["value"] = "1" if enabled else "0"
            return True

        self.p_read = mock.patch.object(server, "_startup_marker", side_effect=read_marker)
        self.p_write = mock.patch.object(server, "_write_startup_marker", side_effect=write_marker)
        self.p_read.start()
        self.p_write.start()
        self.p_frozen = mock.patch.object(sys, "frozen", False, create=True)
        self.p_frozen.start()

    def tearDown(self):
        self.p_frozen.stop()
        self.p_write.stop()
        self.p_read.stop()
        if self.orig_appdata is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = self.orig_appdata
        server.BASE_DIR = self.orig_base_dir
        sys.executable = self.orig_exe
        db.DATA_DIR = self.orig_data_dir
        db.DB_PATH = self.orig_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _make_shortcut(self, path, target, args=""):
        script = (
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{p}');"
            "$s.TargetPath='{t}';$s.Arguments='{a}';$s.Save()"
        ).format(p=path.replace("'", "''"), t=target.replace("'", "''"),
                 a=args.replace("'", "''"))
        res = _run_ps(script)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_set_startup_writes_and_validates_real_shortcut(self):
        self.assertTrue(server.set_startup(True))
        self.assertTrue(os.path.exists(server.startup_shortcut()))
        self.assertTrue(server.startup_enabled())
        self.assertEqual(self.marker["value"], "1")
        status = server.startup_status()
        self.assertTrue(status["enabled"])
        self.assertEqual(status["arguments"], "")

        self._make_shortcut(server.startup_shortcut(), r"C:\old\TimeArc.exe", "--background")
        self.assertFalse(server.startup_enabled())
        status = server.startup_status()
        self.assertFalse(status["enabled"])
        self.assertTrue(status["exists"])
        self.assertIn("another", status["reason"].lower())

        self.assertTrue(server.set_startup(True))
        self.assertTrue(server.startup_enabled())
        self.assertFalse(server.set_startup(False))
        self.assertFalse(os.path.exists(server.startup_shortcut()))
        self.assertEqual(self.marker["value"], "0")

    def test_frozen_ensure_startup_self_heals_unless_opted_out(self):
        fake_exe = os.path.join(self.temp_dir, "TimeArc.exe")
        with open(fake_exe, "wb") as fh:
            fh.write(b"MZ")
        sys.frozen = True
        sys.executable = fake_exe

        # Legacy upgrade: no marker and no shortcut -> auto-enable in the tray.
        status = server.ensure_startup()
        self.assertTrue(status["enabled"])
        self.assertEqual(status["arguments"], "--background")
        self.assertEqual(os.path.normcase(status["target"]), os.path.normcase(fake_exe))
        self.assertEqual(self.marker["value"], "1")

        # A broken shortcut is repaired automatically.
        self._make_shortcut(server.startup_shortcut(), r"D:\old\TimeArc.exe", "")
        status = server.ensure_startup()
        self.assertTrue(status["enabled"])
        self.assertEqual(os.path.normcase(status["target"]), os.path.normcase(fake_exe))

        # Explicit opt-out (installer unchecked task or Settings toggle) wins.
        self.marker["value"] = "0"
        os.remove(server.startup_shortcut())
        status = server.ensure_startup()
        self.assertFalse(status["enabled"])
        self.assertFalse(os.path.exists(server.startup_shortcut()))

    def test_migrate_legacy_startup_shortcut(self):
        fake_exe = os.path.join(self.temp_dir, "TimeArc.exe")
        with open(fake_exe, "wb") as fh:
            fh.write(b"MZ")
        sys.frozen = True
        sys.executable = fake_exe
        legacy = server.legacy_startup_shortcut()
        self._make_shortcut(legacy, r"D:\projects\stayfree\TimeArc.exe", "")
        server.migrate_startup_shortcut()
        self.assertFalse(os.path.exists(legacy))
        self.assertTrue(server.startup_enabled())

    def test_cleanup_stale_start_menu_shortcut(self):
        fake_exe = os.path.join(self.temp_dir, "TimeArc.exe")
        with open(fake_exe, "wb") as fh:
            fh.write(b"MZ")
        sys.frozen = True
        sys.executable = fake_exe
        programs = os.path.join(self.temp_dir, "Microsoft", "Windows", "Start Menu",
                                "Programs")
        stale = os.path.join(programs, "TimeArc.lnk")
        self._make_shortcut(stale, r"D:\projects\stayfree\TimeArc.exe", "")
        server.cleanup_stale_shortcuts()
        self.assertFalse(os.path.exists(stale))


class NotifyHookTests(unittest.TestCase):
    def setUp(self):
        self.orig_data_dir = db.DATA_DIR
        self.orig_db_path = db.DB_PATH
        self.orig_server_db = server.DB_PATH
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-notify-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        server.DB_PATH = db.DB_PATH
        db.init_db()
        server.set_notifier(None)
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        server.set_notifier(None)
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        db.DATA_DIR = self.orig_data_dir
        db.DB_PATH = self.orig_db_path
        server.DB_PATH = self.orig_server_db
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _get(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    def _post(self, path, payload=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            body = json.dumps(payload or {}).encode("utf-8")
            conn.request("POST", path, body=body,
                         headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    def test_without_notifier_returns_503_and_settings_flag_false(self):
        status, body = self._post("/api/notify-test", {})
        self.assertEqual(status, 503)
        self.assertFalse(body["ok"])
        self.assertEqual(body["error"], "Notifications are not available")
        status, body = self._get("/api/settings")
        self.assertEqual(status, 200)
        self.assertIs(body["data"]["notifications"], False)

    def test_notifier_true_returns_200_and_is_called(self):
        calls = []

        def fake(message, title="TimeArc"):
            calls.append((message, title))
            return True

        server.set_notifier(fake)
        status, body = self._post("/api/notify-test", {})
        self.assertEqual((status, body), (200, {"ok": True}))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "TimeArc")
        self.assertTrue(calls[0][0])
        status, body = self._get("/api/settings")
        self.assertIs(body["data"]["notifications"], True)

    def test_notifier_false_returns_503(self):
        server.set_notifier(lambda message, title="TimeArc": False)
        status, body = self._post("/api/notify-test", {})
        self.assertEqual(status, 503)
        self.assertFalse(body["ok"])


class UpdateApiTests(unittest.TestCase):
    def setUp(self):
        self.orig_data_dir = db.DATA_DIR
        self.orig_db_path = db.DB_PATH
        self.orig_server_db = server.DB_PATH
        self.orig_quit = server.QUIT_HANDLER
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-update-api-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        server.DB_PATH = db.DB_PATH
        db.init_db()
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        server.QUIT_HANDLER = self.orig_quit
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        db.DATA_DIR = self.orig_data_dir
        db.DB_PATH = self.orig_db_path
        server.DB_PATH = self.orig_server_db
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _get(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    def _post(self, path, payload=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            body = json.dumps(payload or {}).encode("utf-8")
            conn.request("POST", path, body=body,
                         headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    def test_get_update_never_triggers_network(self):
        with mock.patch.object(updater, "check_for_update",
                               side_effect=AssertionError("network call")):
            status, body = self._get("/api/update")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"ok": True, "data": updater.get_state()})

    def test_post_update_check_calls_forced_check(self):
        result = {"current": "1.4.0", "latest": "1.4.1", "available": True}
        with mock.patch.object(updater, "check_for_update",
                               return_value=result) as check:
            status, body = self._post("/api/update/check", {})
        self.assertEqual((status, body), (200, {"ok": True, "data": result}))
        check.assert_called_once_with(force=True)

    def test_post_update_install_error_and_success(self):
        with mock.patch.object(updater, "begin_install", return_value={
                "ok": False, "status": 409, "error": "No update available"}) as begin:
            status, body = self._post("/api/update/install", {})
        self.assertEqual((status, body.get("ok"), body.get("error")),
                         (409, False, "No update available"))
        callback = begin.call_args.args[0]
        self.assertTrue(callable(callback))

        quits = []
        server.QUIT_HANDLER = lambda: quits.append(1)
        seen = {}

        def fake_begin(cb):
            seen["cb"] = cb
            return {"ok": True, "installing": True, "version": "1.4.1",
                    "script": "x", "installer": "y"}

        with mock.patch.object(updater, "begin_install", side_effect=fake_begin):
            status, body = self._post("/api/update/install", {})
        self.assertEqual((status, body),
                         (200, {"ok": True, "installing": True, "version": "1.4.1"}))
        self.assertIs(seen["cb"], server.QUIT_HANDLER)
        seen["cb"]()
        self.assertEqual(quits, [1])

    def test_settings_accept_backup_and_update_toggles(self):
        status, body = self._post("/api/settings",
                                  {"auto_backup": False, "auto_update_check": "0"})
        self.assertEqual(status, 200)
        self.assertEqual(body["data"]["auto_backup"], "0")
        self.assertEqual(body["data"]["auto_update_check"], "0")
        self.assertEqual(db.get_setting("auto_backup"), "0")
        self.assertEqual(db.get_setting("auto_update_check"), "0")
        status, body = self._post("/api/settings", {"auto_update_check": "maybe"})
        self.assertEqual((status, body.get("ok")), (400, False))
        status, body = self._post("/api/settings", {"auto_backup": "maybe"})
        self.assertEqual((status, body.get("ok")), (400, False))
        self.assertEqual(db.get_setting("auto_update_check"), "0")
        self.assertEqual(db.get_setting("auto_backup"), "0")

    def test_summary_reports_backup_info(self):
        day = date.today().isoformat()
        summary = server.build_summary(day)
        self.assertEqual(summary["backup"],
                         {"auto": True, "lastTs": 0, "lastName": ""})
        res = db.auto_backup_if_due()
        self.assertNotIn("error", res)
        summary = server.build_summary(day)
        self.assertIs(summary["backup"]["auto"], True)
        self.assertGreater(summary["backup"]["lastTs"], 0)
        self.assertEqual(summary["backup"]["lastName"], res["name"])
        db.set_setting("auto_backup", "0")
        summary = server.build_summary(day)
        self.assertIs(summary["backup"]["auto"], False)


class StaticServingTests(unittest.TestCase):
    def test_static_files_work_when_stderr_is_none_like_windowed_build(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.daemon_threads = True
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        results = {}
        orig_stderr = sys.stderr
        try:
            sys.stderr = None
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            for path in ("/", "/app.js", "/styles.css"):
                conn.request("GET", path)
                resp = conn.getresponse()
                results[path] = (resp.status, resp.getheader("Content-Type") or "", resp.read())
            conn.close()
        finally:
            sys.stderr = orig_stderr
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)
        status, ctype, body = results["/"]
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"TimeArc", body)
        status, ctype, body = results["/app.js"]
        self.assertEqual(status, 200)
        self.assertIn("javascript", ctype)
        self.assertGreater(len(body), 1000)
        self.assertEqual(results["/styles.css"][0], 200)


if __name__ == "__main__":
    unittest.main()
