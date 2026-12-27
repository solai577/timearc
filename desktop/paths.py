"""Locations used by the packaged TimeArc launcher.

Keeping these decisions in one tiny module avoids sprinkling ``sys.frozen``
checks through the server and tracker.  The source-tree build keeps using
``<project>/data``; a frozen build uses ``%LOCALAPPDATA%/TimeArc``.
"""
from __future__ import annotations

import os
import sys

APP_NAME = "TimeArc"
APP_ID = "TimeArcLocal"
VERSION = "1.4.0"


def app_dir() -> str:
    """Directory containing the executable (or the project root in dev)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_dir() -> str:
    """Directory containing web assets and the app icon."""
    if getattr(sys, "frozen", False):
        return os.path.abspath(getattr(sys, "_MEIPASS", app_dir()))
    return app_dir()


def data_dir() -> str:
    override = (os.environ.get("TIMearc_DATA_DIR")
                or os.environ.get("STAYFREE_DATA_DIR"))
    if override:
        return os.path.abspath(os.path.expanduser(override))
    if getattr(sys, "frozen", False):
        local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(local, APP_NAME)
    return os.path.join(app_dir(), "data")


def ensure_data_dir() -> str:
    path = data_dir()
    os.makedirs(path, exist_ok=True)
    return path


def web_dir() -> str:
    return os.path.join(resource_dir(), "web")


def icon_path() -> str:
    return os.path.join(resource_dir(), "TimeArc.ico")


def runtime_file() -> str:
    return os.path.join(data_dir(), "runtime.json")


def logs_dir() -> str:
    path = os.path.join(data_dir(), "logs")
    os.makedirs(path, exist_ok=True)
    return path


def legacy_db_candidates() -> list[str]:
    """Known old database locations, checked only when the target is new.

    ``TIMearc_LEGACY_DB`` is useful for portable/test runs.  The D: path is
    the development tree on this machine; it is intentionally only a
    candidate and the original file is never modified.
    """
    explicit = os.environ.get("TIMearc_LEGACY_DB")
    if explicit:
        return [os.path.abspath(os.path.expanduser(explicit))]
    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    candidates = [
        os.path.join(app_dir(), "data", "usage.db"),
        os.path.join(local, "StayFree", "usage.db"),
        os.path.join(local, "Programs", "TimeArc", "data", "usage.db"),
        os.path.join(local, "Programs", "StayFree", "data", "usage.db"),
        r"D:\projects\stayfree\data\usage.db",
    ]
    return candidates
