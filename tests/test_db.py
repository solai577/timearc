"""Database safety helpers."""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.original_data_dir = db.DATA_DIR
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-test-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        db.init_db()
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO sessions(day, app, category, channel, start_ts, end_ts, seconds)"
                " VALUES('2026-11-01', 'Notepad', 'Other', 'desktop', 1, 61, 60)"
            )

    def tearDown(self):
        db.DATA_DIR = self.original_data_dir
        db.DB_PATH = self.original_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_backup_copies_rows_and_metadata(self):
        result = db.backup_database()

        self.assertTrue(os.path.exists(result["path"]))
        self.assertEqual(result["name"], os.path.basename(result["path"]))
        self.assertGreater(result["size"], 0)
        with sqlite3.connect(result["path"]) as conn:
            count = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        self.assertEqual(count, 1)

    def test_backup_does_not_overwrite_previous_copy(self):
        first = db.backup_database()
        second = db.backup_database()
        self.assertNotEqual(first["path"], second["path"])
        self.assertTrue(os.path.exists(first["path"]))
        self.assertTrue(os.path.exists(second["path"]))


class AutoBackupTests(unittest.TestCase):
    def setUp(self):
        self.original_data_dir = db.DATA_DIR
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-autobak-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        db.init_db()
        self.backups = os.path.join(self.temp_dir, "backups")

    def tearDown(self):
        db.DATA_DIR = self.original_data_dir
        db.DB_PATH = self.original_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _auto_files(self):
        return sorted(f for f in os.listdir(self.backups)
                      if db.AUTO_BACKUP_RE.match(f))

    def test_auto_backup_creates_once_per_local_day(self):
        day1 = datetime(2026, 12, 25, 10, 0, 0).timestamp()
        first = db.auto_backup_if_due(now=day1)
        self.assertTrue(first["name"].startswith("auto-usage-"))
        self.assertTrue(os.path.isfile(first["path"]))
        self.assertEqual(first["pruned"], 0)
        self.assertEqual(db.get_meta("last_auto_backup_date"), "2026-12-25")
        self.assertEqual(db.get_meta("last_auto_backup_ts"), str(int(day1)))
        self.assertEqual(db.get_meta("last_auto_backup_name"), first["name"])
        self.assertIsNone(db.auto_backup_if_due(now=day1 + 3600))
        self.assertEqual(len(os.listdir(self.backups)), 1)
        nextday = db.auto_backup_if_due(now=day1 + 86400)
        self.assertTrue(nextday and os.path.isfile(nextday["path"]))
        self.assertEqual(len(os.listdir(self.backups)), 2)

    def test_auto_backup_respects_toggle(self):
        db.set_setting("auto_backup", "0")
        day1 = datetime(2026, 12, 25, 10, 0, 0).timestamp()
        self.assertIsNone(db.auto_backup_if_due(now=day1))
        self.assertFalse(os.path.exists(self.backups))

    def test_auto_backup_clock_backwards_does_not_repeat(self):
        day1 = datetime(2026, 12, 25, 10, 0, 0).timestamp()
        first = db.auto_backup_if_due(now=day1)
        self.assertIsNotNone(first)
        self.assertIsNone(db.auto_backup_if_due(now=day1 - 3600))
        # Even if the stored date no longer matches (e.g. clock jumped a day
        # back and forward again), the 20 h timestamp guard holds.
        db.set_meta("last_auto_backup_date", "2026-12-24")
        self.assertIsNone(db.auto_backup_if_due(now=day1 - 7200))
        self.assertEqual(len(self._auto_files()), 1)

    def test_auto_backup_prunes_only_auto_backups_to_14(self):
        os.makedirs(self.backups)
        for i in range(16):
            open(os.path.join(self.backups,
                              f"auto-usage-20260101-0000{i:02d}.db"), "wb").write(b"x")
        for name in ("usage-20260101-000000.db", "usage-20261224-101010.db"):
            open(os.path.join(self.backups, name), "wb").write(b"manual")
        open(os.path.join(self.backups, "notes.txt"), "w").write("keep me")
        day1 = datetime(2026, 12, 25, 10, 0, 0).timestamp()
        result = db.auto_backup_if_due(now=day1)
        self.assertIn("path", result)
        self.assertEqual(result["pruned"], 3)
        auto = self._auto_files()
        self.assertEqual(len(auto), 14)
        self.assertIn(result["name"], auto)
        self.assertNotIn("auto-usage-20260101-000000.db", auto)
        self.assertNotIn("auto-usage-20260101-000001.db", auto)
        self.assertNotIn("auto-usage-20260101-000002.db", auto)
        self.assertIn("auto-usage-20260101-000003.db", auto)
        self.assertTrue(os.path.isfile(os.path.join(self.backups, "usage-20260101-000000.db")))
        self.assertTrue(os.path.isfile(os.path.join(self.backups, "usage-20261224-101010.db")))
        self.assertTrue(os.path.isfile(os.path.join(self.backups, "notes.txt")))

    def test_auto_backup_failure_returns_error_without_raising(self):
        open(self.backups, "w").write("not a directory")
        day1 = datetime(2026, 12, 25, 10, 0, 0).timestamp()
        result = db.auto_backup_if_due(now=day1)
        self.assertIn("error", result)
        self.assertTrue(result["error"])
        self.assertEqual(db.get_meta("last_auto_backup_date"), "")
        self.assertEqual(db.get_meta("last_auto_backup_ts"), "")
        os.remove(self.backups)
        os.makedirs(self.backups)
        retry = db.auto_backup_if_due(now=day1)
        self.assertIn("path", retry)

    def test_manual_backup_uses_usage_prefix(self):
        result = db.backup_database()
        self.assertTrue(result["name"].startswith("usage-"))
        self.assertEqual(db.AUTO_BACKUP_KEEP, 14)


