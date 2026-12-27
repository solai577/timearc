"""Updater: version math, feed validation, hash-verified downloads, apply script."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import updater  # noqa: E402

FEED_ENV = "TIMearc_UPDATE_FEED_URL"


class FakeFeed:
    def __init__(self):
        self.hits = 0
        self.feed_status = 200
        self.raw = None
        self.payload = None
        self.installer = b"MZfake-installer-1.4.1"
        self.sums = ""
        self.file_requests = []


class FeedHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, status, body, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        feed = self.server.feed
        if self.path == "/releases/latest":
            feed.hits += 1
            if feed.feed_status != 200:
                self._send(feed.feed_status, b'{"message":"boom"}', "application/json")
                return
            if feed.raw is not None:
                self._send(200, feed.raw, "application/json")
                return
            self._send(200, json.dumps(feed.payload).encode("utf-8"), "application/json")
            return
        feed.file_requests.append(self.path)
        if self.path == "/download/TimeArcSetup-1.4.1.exe":
            self._send(200, feed.installer, "application/octet-stream")
        elif self.path == "/download/SHA256SUMS.txt":
            self._send(200, feed.sums.encode("utf-8"), "text/plain")
        else:
            self._send(404, b"{}", "application/json")


class UpdaterFixture(unittest.TestCase):
    def setUp(self):
        self.orig_data_dir = db.DATA_DIR
        self.orig_db_path = db.DB_PATH
        self.orig_env = os.environ.get(FEED_ENV)
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-upd-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        db.init_db()
        self.feed = FakeFeed()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), FeedHandler)
        self.httpd.daemon_threads = True
        self.httpd.feed = self.feed
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        os.environ[FEED_ENV] = f"{self.base}/releases/latest"
        updater._INSTALLING = False
        self.set_good_release()

    def tearDown(self):
        updater._INSTALLING = False
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        if self.orig_env is None:
            os.environ.pop(FEED_ENV, None)
        else:
            os.environ[FEED_ENV] = self.orig_env
        db.DATA_DIR = self.orig_data_dir
        db.DB_PATH = self.orig_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    @property
    def feed_hits(self) -> int:
        return self.feed.hits

    def set_good_release(self):
        sums = f"{hashlib.sha256(self.feed.installer).hexdigest()}  TimeArcSetup-1.4.1.exe\n"
        self.feed.sums = sums
        self.feed.raw = None
        self.feed.payload = {
            "tag_name": "v1.4.1",
            "html_url": "https://github.com/solai577/timearc/releases/tag/v1.4.1",
            "body": "Test release for updater E2E",
            "assets": [
                {"name": "TimeArcSetup-1.4.1.exe", "size": len(self.feed.installer),
                 "browser_download_url": f"{self.base}/download/TimeArcSetup-1.4.1.exe"},
                {"name": "SHA256SUMS.txt", "size": len(sums),
                 "browser_download_url": f"{self.base}/download/SHA256SUMS.txt"},
            ],
        }


class VersionHelperTests(unittest.TestCase):
    def test_version_helpers(self):
        self.assertEqual(updater.parse_version("v1.4.1"), (1, 4, 1))
        self.assertEqual(updater.parse_version("1.4.0"), (1, 4, 0))
        for bad in ("latest", "v1.4", "v1.4.1-beta", "v1.4.1.2", ""):
            self.assertIsNone(updater.parse_version(bad))
        self.assertTrue(updater.is_newer("1.4.1", "1.4.0"))
        self.assertFalse(updater.is_newer("1.4.0", "1.4.0"))
        self.assertFalse(updater.is_newer("1.3.9", "1.4.0"))
        self.assertFalse(updater.is_newer("nightly", "1.4.0"))

    def test_constants(self):
        self.assertEqual(updater.REPO, "solai577/timearc")
        self.assertEqual(updater.DEFAULT_FEED_URL,
                         "https://api.github.com/repos/solai577/timearc/releases/latest")
        self.assertEqual(updater.RELEASES_URL, "https://github.com/solai577/timearc/releases")
        self.assertEqual(updater.MAX_INSTALLER_BYTES, 100 * 1024 * 1024)
        self.assertEqual(updater.CHECK_INTERVAL_SECONDS, 24 * 3600)

    def test_feed_url_rules(self):
        old = os.environ.get(FEED_ENV)
        try:
            os.environ.pop(FEED_ENV, None)
            self.assertEqual(updater.feed_url(), updater.DEFAULT_FEED_URL)
            os.environ[FEED_ENV] = " https://example.test/releases/latest "
            self.assertEqual(updater.feed_url(), "https://example.test/releases/latest")
            for ok in ("http://127.0.0.1:9999/releases/latest",
                       "http://localhost:9999/releases/latest"):
                os.environ[FEED_ENV] = ok
                self.assertEqual(updater.feed_url(), ok)
            for bad in ("http://evil.example/releases/latest",
                        "http://localhost.evil.example/releases/latest",
                        "ftp://127.0.0.1/releases/latest",
                        "not a url"):
                os.environ[FEED_ENV] = bad
                with self.assertRaises(ValueError):
                    updater.feed_url()
        finally:
            if old is None:
                os.environ.pop(FEED_ENV, None)
            else:
                os.environ[FEED_ENV] = old

    def test_allowed_asset_url_rules(self):
        old = os.environ.get(FEED_ENV)
        try:
            os.environ.pop(FEED_ENV, None)
            for ok in ("https://github.com/solai577/timearc/releases/download/v1.4.1/TimeArcSetup-1.4.1.exe",
                       "https://objects.githubusercontent.com/abc",
                       "https://api.github.com/repos/solai577/timearc/releases/assets/1"):
                self.assertTrue(updater._allowed_asset_url(ok), ok)
            for bad in ("http://github.com/x.exe", "https://evil.example/x.exe",
                        "javascript:alert(1)", "http://evil.example/x.exe", "", None):
                self.assertFalse(updater._allowed_asset_url(bad), bad)
            os.environ[FEED_ENV] = "http://127.0.0.1:9999/releases/latest"
            self.assertTrue(updater._allowed_asset_url("http://127.0.0.1:9999/download/x.exe"))
            self.assertFalse(updater._allowed_asset_url("http://127.0.0.1:9998/download/x.exe"))
            self.assertFalse(updater._allowed_asset_url("https://evil.example/x.exe"))
        finally:
            if old is None:
                os.environ.pop(FEED_ENV, None)
            else:
                os.environ[FEED_ENV] = old

    def test_build_apply_script_validation(self):
        exe = r"C:\Program Files\TimeArc\TimeArc.exe"
        with self.assertRaises(ValueError):
            updater.build_apply_script("1.4", "TimeArcSetup-1.4.exe", exe)
        with self.assertRaises(ValueError):
            updater.build_apply_script("v1.4.1", "TimeArcSetup-1.4.1.exe", exe)
        with self.assertRaises(ValueError):
            updater.build_apply_script("1.4.1", "Other.exe", exe)
        for bad in ('C:\\x"y\\TimeArc.exe', "C:\\x%TEMP%\\TimeArc.exe",
                    "C:\\x\\TimeArc.exe\nwhoami", "C:\\x\\TimeArc.exe\r"):
            with self.assertRaises(ValueError):
                updater.build_apply_script("1.4.1", "TimeArcSetup-1.4.1.exe", bad)


class CheckForUpdateTests(UpdaterFixture):
    def test_check_newer_release_stores_state(self):
        state = updater.check_for_update(force=True, now=1_800_000_000)
        self.assertEqual((state["latest"], state["available"], state["can_install"]),
                         ("1.4.1", True, True))
        self.assertEqual(state["checked_ts"], 1_800_000_000)
        self.assertEqual(state["error"], "")
        self.assertEqual(state["current"], "1.4.0")
        self.assertEqual(state["release_url"],
                         "https://github.com/solai577/timearc/releases/tag/v1.4.1")
        self.assertEqual(state["notes"], "Test release for updater E2E")
        self.assertFalse(state["installing"])
        self.assertEqual(self.feed_hits, 1)

    def test_check_auto_gate_and_toggle(self):
        updater.check_for_update(now=1_800_000_000)
        updater.check_for_update(now=1_800_003_600)           # gate: same 24h window
        self.assertEqual(self.feed_hits, 1)
        updater.check_for_update(force=True, now=1_800_003_600)
        self.assertEqual(self.feed_hits, 2)
        db.set_setting("auto_update_check", "0")
        updater.check_for_update(force=False, now=1_800_100_000)
        self.assertEqual(self.feed_hits, 2)
        self.assertFalse(updater.get_state()["auto"])
        updater.check_for_update(force=True, now=1_800_100_000)
        self.assertEqual(self.feed_hits, 3)

    def test_check_clock_backwards_does_not_refetch(self):
        updater.check_for_update(now=1_800_000_000)
        updater.check_for_update(now=1_800_000_000 - 7_200)
        self.assertEqual(self.feed_hits, 1)

    def test_check_missing_assets_disables_install(self):
        self.feed.payload["assets"] = [self.feed.payload["assets"][0]]
        state = updater.check_for_update(force=True, now=1_800_000_000)
        self.assertTrue(state["available"])
        self.assertFalse(state["can_install"])
        res = updater.prepare_install()
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], 400)
        self.assertEqual(res["error"], "This update cannot be installed automatically")

    def test_check_rejects_unsafe_asset_urls(self):
        for bad in ("http://evil.example/x.exe", "javascript:alert(1)",
                    "https://evil.example/TimeArcSetup-1.4.1.exe"):
            self.feed.payload["assets"][0]["browser_download_url"] = bad
            state = updater.check_for_update(force=True, now=1_800_000_000)
            self.assertTrue(state["available"], bad)
            self.assertFalse(state["can_install"], bad)
            stored = json.loads(db.get_meta("update_assets"))
            self.assertIsNone(stored["installer"], bad)
            self.assertIsNotNone(stored["sha256"], bad)
            res = updater.prepare_install()
            self.assertEqual(res["status"], 400, bad)

    def test_check_bad_tag_and_malformed_json_set_error_without_raising(self):
        self.feed.payload["tag_name"] = "nightly"
        state = updater.check_for_update(force=True, now=1_800_000_000)
        self.assertEqual(state["latest"], "")
        self.assertFalse(state["available"])
        self.assertIn("version", state["error"].lower())
        self.assertEqual(state["checked_ts"], 1_800_000_000)
        self.feed.raw = b"{not json"
        state = updater.check_for_update(force=True, now=1_800_000_500)
        self.assertTrue(state["error"])
        self.assertFalse(state["available"])
        self.assertEqual(self.feed_hits, 2)

    def test_check_error_keeps_last_good(self):
        good = updater.check_for_update(force=True, now=1_800_000_000)
        self.assertEqual(good["latest"], "1.4.1")
        self.feed.feed_status = 500
        state = updater.check_for_update(force=True, now=1_800_100_000)
        self.assertTrue(state["error"])
        self.assertEqual(state["latest"], "1.4.1")
        self.assertEqual(state["release_url"], good["release_url"])
        self.assertEqual(state["notes"], "Test release for updater E2E")
        self.assertEqual(state["checked_ts"], 1_800_100_000)
        self.assertTrue(state["available"])

    def test_check_disallowed_feed_scheme_sets_error(self):
        os.environ[FEED_ENV] = "http://evil.example/releases/latest"
        state = updater.check_for_update(force=True, now=1_800_000_000)
        self.assertTrue(state["error"])
        self.assertIn("https", state["error"].lower())
        self.assertEqual(self.feed_hits, 0)


class InstallTests(UpdaterFixture):
    def test_prepare_install_missing_hash_refuses(self):
        self.feed.payload["assets"] = [self.feed.payload["assets"][0]]
        updater.check_for_update(force=True, now=1_800_000_000)
        res = updater.prepare_install()
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], 400)

    def test_prepare_install_hash_mismatch_deletes_file(self):
        self.feed.sums = "0" * 64 + "  TimeArcSetup-1.4.1.exe\n"
        updater.check_for_update(force=True, now=1_800_000_000)
        res = updater.prepare_install()
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], 502)
        self.assertEqual(res["error"], "The update file failed verification")
        updates = os.path.join(self.temp_dir, "updates")
        if os.path.isdir(updates):
            left = os.listdir(updates)
            self.assertFalse([f for f in left if f.endswith((".exe", ".cmd"))], left)
        self.assertFalse(updater.get_state()["installing"])

    def test_prepare_install_missing_sums_entry_refuses(self):
        self.feed.sums = "0" * 64 + "  SomethingElse.exe\n"
        updater.check_for_update(force=True, now=1_800_000_000)
        res = updater.prepare_install()
        self.assertEqual((res["ok"], res["status"]), (False, 502))

    def test_begin_install_spawns_helper_and_quits(self):
        updater.check_for_update(force=True, now=1_800_000_000)
        spawned = []
        done = threading.Event()
        res = updater.begin_install(done.set, spawn=spawned.append, wait_seconds=0.05)
        self.assertEqual(res, {"ok": True, "installing": True, "version": "1.4.1"})
        self.assertTrue(done.wait(3))
        self.assertEqual(len(spawned), 1)
        script = spawned[0]
        self.assertTrue(os.path.isfile(script))
        self.assertEqual(os.path.basename(script), "apply-update-1.4.1.cmd")
        with open(script, encoding="ascii") as fh:
            content = fh.read()
        self.assertIn("TimeArcSetup-1.4.1.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART",
                      content)
        self.assertIn("apply-1.4.1.log", content)
        installed = os.path.join(self.temp_dir, "updates", "TimeArcSetup-1.4.1.exe")
        self.assertTrue(os.path.isfile(installed))
        with open(installed, "rb") as fh:
            data = fh.read()
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         hashlib.sha256(self.feed.installer).hexdigest())
        self.assertTrue(updater.get_state()["installing"])
        self.assertFalse(updater.get_state()["can_install"])

    def test_begin_install_without_update_returns_409(self):
        res = updater.begin_install(lambda: None)
        self.assertEqual((res["ok"], res["status"], res["error"]),
                         (False, 409, "No update available"))


def _csc_path() -> str | None:
    root = os.environ.get("SystemRoot", r"C:\Windows")
    for rel in (r"Microsoft.NET\Framework64\v4.0.30319\csc.exe",
                r"Microsoft.NET\Framework\v4.0.30319\csc.exe"):
        candidate = os.path.join(root, rel)
        if os.path.isfile(candidate):
            return candidate
    return None


class ApplyScriptTests(unittest.TestCase):
    def _compile(self, work: str, name: str, source: str) -> str:
        # System tools reject the installer's flags (hostname.exe returns 1,
        # where.exe returns 2 on Windows 11), so compile tiny fake programs.
        # The relaunch target is an .exe like the real TimeArc.exe: `start` on
        # a .cmd opens a persistent `cmd /K` window and holds the test pipes.
        csc = _csc_path()
        if csc is None:
            self.skipTest("csc.exe not available")
        src = os.path.join(work, name + ".cs")
        with open(src, "w", encoding="ascii") as fh:
            fh.write(source)
        exe = os.path.join(work, name + ".exe")
        res = subprocess.run([csc, "/nologo", "/target:exe", "/out:" + exe, src],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return exe

    def _make_fake_exe(self, work: str, exit_code: int) -> str:
        return self._compile(work, "TimeArcSetup-9.9.9",
                             "class P { static int Main(string[] args) { return %d; } }\n"
                             % exit_code)

    def _prep(self, exit_code: int):
        work = tempfile.mkdtemp(prefix="timearc-apply-")
        self.addCleanup(shutil.rmtree, work, True)
        self._make_fake_exe(work, exit_code)
        relaunch = self._compile(
            work, "relaunch",
            "class R { static int Main(string[] args) { "
            'System.IO.File.WriteAllText(System.IO.Path.Combine('
            "System.IO.Path.GetDirectoryName(typeof(R).Assembly.Location), "
            '"relaunched.txt"), string.Join(" ", args)); return 0; } }\n')
        script = os.path.join(work, "apply-update-9.9.9.cmd")
        text = updater.build_apply_script("9.9.9", "TimeArcSetup-9.9.9.exe", relaunch,
                                          wait_seconds=2)
        with open(script, "w", encoding="ascii", newline="\r\n") as fh:
            fh.write(text)
        return work, script

    @unittest.skipUnless(os.name == "nt", "Windows batch helper")
    def test_apply_script_runs_fake_installer(self):
        work, script = self._prep(0)
        subprocess.run(["cmd.exe", "/c", script], cwd=work, timeout=40,
                       capture_output=True, text=True)
        with open(os.path.join(work, "apply-9.9.9.log"), encoding="ascii",
                  errors="replace") as fh:
            log_text = fh.read()
        self.assertIn("installer exit=0", log_text)
        self.assertIn("done", log_text)
        marker = os.path.join(work, "relaunched.txt")
        deadline = time.time() + 10
        while time.time() < deadline and not os.path.exists(marker):
            time.sleep(0.1)
        self.assertTrue(os.path.exists(marker))
        deadline = time.time() + 10
        while time.time() < deadline and os.path.exists(script):
            time.sleep(0.1)
        self.assertFalse(os.path.exists(script))

    @unittest.skipUnless(os.name == "nt", "Windows batch helper")
    def test_apply_script_failed_installer_does_not_relaunch(self):
        work, script = self._prep(1)
        subprocess.run(["cmd.exe", "/c", script], cwd=work, timeout=40,
                       capture_output=True, text=True)
        with open(os.path.join(work, "apply-9.9.9.log"), encoding="ascii",
                  errors="replace") as fh:
            log_text = fh.read()
        self.assertNotIn("installer exit=0", log_text)
        self.assertRegex(log_text, r"installer exit=1\b")
        self.assertIn("done", log_text)
        time.sleep(1.0)
        self.assertFalse(os.path.exists(os.path.join(work, "relaunched.txt")))
        deadline = time.time() + 10
        while time.time() < deadline and os.path.exists(script):
            time.sleep(0.1)
        self.assertFalse(os.path.exists(script))


class DefaultSpawnTests(unittest.TestCase):
    """The real windowed supervisor has no console; its helper must still run.

    Regression: DETACHED_PROCESS + CREATE_NO_WINDOW let cmd.exe start but hang
    at the first external command when spawned from a GUI-subsystem process
    (pythonw / PyInstaller console=False), so Install update downloaded the
    files and quit without ever running the installer.
    """

    HELPER = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
import updater
work, script = sys.argv[2], sys.argv[3]
status = {"state": "running"}
try:
    updater._default_spawn(script)
except Exception as exc:
    status = {"state": "exception", "error": repr(exc)}
else:
    log = os.path.join(work, "spawn.log")
    deadline = time.time() + 8
    while time.time() < deadline:
        try:
            with open(log, encoding="ascii", errors="replace") as fh:
                text = fh.read()
        except OSError:
            text = ""
        if "done" in text:
            status = {"state": "done", "log": text}
            break
        time.sleep(0.05)
    else:
        status = {"state": "timeout"}
        try:
            with open(log, encoding="ascii", errors="replace") as fh:
                status["log"] = fh.read()
        except OSError:
            status["log"] = ""
with open(os.path.join(work, "result.json"), "w", encoding="utf-8") as fh:
    json.dump(status, fh)
'''

    @staticmethod
    def _cleanup_stuck(work: str) -> None:
        # Only helpers started from this test's unique temp folder.
        command = (
            "Get-CimInstance Win32_Process -Filter \"Name='cmd.exe'\" | "
            "Where-Object { $_.CommandLine -like ('*' + $env:TIMearc_TEST_SPAWN_DIR + '*') } | "
            "ForEach-Object { taskkill /PID $_.ProcessId /T /F 2>$null | Out-Null }"
        )
        env = dict(os.environ)
        env["TIMearc_TEST_SPAWN_DIR"] = work
        try:
            subprocess.run(["powershell", "-NoProfile", "-Command", command], env=env,
                           capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass

    @unittest.skipUnless(os.name == "nt", "Windows update helper spawn")
    def test_default_spawn_runs_batch_from_windowed_process(self):
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if not os.path.isfile(pythonw):
            self.skipTest("pythonw.exe is not next to " + sys.executable)
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        work = tempfile.mkdtemp(prefix="timearc-spawn-")
        self.addCleanup(shutil.rmtree, work, True)
        script = os.path.join(work, "helper-script.cmd")
        lines = [
            "@echo off",
            "setlocal EnableExtensions",
            'cd /d "%~dp0"',
            'set "LOG=%~dp0spawn.log"',
            ">>%LOG% echo start",
            'tasklist /FI "IMAGENAME eq TimeArc_NoSuchProcess_12345.exe" 2>nul | '
            'find /I "TimeArc_NoSuchProcess_12345.exe" >nul',
            "if errorlevel 1 goto waitdone",
            ">>%LOG% echo unexpected-match",
            "goto :eof",
            ":waitdone",
            "cmd /c exit 0",
            "if errorlevel 1 goto :eof",
            ">>%LOG% echo external-ok",
            ">>%LOG% echo done",
            "",
        ]
        with open(script, "w", encoding="ascii", newline="\r\n") as fh:
            fh.write("\n".join(lines))
        helper = os.path.join(work, "helper.py")
        with open(helper, "w", encoding="utf-8") as fh:
            fh.write(self.HELPER)
        helper_proc = subprocess.Popen(
            [pythonw, helper, repo, work, script], cwd=work,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        result_path = os.path.join(work, "result.json")
        deadline = time.time() + 20
        while time.time() < deadline and not os.path.exists(result_path):
            if helper_proc.poll() is not None:
                break
            time.sleep(0.05)
        if helper_proc.poll() is None:
            helper_proc.kill()
            helper_proc.wait(timeout=5)
        if not os.path.exists(result_path):
            self._cleanup_stuck(work)
            self.fail("windowed helper produced no result (exit %s)" % helper_proc.returncode)
        with open(result_path, encoding="utf-8") as fh:
            result = json.load(fh)
        if result.get("state") != "done":
            self._cleanup_stuck(work)
        self.assertEqual(result.get("state"), "done", result)
        with open(os.path.join(work, "spawn.log"), encoding="ascii", errors="replace") as fh:
            log_text = fh.read()
        self.assertIn("start", log_text)
        self.assertIn("external-ok", log_text)
        self.assertIn("done", log_text)


if __name__ == "__main__":
    unittest.main()
