"""Packaging helpers: data location, migration, and self-exclusion."""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tracker  # noqa: E402
from desktop import migrate, paths  # noqa: E402


class PathTests(unittest.TestCase):
    def test_source_tree_uses_project_data(self):
        self.assertTrue(os.path.isfile(os.path.join(paths.app_dir(), "server.py")))
        self.assertEqual(paths.resource_dir(), paths.app_dir())

    def test_data_dir_override(self):
        with tempfile.TemporaryDirectory() as temp:
            old = os.environ.get("TIMearc_DATA_DIR")
            os.environ["TIMearc_DATA_DIR"] = temp
            try:
                self.assertEqual(paths.data_dir(), os.path.abspath(temp))
            finally:
                if old is None:
                    os.environ.pop("TIMearc_DATA_DIR", None)
                else:
                    os.environ["TIMearc_DATA_DIR"] = old

    def test_legacy_db_override(self):
        with tempfile.TemporaryDirectory() as temp:
            source = os.path.join(temp, "old.db")
            old = os.environ.get("TIMearc_LEGACY_DB")
            os.environ["TIMearc_LEGACY_DB"] = source
            try:
                self.assertEqual(paths.legacy_db_candidates(), [source])
            finally:
                if old is None:
                    os.environ.pop("TIMearc_LEGACY_DB", None)
                else:
                    os.environ["TIMearc_LEGACY_DB"] = old


class MigrationTests(unittest.TestCase):
    def _make_db(self, path: str, value: str) -> None:
        conn = sqlite3.connect(path)
        try:
            conn.execute("CREATE TABLE sample (value TEXT)")
            conn.execute("INSERT INTO sample(value) VALUES(?)", (value,))
            conn.commit()
        finally:
            conn.close()

    def test_migration_copies_history_and_keeps_source(self):
        with tempfile.TemporaryDirectory() as temp:
            source = os.path.join(temp, "legacy.db")
            target_dir = os.path.join(temp, "target")
            self._make_db(source, "old")
            old = os.environ.get("TIMearc_LEGACY_DB")
            os.environ["TIMearc_LEGACY_DB"] = source
            try:
                result = migrate.migrate_legacy_database(target_dir)
            finally:
                if old is None:
                    os.environ.pop("TIMearc_LEGACY_DB", None)
                else:
                    os.environ["TIMearc_LEGACY_DB"] = old
            target = os.path.join(target_dir, "usage.db")
            self.assertTrue(result["migrated"])
            self.assertTrue(os.path.isfile(source))
            conn = sqlite3.connect(target)
            try:
                row = conn.execute("SELECT value FROM sample").fetchone()
            finally:
                conn.close()
            self.assertEqual(row[0], "old")

    def test_existing_target_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            source = os.path.join(temp, "legacy.db")
            target_dir = os.path.join(temp, "target")
            os.makedirs(target_dir)
            target = os.path.join(target_dir, "usage.db")
            self._make_db(source, "old")
            self._make_db(target, "new")
            old = os.environ.get("TIMearc_LEGACY_DB")
            os.environ["TIMearc_LEGACY_DB"] = source
            try:
                result = migrate.migrate_legacy_database(target_dir)
            finally:
                if old is None:
                    os.environ.pop("TIMearc_LEGACY_DB", None)
                else:
                    os.environ["TIMearc_LEGACY_DB"] = old
            self.assertFalse(result["migrated"])
            conn = sqlite3.connect(target)
            try:
                row = conn.execute("SELECT value FROM sample").fetchone()
            finally:
                conn.close()
            self.assertEqual(row[0], "new")


class VersionWiringTests(unittest.TestCase):
    def test_version_is_consistent_everywhere(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        iss = open(os.path.join(root, "installer", "TimeArc.iss"), encoding="utf-8").read()
        vi = open(os.path.join(root, "installer", "version_info.txt"), encoding="utf-8").read()
        self.assertEqual(paths.VERSION, "1.4.0")
        for needle in ('#define MyAppVersion "1.4.0"', "VersionInfoVersion=1.4.0.0"):
            self.assertIn(needle, iss)
        for needle in ("filevers=(1, 4, 0, 0)", "prodvers=(1, 4, 0, 0)",
                       "u'FileVersion', u'1.4.0.0'", "u'ProductVersion', u'1.4.0.0'"):
            self.assertIn(needle, vi)


class PackagedSelfWindowTests(unittest.TestCase):
    def test_packaged_window_is_excluded(self):
        self.assertTrue(tracker._is_self_window("TimeArc.exe", "TimeArc"))

    def test_other_named_window_is_not_excluded(self):
        self.assertFalse(tracker._is_self_window("notepad.exe", "TimeArc"))


if __name__ == "__main__":
    unittest.main()