class SampleDayTests(unittest.TestCase):
    def setUp(self):
        self.original_data_dir = db.DATA_DIR
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-demo-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        db.init_db()

    def tearDown(self):
        db.DATA_DIR = self.original_data_dir
        db.DB_PATH = self.original_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_fresh_database_has_no_sessions(self):
        self.assertEqual(db.count_demo(), 0)
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) c FROM sessions").fetchone()["c"], 0)

    def test_seed_demo_always_adds_five_within_past(self):
        afternoon = datetime(2026, 12, 25, 14, 0, 0).timestamp()
        res = db.seed_demo(now=afternoon)
        self.assertEqual(res, {"added": 5, "day": "2026-12-25"})
        with db.connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM sessions WHERE source='demo' ORDER BY start_ts")]
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r["day"] == "2026-12-25" and r["end_ts"] <= afternoon for r in rows))
        self.assertTrue(all(a["end_ts"] <= b["start_ts"] for a, b in zip(rows, rows[1:])))
        self.assertEqual([r["seconds"] for r in rows],
                         [54 * 60, 31 * 60, 25 * 60, 18 * 60, 12 * 60])
        self.assertEqual([b["start_ts"] - a["end_ts"] for a, b in zip(rows, rows[1:])],
                         [600, 5400, 720, 480])
        self.assertEqual(db.DEMO_SPAN_SECONDS, 15600)
        self.assertEqual(db.seed_demo(now=afternoon), {"added": 0, "day": "2026-12-25"})
        self.assertEqual(db.count_demo(), 5)
        self.assertEqual(db.clear_demo(), 5)
        self.assertEqual(db.count_demo(), 0)

    def test_seed_demo_before_dawn_uses_yesterday(self):
        now = datetime(2026, 12, 25, 0, 30, 0).timestamp()
        res = db.seed_demo(now=now)
        self.assertEqual(res, {"added": 5, "day": "2026-12-24"})
        with db.connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM sessions WHERE source='demo' ORDER BY start_ts")]
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r["day"] == "2026-12-24" and r["end_ts"] <= now for r in rows))
        self.assertEqual(len({r["day"] for r in rows}), 1)
        yesterday0 = int(datetime(2026, 12, 24, 0, 0, 0).timestamp())
        self.assertTrue(all(r["start_ts"] >= yesterday0 for r in rows))

    def test_after_1452_still_adds_five(self):
        now = datetime(2026, 12, 25, 15, 30, 0).timestamp()
        res = db.seed_demo(now=now)
        self.assertEqual(res, {"added": 5, "day": "2026-12-25"})
        with db.connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM sessions WHERE source='demo'")]
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r["end_ts"] <= now for r in rows))


class SettingsDefaultsTests(unittest.TestCase):
    def setUp(self):
        self.original_data_dir = db.DATA_DIR
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-test-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        db.init_db()

    def tearDown(self):
        db.DATA_DIR = self.original_data_dir
        db.DB_PATH = self.original_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_new_settings_default_on(self):
        self.assertEqual(db.get_setting("auto_backup"), "1")
        self.assertEqual(db.get_setting("auto_update_check"), "1")


class ResetTrackerRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.original_data_dir = db.DATA_DIR
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-test-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        with sqlite3.connect(db.DB_PATH) as conn:
            conn.execute("CREATE TABLE marker (value TEXT)")
            conn.execute("INSERT INTO marker(value) VALUES('legacy')")

    def tearDown(self):
        db.DATA_DIR = self.original_data_dir
        db.DB_PATH = self.original_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_reset_after_legacy_schema_upgrade(self):
        # A migrated database can predate the current schema.  The launcher
        # calls init_db() before resetting runtime metadata; this is the
        # regression guard for a startup failure on that path.
        db.init_db()
        db.reset_tracker_runtime()
        with db.connect() as conn:
            marker = conn.execute("SELECT value FROM marker").fetchone()[0]
            pid = conn.execute(
                "SELECT value FROM meta WHERE key='tracker_pid'"
            ).fetchone()[0]
            state = conn.execute(
                "SELECT value FROM meta WHERE key='state'"
            ).fetchone()[0]
        self.assertEqual(marker, "legacy")
        self.assertEqual(pid, "")
        self.assertEqual(state, "starting")


class SessionRepairTests(unittest.TestCase):
    def setUp(self):
        self.original_data_dir = db.DATA_DIR
        self.original_db_path = db.DB_PATH
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-repair-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        db.init_db()
        self.day = "2026-12-23"
        self.day_start = int(datetime(2026, 12, 23, 0, 0, 0).timestamp())

    def tearDown(self):
        db.DATA_DIR = self.original_data_dir
        db.DB_PATH = self.original_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _insert(self, day, app, start, end, seconds, source="tracker"):
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO sessions(day, app, category, channel, start_ts, end_ts,"
                " seconds, source) VALUES(?,?,?,?,?,?,?,?)",
                (day, app, "Other", "desktop", start, end, seconds, source),
            )

    def _rows(self, source="tracker"):
        with db.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM sessions WHERE source=? ORDER BY start_ts, id", (source,))]

    def _seed_legacy_rows(self):
        day0 = self.day_start
        midnight = day0 + 86400
        self._insert(self.day, "A", day0 + 100, day0 + 105, 5)
        self._insert(self.day, "B", day0 + 104, day0 + 110, 6)
        self._insert(self.day, "C", day0 + 200, day0 + 267, 20)
        self._insert(self.day, "D", midnight - 10, midnight + 10, 20)
        self._insert(self.day, "Demo", day0 + 300, day0 + 360, 60, source="demo")
        # Same-day row whose stored day disagrees with its start timestamp.
        self._insert("2026-12-22", "E", day0 + 400, day0 + 410, 10)

    def test_repair_fixes_overlaps_durations_and_midnight(self):
        self._seed_legacy_rows()
        report = db.repair_tracker_sessions()
        self.assertTrue(report["changed"])
        self.assertTrue(os.path.isfile(report["backup"]))

        rows = self._rows()
        self.assertEqual(
            [(r["app"], r["day"], r["start_ts"] - self.day_start,
              r["end_ts"] - self.day_start, r["seconds"]) for r in rows],
            [
                ("A", "2026-12-23", 100, 105, 5),
                ("B", "2026-12-23", 105, 110, 5),
                ("C", "2026-12-23", 200, 267, 67),
                ("E", "2026-12-23", 400, 410, 10),
                ("D", "2026-12-23", 86390, 86400, 10),
                ("D", "2026-12-24", 86400, 86410, 10),
            ],
        )
        for row in rows:
            self.assertEqual(row["end_ts"] - row["start_ts"], row["seconds"], row)
        for prev, cur in zip(rows, rows[1:]):
            self.assertLessEqual(prev["end_ts"], cur["start_ts"])
        demo = self._rows(source="demo")
        self.assertEqual(len(demo), 1)
        self.assertEqual(demo[0]["seconds"], 60)

        backups_before = os.listdir(os.path.join(self.temp_dir, "backups"))
        again = db.repair_tracker_sessions()
        self.assertFalse(again["changed"])
        self.assertEqual(
            os.listdir(os.path.join(self.temp_dir, "backups")), backups_before
        )

    def test_init_db_runs_repair_once_for_legacy_database(self):
        self._seed_legacy_rows()
        with db.connect() as conn:
            conn.execute("DELETE FROM meta WHERE key='sessions_repaired'")
        db.init_db()
        rows = [r for r in self._rows() if r["app"] in ("A", "B", "D")]
        self.assertTrue(all(r["end_ts"] - r["start_ts"] == r["seconds"] for r in rows))
        self.assertTrue(any(r["day"] == "2026-12-24" for r in rows))


if __name__ == "__main__":
    unittest.main()
