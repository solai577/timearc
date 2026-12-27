"""Tracker accounting, idle wrap, heartbeat and coverage tests."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import tracker  # noqa: E402


def _info(app, idle=0, site=None, title=None, skip=False, self_window=False):
    return {
        "skip": skip,
        "self": self_window,
        "app": app,
        "exe": app.lower() + ".exe",
        "title": title if title is not None else app,
        "site": site,
        "channel": "desktop",
        "idle": idle,
        "pid": 1,
    }


def _local_ts(year, month, day, hour=0, minute=0, second=0):
    return int(datetime(year, month, day, hour, minute, second).timestamp())


class SelfWindowTests(unittest.TestCase):
    def test_dashboard_app_window_is_excluded(self):
        self.assertTrue(tracker._is_self_window("chrome.exe", "TimeArc"))

    def test_route_title_is_excluded(self):
        self.assertTrue(tracker._is_self_window("chrome.exe", "Settings \u00b7 TimeArc"))
        self.assertTrue(tracker._is_self_window("msedge.exe", "Usage Limits - TimeArc"))

    def test_normal_browser_tab_is_not_excluded(self):
        self.assertFalse(tracker._is_self_window("chrome.exe", "TimeArc - Google Chrome"))
        self.assertFalse(tracker._is_self_window("msedge.exe", "TimeArc - Microsoft Edge"))

    def test_other_application_named_timearc_is_not_excluded(self):
        self.assertFalse(tracker._is_self_window("notepad.exe", "TimeArc"))


class IdleTickWrapTests(unittest.TestCase):
    def test_idle_handles_32bit_tick_wrap(self):
        # GetLastInputInfo stores a 32-bit tick count.  After 49.7 days of
        # uptime GetTickCount64() has wrapped past it; the delta must be
        # computed modulo 2**32, not as a raw subtraction.
        tick64 = (1 << 32) + 5_000
        dw_time = (1 << 32) - 1_000
        self.assertEqual(tracker._idle_ms_from_ticks(tick64, dw_time), 6_000)

    def test_idle_normal_delta(self):
        self.assertEqual(tracker._idle_ms_from_ticks(10_000, 2_000), 8_000)
        self.assertEqual(tracker._idle_ms_from_ticks(2_000, (1 << 32) - 500), 2_500)


class TrackerFixture:
    def setUp(self):
        self.orig_data_dir = db.DATA_DIR
        self.orig_db_path = db.DB_PATH
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-tracker-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        db.init_db()
        self.orig_now = tracker._now
        self.orig_probe = tracker.probe
        self.now = 1_800_000_000
        tracker._now = lambda: self.now
        self.current = None
        tracker.probe = lambda: self.current
        self.rec = tracker.Recorder()
        self.rec.refresh_config()

    def tearDown(self):
        tracker._now = self.orig_now
        tracker.probe = self.orig_probe
        db.DATA_DIR = self.orig_data_dir
        db.DB_PATH = self.orig_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def tick(self, when, info):
        self.now = when
        self.current = info
        self.rec.tick()

    def rows(self):
        with db.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM sessions WHERE source='tracker' ORDER BY start_ts, id")]

    def assert_accounting_invariants(self):
        rows = self.rows()
        for row in rows:
            self.assertEqual(row["end_ts"] - row["start_ts"], row["seconds"], row)
            self.assertEqual(row["day"], tracker._day_of(row["start_ts"]), row)
            self.assertGreater(row["seconds"], 0, row)
        for prev, cur in zip(rows, rows[1:]):
            self.assertLessEqual(prev["end_ts"], cur["start_ts"], (prev, cur))
        return rows


class TrackerAccountingTests(TrackerFixture, unittest.TestCase):
    def test_switch_attribution_has_no_overlap(self):
        t0 = 1_800_000_000
        for offset, app in [(0, "A"), (5, "B"), (10, "A"), (15, "A"),
                            (20, "B"), (25, "B")]:
            self.tick(t0 + offset, _info(app))
        rows = self.assert_accounting_invariants()
        self.assertEqual(
            [(r["app"], r["start_ts"] - t0, r["end_ts"] - t0, r["seconds"]) for r in rows],
            [("A", 0, 5, 5), ("B", 5, 10, 5), ("A", 10, 20, 10), ("B", 20, 25, 5)],
        )
        self.assertEqual(sum(r["seconds"] for r in rows), 25)

    def test_skipped_window_gap_is_excluded_and_not_merged(self):
        t0 = 1_800_000_000
        self.tick(t0, _info("A"))
        self.tick(t0 + 5, _info("A"))
        self.tick(t0 + 10, _info("Lock", skip=True))
        self.tick(t0 + 15, _info("A"))
        self.tick(t0 + 20, _info("A"))
        rows = self.assert_accounting_invariants()
        self.assertEqual(
            [(r["start_ts"] - t0, r["end_ts"] - t0, r["seconds"]) for r in rows],
            [(0, 10, 10), (15, 20, 5)],
        )
        self.assertEqual(sum(r["seconds"] for r in rows), 15)

    def test_idle_caps_session_and_return_starts_fresh(self):
        t0 = 1_800_000_000
        # Last input happens at t0+5; normal 5s idle samples continue until
        # the 120s threshold is reached at t0+125.
        self.tick(t0, _info("A"))
        self.tick(t0 + 5, _info("A"))
        for offset in range(10, 125, 5):
            self.tick(t0 + offset, _info("A", idle=offset - 5))
        self.tick(t0 + 125, _info("A", idle=120))
        self.assertEqual(db.get_meta("state"), "idle")
        self.tick(t0 + 130, _info("A", idle=1))
        self.tick(t0 + 135, _info("A", idle=1))
        rows = self.assert_accounting_invariants()
        self.assertEqual(
            [(r["start_ts"] - t0, r["end_ts"] - t0, r["seconds"]) for r in rows],
            [(0, 7, 7), (130, 135, 5)],
        )

    def test_midnight_splits_into_two_day_rows(self):
        t0 = _local_ts(2026, 12, 23, 23, 59, 50)
        midnight = _local_ts(2026, 12, 24, 0, 0, 0)
        self.tick(t0, _info("A"))
        self.tick(t0 + 5, _info("A"))
        self.tick(midnight + 2, _info("A"))
        self.tick(midnight + 7, _info("A"))
        rows = self.assert_accounting_invariants()
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            [(r["day"], r["start_ts"], r["end_ts"], r["seconds"]) for r in rows],
            [("2026-12-23", t0, midnight, 10),
             ("2026-12-24", midnight, midnight + 7, 7)],
        )

    def test_midnight_after_sleep_gap_does_not_carry(self):
        t0 = _local_ts(2026, 12, 23, 23, 59, 50)
        midnight = _local_ts(2026, 12, 24, 0, 0, 0)
        self.tick(t0, _info("A"))
        self.tick(midnight + 40, _info("A"))
        self.tick(midnight + 45, _info("A"))
        rows = self.assert_accounting_invariants()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["day"], "2026-12-24")
        self.assertEqual(rows[0]["start_ts"], midnight + 40)
        self.assertEqual(rows[0]["seconds"], 5)

    def test_sleep_gap_is_not_credited(self):
        t0 = 1_800_000_000
        self.tick(t0, _info("A"))
        self.tick(t0 + 5, _info("A"))
        self.tick(t0 + 100, _info("A"))
        self.tick(t0 + 105, _info("A"))
        rows = self.assert_accounting_invariants()
        self.assertEqual(
            [(r["start_ts"] - t0, r["end_ts"] - t0, r["seconds"]) for r in rows],
            [(0, 5, 5), (100, 105, 5)],
        )
        self.assertEqual(sum(r["seconds"] for r in rows), 10)

    def test_long_configured_sample_interval_does_not_reset(self):
        db.set_setting("sample_interval", "120")
        self.rec.refresh_config()
        t0 = 1_800_000_000
        self.tick(t0, _info("A"))
        self.tick(t0 + 120, _info("A"))
        self.tick(t0 + 240, _info("A"))
        rows = self.assert_accounting_invariants()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["seconds"], 240)

    def test_stop_closes_and_restart_does_not_merge_old_row(self):
        t0 = 1_800_000_000
        self.tick(t0, _info("A"))
        self.tick(t0 + 5, _info("A"))
        # Stopping monitoring closes at the stop time and ends the tracker
        # process; starting later is a brand-new recorder.
        self.rec.stop(t0 + 10)
        self.assertEqual(db.get_meta("state"), "stopped")
        self.assertEqual(db.get_meta("current_app"), "")
        restarted = tracker.Recorder()
        restarted.refresh_config()
        self.now = t0 + 20
        self.current = _info("A")
        restarted.tick()
        self.now = t0 + 25
        restarted.tick()
        rows = self.assert_accounting_invariants()
        self.assertEqual(
            [(r["start_ts"] - t0, r["end_ts"] - t0, r["seconds"]) for r in rows],
            [(0, 10, 10), (20, 25, 5)],
        )

    def test_stop_after_sleep_gap_closes_at_last_heartbeat(self):
        t0 = 1_800_000_000
        self.rec.run_id = db.start_tracker_run(os.getpid(), t0)
        self.tick(t0, _info("A"))
        self.tick(t0 + 5, _info("A"))
        self.rec.stop(t0 + 600)
        rows = self.assert_accounting_invariants()
        self.assertEqual(
            [(r["start_ts"] - t0, r["end_ts"] - t0, r["seconds"]) for r in rows],
            [(0, 5, 5)],
        )
        self.assertEqual(db.get_meta("state"), "stopped")
        # The run must end at the last heartbeat too; otherwise the sleep gap
        # would look like tracked coverage on the dashboard.
        runs = db.tracker_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["started_ts"], t0)
        self.assertEqual(runs[0]["ended_ts"], t0 + 5)
        self.assertIsNone(self.rec.run_id)

    def test_gap_rotates_tracker_coverage_runs(self):
        t0 = 1_800_000_000
        run_id = db.start_tracker_run(os.getpid(), t0)
        self.rec.run_id = run_id
        self.tick(t0, _info("A"))
        self.tick(t0 + 5, _info("A"))
        self.tick(t0 + 100, _info("A"))
        self.tick(t0 + 105, _info("A"))
        runs = db.tracker_runs()
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[0]["started_ts"], t0)
        self.assertEqual(runs[0]["last_seen_ts"], t0 + 5)
        self.assertEqual(runs[0]["ended_ts"], t0 + 5)
        self.assertEqual(runs[1]["started_ts"], t0 + 100)
        self.assertEqual(runs[1]["last_seen_ts"], t0 + 105)
        self.assertIsNone(runs[1]["ended_ts"])


class TrackerLoopTests(unittest.TestCase):
    def test_loop_refreshes_config_every_tick_and_survives_errors(self):
        # Settings must be re-read on every tick, not only every 10 s, so
        # pause/resume takes effect on the next sample; a tick error must not
        # stop the sampler.
        calls = []

        class FakeRecorder:
            def __init__(self):
                self.config = {"interval": 5}
                self.n = 0

            def refresh_config(self):
                self.n += 1
                calls.append(("refresh", self.n))
                if self.n == 2:
                    self.config = {"interval": 7}

            def tick(self):
                calls.append(("tick", self.n))
                if self.n == 2:
                    raise RuntimeError("boom")

        class StopLoop(Exception):
            pass

        sleeps = []

        def fake_sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) >= 3:
                raise StopLoop()

        saved = []
        orig_set_meta = tracker.db.set_meta
        tracker.db.set_meta = lambda key, value: saved.append((key, value))
        try:
            with self.assertRaises(StopLoop):
                tracker._loop(FakeRecorder(), sleep=fake_sleep)
        finally:
            tracker.db.set_meta = orig_set_meta

        self.assertEqual(
            calls,
            [("refresh", 1), ("tick", 1), ("refresh", 2), ("tick", 2),
             ("refresh", 3), ("tick", 3)],
        )
        self.assertEqual(sleeps, [5, 7, 7])
        self.assertTrue(any(k == "last_error" and "RuntimeError: boom" in v for k, v in saved))

    def test_loop_stops_gracefully_during_wait_and_stops_when_disabled(self):
        import threading

        class FakeRecorder:
            def __init__(self, enabled=True):
                self.config = {"interval": 0.02, "enabled": enabled}
                self.ticks = 0
                self.stopped = False

            def refresh_config(self):
                pass

            def tick(self):
                self.ticks += 1

            def stop(self):
                self.stopped = True

        for disabled in (False, True):
            rec = FakeRecorder(enabled=not disabled)
            requested = {"stop": False}
            if not disabled:
                timer = threading.Timer(0.05, lambda: requested.__setitem__("stop", True))
                timer.start()
                try:
                    result = tracker._loop(
                        rec, sleep=time.sleep, should_stop=lambda: requested["stop"]
                    )
                finally:
                    timer.cancel()
            else:
                result = tracker._loop(rec, sleep=time.sleep, should_stop=lambda: False)
            self.assertTrue(result)
            self.assertTrue(rec.stopped)
            if disabled:
                self.assertEqual(rec.ticks, 0)
            else:
                self.assertGreaterEqual(rec.ticks, 1)


class TrackerRunCleanupTests(TrackerFixture, unittest.TestCase):
    def test_start_tracker_run_removes_stale_zero_span_rows(self):
        t0 = 1_800_000_000
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO sessions(day,app,exe,site,title,category,channel,"
                "start_ts,end_ts,seconds,source) VALUES"
                "('2026-12-24','A','a.exe',NULL,'A','Other','desktop',?,?,0,'tracker')",
                (t0, t0),
            )
            conn.execute(
                "INSERT INTO sessions(day,app,exe,site,title,category,channel,"
                "start_ts,end_ts,seconds,source) VALUES"
                "('2026-12-24','B','b.exe',NULL,'B','Other','desktop',?,?,5,'tracker')",
                (t0, t0 + 5),
            )
            conn.execute(
                "INSERT INTO sessions(day,app,exe,site,title,category,channel,"
                "start_ts,end_ts,seconds,source) VALUES"
                "('2026-12-24','Demo','demo.exe',NULL,'Demo','Other','desktop',?,?,0,'demo')",
                (t0, t0),
            )
        db.start_tracker_run(os.getpid(), t0 + 10)
        with db.connect() as conn:
            rows = [
                (r["app"], r["seconds"], r["source"])
                for r in conn.execute("SELECT app, seconds, source FROM sessions ORDER BY start_ts, id")
            ]
        self.assertEqual(rows, [("B", 5, "tracker"), ("Demo", 0, "demo")])


class TrackerStatusTests(TrackerFixture, unittest.TestCase):
    def test_online_uses_configured_sample_interval_and_pid(self):
        now = 1_800_000_000
        self.now = now
        db.set_meta("last_sample", str(now - 45))
        db.set_meta("tracker_pid", str(os.getpid()))
        db.set_meta("state", "idle")
        db.set_setting("sample_interval", "60")
        self.assertTrue(tracker.status()["online"])
        db.set_setting("sample_interval", "5")
        self.assertFalse(tracker.status()["online"])
        db.set_setting("sample_interval", "60")
        db.set_meta("tracker_pid", "99999999")
        status = tracker.status()
        self.assertFalse(status["online"])
        self.assertEqual(status["state"], "offline")

        # Stopping monitoring makes the effective state "stopped" at once,
        # even if a stale tracker pid/heartbeat is still present.
        db.set_setting("collect_enabled", "0")
        db.set_meta("tracker_pid", str(os.getpid()))
        db.set_meta("last_sample", str(now))
        status = tracker.status()
        self.assertFalse(status["online"])
        self.assertEqual(status["state"], "stopped")
        self.assertFalse(status["enabled"])

        # A freshly spawned tracker has a live pid + state "starting" and no
        # heartbeat yet; it is not online and not reported as offline.
        db.set_setting("collect_enabled", "1")
        db.set_meta("state", "starting")
        db.set_meta("last_sample", "0")
        status = tracker.status()
        self.assertFalse(status["online"])
        self.assertEqual(status["state"], "starting")
        self.assertTrue(status["alive"])


if __name__ == "__main__":
    unittest.main()
