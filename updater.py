"""GitHub Releases updater for TimeArc.

The supervisor process - never the dashboard - performs update checks and
downloads. Installing an update requires a SHA-256 match against the release's
SHA256SUMS.txt; a small batch helper waits for TimeArc to exit, runs the
installer silently and reopens TimeArc only when the installer succeeded.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.request
from urllib.parse import urlsplit

import db
from desktop.paths import VERSION

log = logging.getLogger("timearc")

REPO = "solai577/timearc"
DEFAULT_FEED_URL = "https://api.github.com/repos/solai577/timearc/releases/latest"
RELEASES_URL = "https://github.com/solai577/timearc/releases"
MAX_INSTALLER_BYTES = 100 * 1024 * 1024
CHECK_INTERVAL_SECONDS = 24 * 3600
FEED_ENV = "TIMearc_UPDATE_FEED_URL"

_GITHUB_HOSTS = {"github.com", "objects.githubusercontent.com", "api.github.com"}
_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_INSTALLER_RE = re.compile(r"^TimeArcSetup-(\d+\.\d+\.\d+)\.exe$")
_SHA_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")
_MAX_SUMS_BYTES = 64 * 1024
_MAX_FEED_BYTES = 512 * 1024

_INSTALLING = False


# ---------------------------------------------------------------------------
# URLs and versions
# ---------------------------------------------------------------------------

def feed_url() -> str:
    override = (os.environ.get(FEED_ENV) or "").strip()
    candidate = override or DEFAULT_FEED_URL
    parsed = urlsplit(candidate)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if scheme == "https":
        return candidate
    if scheme == "http" and host in {"127.0.0.1", "localhost"}:
        return candidate
    raise ValueError("Update feed URL must use https")


def _allowed_asset_url(url) -> bool:
    if not isinstance(url, str) or not url:
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if scheme == "https" and host in _GITHUB_HOSTS:
        return True
    override = (os.environ.get(FEED_ENV) or "").strip()
    if override:
        feed = urlsplit(override)
        if (scheme == (feed.scheme or "").lower()
                and parsed.netloc.lower() == feed.netloc.lower()):
            return True
    return False


def parse_version(tag: str) -> tuple[int, int, int] | None:
    if not isinstance(tag, str):
        return None
    match = _VERSION_RE.match(tag)
    if not match:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def is_newer(latest: str, current: str) -> bool:
    latest_v = parse_version(latest)
    current_v = parse_version(current)
    if latest_v is None or current_v is None:
        return False
    return latest_v > current_v


def _canonical(tag: str) -> str:
    parsed = parse_version(tag)
    if parsed is None:
        return ""
    return ".".join(str(part) for part in parsed)


# ---------------------------------------------------------------------------
# State and checking
# ---------------------------------------------------------------------------

def _load_assets() -> dict:
    assets: dict = {"installer": None, "sha256": None}
    try:
        raw = json.loads(db.get_meta("update_assets", "") or "{}")
    except (ValueError, TypeError):
        return assets
    if not isinstance(raw, dict):
        return assets
    installer = raw.get("installer")
    if isinstance(installer, dict):
        name = installer.get("name")
        url = installer.get("url")
        if (isinstance(name, str) and _INSTALLER_RE.match(name)
                and _allowed_asset_url(url)):
            try:
                size = int(installer.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            assets["installer"] = {"name": name, "url": url, "size": max(0, size)}
    sha = raw.get("sha256")
    if (isinstance(sha, dict) and sha.get("name") == "SHA256SUMS.txt"
            and _allowed_asset_url(sha.get("url"))):
        assets["sha256"] = {"name": "SHA256SUMS.txt", "url": sha["url"]}
    return assets


def get_state() -> dict:
    """Describe the last known update state. Never touches the network."""
    tag = db.get_meta("update_latest_tag", "")
    latest = _canonical(tag) if tag else ""
    try:
        checked_ts = int(db.get_meta("update_checked_ts", "0") or 0)
    except ValueError:
        checked_ts = 0
    assets = _load_assets()
    available = bool(latest) and is_newer(latest, VERSION)
    can_install = bool(available and assets["installer"] and assets["sha256"]
                       and not _INSTALLING)
    return {
        "current": VERSION,
        "latest": latest,
        "available": available,
        "release_url": db.get_meta("update_latest_url", "") or RELEASES_URL,
        "notes": db.get_meta("update_notes", ""),
        "checked_ts": checked_ts,
        "error": db.get_meta("update_error", ""),
        "auto": db.get_setting("auto_update_check", "1") != "0",
        "can_install": can_install,
        "installing": bool(_INSTALLING),
    }


def _fetch(url: str, timeout: float, max_bytes: int) -> bytes:
    request = urllib.request.Request(url, headers={
        "User-Agent": f"TimeArc/{VERSION}",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("Update feed reply is too large")
    return data


def check_for_update(force: bool = False, now: float | None = None) -> dict:
    """Check GitHub Releases unless disabled or checked within the last 24 h."""
    now_ts = int(now if now is not None else time.time())
    try:
        if not force and db.get_setting("auto_update_check", "1") == "0":
            return get_state()
        try:
            last = int(db.get_meta("update_checked_ts", "0") or 0)
        except ValueError:
            last = 0
        if not force and last and abs(now_ts - last) < CHECK_INTERVAL_SECONDS:
            return get_state()
        raw = _fetch(feed_url(), timeout=8, max_bytes=_MAX_FEED_BYTES)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ValueError("Update feed did not return valid JSON") from None
        if not isinstance(data, dict):
            raise ValueError("Update feed did not return a JSON object")
        tag = data.get("tag_name")
        version = _canonical(tag) if isinstance(tag, str) else ""
        if not version:
            raise ValueError("Latest release tag is not a version")
        html_url = data.get("html_url")
        release_url = (html_url if _allowed_asset_url(html_url) else RELEASES_URL)
        installer = None
        sha = None
        assets = data.get("assets")
        if isinstance(assets, list):
            for asset in assets:
                if not isinstance(asset, dict):
                    continue
                name = asset.get("name")
                url = asset.get("browser_download_url")
                if not isinstance(name, str) or not _allowed_asset_url(url):
                    continue
                if installer is None and _INSTALLER_RE.match(name):
                    try:
                        size = int(asset.get("size") or 0)
                    except (TypeError, ValueError):
                        size = 0
                    installer = {"name": name, "url": url, "size": max(0, size)}
                elif sha is None and name == "SHA256SUMS.txt":
                    sha = {"name": name, "url": url}
        body = data.get("body")
        notes = body[:4000] if isinstance(body, str) else ""
        db.set_meta("update_latest_tag", tag)
        db.set_meta("update_latest_url", release_url)
        db.set_meta("update_notes", notes)
        db.set_meta("update_assets", json.dumps({"installer": installer, "sha256": sha}))
        db.set_meta("update_checked_ts", str(now_ts))
        db.set_meta("update_error", "")
    except Exception as exc:
        message = (str(exc) or type(exc).__name__)[:200]
        log.warning("update check failed: %s", message)
        try:
            db.set_meta("update_checked_ts", str(now_ts))
            db.set_meta("update_error", message)
        except Exception:
            pass
    return get_state()


# ---------------------------------------------------------------------------
# Downloads and install helper
# ---------------------------------------------------------------------------

def installed_exe_path() -> str:
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "TimeArc",
                        "TimeArc.exe")


def _download_to(url: str, target: str, timeout: float, max_bytes: int) -> None:
    request = urllib.request.Request(url, headers={
        "User-Agent": f"TimeArc/{VERSION}",
        "Accept": "application/octet-stream",
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        declared = response.headers.get("Content-Length")
        if declared and declared.strip().isdigit() and int(declared) > max_bytes:
            raise ValueError("Update file is too large")
        total = 0
        with open(target, "wb") as handle:
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Update file is too large")
                handle.write(chunk)


def _download_bytes(url: str, timeout: float, max_bytes: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": f"TimeArc/{VERSION}"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("Update checksum file is too large")
    return data


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(256 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _expected_sha(sums_text: str, installer_name: str) -> str | None:
    for line in sums_text.splitlines():
        match = _SHA_LINE_RE.match(line.strip())
        if not match:
            continue
        filename = match.group(2).replace("\\", "/").rsplit("/", 1)[-1]
        if filename == installer_name:
            return match.group(1).lower()
    return None


def _remove_quietly(path: str) -> None:
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def build_apply_script(version: str, installer_name: str, relaunch_path: str,
                       wait_seconds: int = 60) -> str:
    """Return a plain-ASCII batch helper that waits, installs, relaunches."""
    if not isinstance(version, str) or not re.match(r"^\d+\.\d+\.\d+$", version):
        raise ValueError("version must be X.Y.Z")
    if installer_name != f"TimeArcSetup-{version}.exe":
        raise ValueError("installer name does not match version")
    if (not isinstance(relaunch_path, str) or not relaunch_path
            or not relaunch_path.isascii()
            or any(ch in relaunch_path for ch in ('"', "%", "\r", "\n"))):
        raise ValueError("relaunch path is not allowed")
    wait = max(0, int(wait_seconds))
    lines = [
        "@echo off",
        "setlocal EnableExtensions",
        'cd /d "%~dp0"',
        f'set "LOG=%~dp0apply-{version}.log"',
        "set /A WAITED=0",
        ":waitloop",
        'tasklist /FI "IMAGENAME eq TimeArc.exe" 2>nul | find /I "TimeArc.exe" >nul',
        "if errorlevel 1 goto waitdone",
        f"if %WAITED% GEQ {wait} goto waitdone",
        "ping -n 2 127.0.0.1 >nul",
        "set /A WAITED+=1",
        "goto waitloop",
        ":waitdone",
        f'>>"%LOG%" echo waiting done after %WAITED%s',
        f"{installer_name} /VERYSILENT /SUPPRESSMSGBOXES /NORESTART",
        'set "RC=%ERRORLEVEL%"',
        '>>"%LOG%" echo installer exit=%RC%',
        'if not "%RC%"=="0" goto finish',
        f'if exist "{relaunch_path}" start "" "{relaunch_path}" --background',
        ":finish",
        '>>"%LOG%" echo done',
        '(goto) 2>nul & del "%~f0"',
        "",
    ]
    return "\n".join(lines)


def prepare_install(now: float | None = None) -> dict:
    """Download and SHA-256-verify the pending update; write the apply script."""
    global _INSTALLING
    state = get_state()
    if not state["available"]:
        return {"ok": False, "status": 409, "error": "No update available"}
    assets = _load_assets()
    installer_asset = assets["installer"]
    sha_asset = assets["sha256"]
    version = state["latest"]
    installer_name = f"TimeArcSetup-{version}.exe"
    if (not installer_asset or not sha_asset
            or installer_asset["name"] != installer_name):
        return {"ok": False, "status": 400,
                "error": "This update cannot be installed automatically"}
    updates_dir = os.path.join(db.DATA_DIR, "updates")
    target = os.path.join(updates_dir, installer_name)
    script = os.path.join(updates_dir, f"apply-update-{version}.cmd")
    try:
        os.makedirs(updates_dir, exist_ok=True)
    except OSError as exc:
        log.warning("could not create updates folder: %s", exc)
        return {"ok": False, "status": 500, "error": "Could not prepare the update"}
    try:
        _download_to(installer_asset["url"], target, timeout=60,
                     max_bytes=MAX_INSTALLER_BYTES)
        sums_raw = _download_bytes(sha_asset["url"], timeout=15,
                                   max_bytes=_MAX_SUMS_BYTES)
    except Exception as exc:
        log.warning("update download failed: %s", exc)
        _remove_quietly(target)
        _remove_quietly(script)
        return {"ok": False, "status": 502,
                "error": "The update file failed verification"}
    expected = _expected_sha(sums_raw.decode("utf-8", errors="replace"), installer_name)
    actual = _sha256_file(target)
    if not expected or actual != expected:
        log.warning("update verification failed (hash match=%s)", bool(expected))
        _remove_quietly(target)
        _remove_quietly(script)
        return {"ok": False, "status": 502,
                "error": "The update file failed verification"}
    try:
        script_text = build_apply_script(version, installer_name, installed_exe_path())
        with open(script, "w", encoding="ascii", newline="\r\n") as handle:
            handle.write(script_text)
    except (ValueError, OSError) as exc:
        log.warning("could not prepare update helper: %s", exc)
        _remove_quietly(target)
        _remove_quietly(script)
        return {"ok": False, "status": 400,
                "error": "This update cannot be installed automatically"}
    _INSTALLING = True
    return {"ok": True, "version": version, "script": script, "installer": target}


def _default_spawn(script: str) -> None:
    # The supervisor is a GUI-subsystem process with no console.  Create the
    # helper with CREATE_NO_WINDOW (no console flash) and explicit DEVNULL
    # handles, but never DETACHED_PROCESS: from a windowed process that lets
    # cmd.exe start and then hang on its first external command (tasklist/find
    # in the helper's wait loop), so the update never installs.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(["cmd.exe", "/c", script], cwd=os.path.dirname(script),
                     creationflags=flags, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True)


def begin_install(quit_callback, spawn=None, wait_seconds: float = 1.0) -> dict:
    """Verify and start the helper, then ask the app to quit after a moment."""
    global _INSTALLING
    result = prepare_install()
    if not result.get("ok"):
        return result
    script = result["script"]
    runner = spawn if spawn is not None else _default_spawn
    try:
        runner(script)
    except Exception as exc:
        _INSTALLING = False
        log.warning("could not start update helper: %s", exc)
        return {"ok": False, "status": 500, "error": "Could not start the update helper"}
    timer = threading.Timer(wait_seconds, quit_callback)
    timer.daemon = True
    timer.start()
    return {"ok": True, "installing": True, "version": result["version"]}
