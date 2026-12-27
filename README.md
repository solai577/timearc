# TimeArc

A free, local-first screen-time tracker for Windows 10/11 (x64). TimeArc
records how you spend time on this PC — apps, websites from browser tab titles,
categories, limits and Pomodoro sessions — keeps everything in one SQLite
database on your computer, and shows it in a native desktop dashboard.

[Landing page](https://solai577.github.io/timearc/) ·
[Releases](https://github.com/solai577/timearc/releases) ·
[Privacy](PRIVACY.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) ·
[Building](BUILD.md)

![TimeArc dashboard](docs/screenshots/01-dashboard.png)

## Download

Get the latest installer from [GitHub Releases](https://github.com/solai577/timearc/releases/latest).

**TimeArc 1.4.0** — `TimeArcSetup-1.4.0.exe` (15,062,205 bytes)

```text
SHA-256  59c78f4e13be5f82e5fd44a0c7bffa13fb26c46f70b076a1d535af2d44a5074b
```

- Windows 10/11, 64-bit. Free and open source (MIT).
- Installs **per user** under `%LOCALAPPDATA%\Programs\TimeArc`; no
  administrator prompt. Adds a Start Menu shortcut and an optional desktop
  shortcut.
- **Start TimeArc when I sign in** is on by default (runs hidden in the tray
  with `--background`) so the whole day is recorded. You can change it during
  setup or later in Settings → Startup; the installer remembers your choice
  across upgrades.
- Uses the native WebView2 dashboard window. If the WebView2 Runtime is
  missing, the installer runs the included signed Microsoft Evergreen
  bootstrapper (needs internet for that step).
- Keeps your history during upgrades and uninstall. Data lives in
  `%LOCALAPPDATA%\TimeArc` (database, `backups\`, `logs\app.log`, WebView2
  profile).

### Verify the download (SHA-256)

In PowerShell, in the folder containing the downloaded installer:

```powershell
Get-FileHash .\TimeArcSetup-1.4.0.exe -Algorithm SHA256
```

The hash must equal `SHA256SUMS.txt` from the same release and the value
above. If it does not match, do not run the file.

### Unsigned build

TimeArc 1.4.0 is **not code-signed**. Windows SmartScreen may show "Windows
protected your PC" or "Unknown publisher" the first time you run the
installer. If you trust the source and the SHA-256 matches, choose **More
info → Run anyway**. The build pipeline is signing-ready for a future release
(see [docs/SIGNING.md](docs/SIGNING.md)).

## Features

- **All-day automatic tracking** — a lightweight background supervisor plus a
  separate tracker process samples the foreground window every 5 seconds
  (configurable), records app/window title and a friendly app name, ignores
  TimeArc's own window and Windows shell surfaces, stops counting after
  2 minutes without input, splits sessions at midnight, and picks up where it
  left off after a restart or sign-in. Closing the dashboard window unloads
  WebView2; the tray and tracker keep running.
- **Limits & nudges** — set daily budgets per app or website, see progress
  bars and over-limit state, and get a Windows notification from the tray when
  a limit is reached. Limits are a nudge, not a blocker. **Send test
  notification** in Usage Limits confirms notifications work.
- **Pomodoro** — focus / short break / long break timers that keep running
  across pages, with a 7-day focus history.
- **Categories** — Work, Productivity, Social, Entertainment, Other; reassign
  apps and sites and history updates instantly.
- **Websites** — totals for sites recognised from Chrome/Edge tab titles.
- **CSV export and backups** — export a day or all history; manual **Backup
  now** snapshots, plus an **automatic daily backup** (on by default, newest 14
  automatic copies kept, manual backups never pruned).
- **Updates** — **Settings → Updates** shows the current version, an automatic
  daily check (on by default, can be turned off), **Check now**, release notes
  and a one-click **Install update** that verifies the download's SHA-256 from
  the release's `SHA256SUMS.txt` before installing.
- **Fix Problems** — diagnostics for tracker, collection, database, idle
  detection, server, privacy and startup, with a **Start monitoring** action
  when monitoring is stopped.
- **Sample day** — a brand-new database starts empty; **Load a sample day**
  adds five clearly labelled demo sessions (never mixed with your real
  tracking) and **Remove sample** deletes only those rows.

### Privacy in one paragraph

No account, no cloud, no telemetry. Your history stays in
`%LOCALAPPDATA%\TimeArc\usage.db`. The **only** outbound request TimeArc makes
is an update check from the background supervisor to
`https://api.github.com/repos/solai577/timearc/releases/latest` (user agent
`TimeArc/1.4.0`), at most once every 24 hours while automatic update checks
are on, and it can be turned off in **Settings → Updates**. No update file is
downloaded unless you click **Install update**, and it must pass SHA-256
verification before it runs. Full details: [PRIVACY.md](PRIVACY.md).

## What TimeArc doesn't do

- **No blocking.** Limits are notifications/nudges; apps and sites are never
  blocked or closed.
- **5-second sampling** (configurable) can undercount very brief switches
  between windows.
- **Websites come from tab titles only** (Chrome/Edge). TimeArc does not read
  URLs, page content or private-browsing state, so unknown sites stay under the
  browser app.
- **Windows 10/11 x64 only.** No macOS, Linux, mobile or Store build.
- **No tracking before sign-in** — the tracker runs in your signed-in Windows
  session only; time on the lock screen, sign-in screen or shut-down PC is not
  counted.
- **Unsigned build** in 1.4.0 — SmartScreen may warn (see above).
- **No per-monitor or per-virtual-desktop breakdown**; it tracks the active
  foreground window.

## Install

1. Download `TimeArcSetup-1.4.0.exe` from
   [Releases](https://github.com/solai577/timearc/releases/latest).
2. Verify its SHA-256 (see above).
3. Run the installer. It installs per user — no administrator prompt — and
   starts TimeArc in the tray when setup finishes. If SmartScreen appears, use
   **More info → Run anyway** after verifying the hash.
4. Open the dashboard from the tray icon (**Open TimeArc**), the Start Menu
   shortcut, or `TimeArc.exe`. The first launch opens an empty dashboard with a
   **Load a sample day** option.

**Uninstall** (Settings → Apps → TimeArc, or `unins000.exe` under
`%LOCALAPPDATA%\Programs\TimeArc`) removes the app and shortcuts. Your history
in `%LOCALAPPDATA%\TimeArc` is kept; delete that folder manually to erase it.

## Run and quit

- TimeArc runs as a small **background supervisor** (local server, tray icon,
  session-end handler, update check and backup jobs) plus a separate
  **tracker** process. The dashboard window is loaded on demand and unloaded
  when you close it.
- **Tray menu:** Open TimeArc, Stop/Start monitoring, Backup now, Open data
  folder, Quit.
- **Monitoring switch** (sidebar or Settings): stopping monitoring closes the
  tracker and stops recording; the choice survives restarts and sign-in
  launches. History is kept.
- **Quit** (tray Quit, `TimeArc.exe --quit` or `POST /api/quit`) stops every
  TimeArc process and removes `runtime.json`.
- **Sign-out, shutdown or restart:** TimeArc cleans up synchronously inside
  Windows' session-end handler (stops tracker/window/server, removes tray and
  `runtime.json`), then relaunches from the startup shortcut on your next
  sign-in.

## Build from source

Requirements: Windows 10/11 x64, Python 3.13 x64 (`py -3.13`), Inno Setup 6
(`ISCC.exe`), and internet access for the first `pip install` (build-only
dependencies, pinned in `requirements-desktop.txt`). The app itself uses only
the Python standard library at runtime.

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

The build runs the unit tests, freezes the app with PyInstaller into
`dist\TimeArc`, self-checks the frozen app and tracker, compiles the installer
into `release\TimeArcSetup-<version>.exe`, and writes `SHA256SUMS.txt` and
`build-info.json`. See [BUILD.md](BUILD.md) for manual commands, the
install/uninstall verification checklist and signing instructions
([docs/SIGNING.md](docs/SIGNING.md)).

Quick source-tree run: `python server.py` helpers are not used directly in
1.4.0; use the frozen app or `python desktop\launcher.py --background` with
Python 3.13 (the packaged runtime is the supported path).

## Verification summary (1.4.0)

TimeArc 1.4.0 was tested against the installed build on Windows 11 x64:

- **116 unit tests** pass (`python -m unittest discover -s tests -v`).
- **Installed app (real WebView2 window, real pointer clicks):** 31/31
  walkthrough checks; 26/26 empty-data sandbox checks; 65/65 local API and
  security fuzz checks; 20/20 real tray-menu checks; 11/11 Windows session-end
  checks.
- **Auto-backup:** first launch created `auto-usage-*.db` with integrity `ok`
  and matching row counts; a same-day relaunch did not create a second copy.
- **Notifications:** test notification and a 1-second live limit alert were
  both handed to Windows with `ok=True` logged (see release notes for the
  visual-capture caveat).
- **Updater end-to-end:** 50/50 checks — real click on **Install update**,
  SHA-256 verification, helper runs the installer silently, app relaunches on
  the new version, history intact, then reinstall of 1.4.0.
- **Physical sign-out:** real Windows sign-out cleaned up synchronously
  (`TimeArc stopped` in 355 ms), closed the open coverage run, left no session
  spanning the gap, and the startup shortcut relaunched the app on sign-in.
- **Uninstall / reinstall, clean-machine VM, and live published-release
  checks:** see [docs/RELEASE-1.4.0.md](docs/RELEASE-1.4.0.md) for the exact
  outcomes and anything not verified.

## License

MIT — see [LICENSE](LICENSE).
