# Building TimeArc

TimeArc ships as a per-user Windows installer. The app itself is a frozen
PyInstaller onedir build; the installer is Inno Setup 6. Everything runs
locally, so there is no server component to deploy.

## Prerequisites

- Windows 10 or 11, x64.
- **Python 3.13 x64** on `PATH` (the `py -3.13` launcher is used).
- **Inno Setup 6** (`ISCC.exe`). The default per-user install path is
  `%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`; set `ISCC` if yours is
  elsewhere.
- Internet access for the first `pip install`. The WebView2 Evergreen
  bootstrapper is already checked in at
  `installer\WebView2\MicrosoftEdgeWebview2Setup.exe`.

The build does **not** need Chrome or Edge on the build machine. The packaged
app uses the WebView2 runtime on the target machine; the installer installs
the Evergreen runtime when it is missing.

## One command

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

The script:

1. Creates/reuses `.build\venv` and installs `requirements-desktop.txt`.
2. Runs the unit tests.
3. Checks signing configuration (none configured → `SIGNING: skipped`).
4. Freezes `desktop\launcher.py` with `TimeArc.spec` into `dist\TimeArc`, and
   signs `dist\TimeArc\TimeArc.exe` if a certificate is configured.
5. Self-checks the frozen app: `--version`, one frozen tracker sample
   (`--tracker --once`), then starts the real windowed executable
   (`--background --no-tray --no-window --no-tracker` on a temporary data
   directory and port, with `TIMearc_DISABLE_UPDATE_CHECK=1`), fetches `/` and
   `/app.js` over HTTP, and quits it with `--quit`. The windowed executable has
   no console (`sys.stderr` is `None`), so this HTTP check catches
   packaging-only bugs such as static files failing when logging writes to
   stderr.
6. Compiles `installer\TimeArc.iss` into
   `release\TimeArcSetup-<version>.exe` and signs the installer if configured.
7. Writes `release\SHA256SUMS.txt` and `release\build-info.json` (version,
   `signed`, installer, size, sha256, exe_sha256, built_at UTC) and prints
   `SIGNED=yes|no`.

Useful switches:

```powershell
.\build.ps1 -SkipTests
.\build.ps1 -SkipInstaller
```

`-SkipInstaller` leaves the frozen app in `dist\TimeArc` for a quick manual
smoke test. Close any packaged TimeArc running from `dist` before rebuilding.

Note: PowerShell 5.1 can show `NativeCommandError` and return exit code 1
because `pip`, `unittest -v`, and PyInstaller write progress to stderr. Judge
the build by the final lines (`Ran N tests ... OK`, `Frozen app, tracker, and
dashboard HTTP checks passed.`, `Release ready:`, `SIGNED=yes|no`).

## 1.4.0 artifacts

- `dist\TimeArc\TimeArc.exe` — 5,557,238 bytes, SHA-256
  `077f77c8d253fe4d526eef191d8bc190fe47364ba34ad82505daa56b2d0289ec`,
  file/product version `1.4.0.0`.
- `release\TimeArcSetup-1.4.0.exe` — 15,062,205 bytes, SHA-256
  `59c78f4e13be5f82e5fd44a0c7bffa13fb26c46f70b076a1d535af2d44a5074b`,
  `signed: false` (`SIGNED=no`), built `2026-12-26T06:11:27Z`.
- `release\SHA256SUMS.txt` and `release\build-info.json` describe the same
  installer. `release\` also contains the historical 1.1.0–1.3.1 installers in
  the development tree; only the 1.4.0 files are attached to the release.

## Manual build

```powershell
py -3.13 -m venv .build\venv
.build\venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
.build\venv\Scripts\python.exe -m unittest discover -s tests -v
.build\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean TimeArc.spec
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer\TimeArc.iss
```

The frozen entry point is `desktop\launcher.py`; the PyInstaller spec bundles
`web\`, `TimeArc.ico`, the Python backend, pywebview, and pythonnet. Since
1.3.0 the app does not ship or import pystray or Pillow: the tray icon and the
hidden session-end window are implemented directly with Win32 calls in
`desktop\tray.py`. The installer copies `dist\TimeArc\*` and adds the WebView2
bootstrapper only when the runtime is absent.

## What the installer does

- Installs per user under `%LOCALAPPDATA%\Programs\TimeArc`; no administrator
  prompt and no machine-wide registry writes.
- Deletes `{app}\_internal` before copying files, so modules dropped from the
  bundle do not survive an upgrade.
- Creates a Start Menu shortcut, an optional desktop shortcut, and a sign-in
  shortcut (`--background`) that is selected by default. Unchecking the task
  (or turning startup off in Settings) writes `StartupTask=0` under
  `HKCU\Software\TimeArc`, which the app preserves across upgrades; otherwise
  the app repairs a missing or stale startup shortcut on launch.
- Detects WebView2 in HKCU/HKLM (including WOW6432Node) and runs the signed
  Evergreen bootstrapper silently when needed.
- Uses `AppMutex=TimeArcLocal` so a running app is detected before an upgrade
  or uninstall.
- Keeps `%LOCALAPPDATA%\TimeArc` (database, backups, logs, WebView2 profile)
  during uninstall. The uninstaller closes the app, removes only the
  application directory and shortcuts, and leaves history intact.
- Writes an uninstall entry under HKCU so no elevation is required.

## Architecture and runtime layout

A running install has up to three TimeArc processes plus WebView2 processes
while the dashboard window is open:

| Process | Role |
| --- | --- |
| `TimeArc.exe --background` (or no arguments) | Supervisor: hidden local HTTP server, native Win32 tray icon, hidden session-end window, single-instance mutex, auto-backup and update-check threads. Never imports `webview`. |
| `TimeArc.exe --tracker` | Foreground/idle sampler (Win32). Exits when monitoring is stopped. |
| `TimeArc.exe --window --port N` | Lazy pywebview/WebView2 dashboard window. Only exists while the window is open. |

| Path | Contents |
| --- | --- |
| `%LOCALAPPDATA%\Programs\TimeArc\` | installed app and uninstaller |
| `%LOCALAPPDATA%\TimeArc\usage.db` | history (SQLite) |
| `%LOCALAPPDATA%\TimeArc\backups\` | manual (`usage-*.db`) and automatic (`auto-usage-*.db`, newest 14) backups |
| `%LOCALAPPDATA%\TimeArc\logs\app.log` | launcher/server/tracker log |
| `%LOCALAPPDATA%\TimeArc\WebView2\` | isolated WebView2 profile |
| `%LOCALAPPDATA%\TimeArc\runtime.json` | running instance port/PID (removed on quit/session end) |
| `%LOCALAPPDATA%\TimeArc\updates\` | downloaded installer, `SHA256SUMS.txt` check output and apply helper while an update is being installed |

On first launch the app looks for a source-tree or legacy database and copies
it with SQLite's backup API. The original file is never modified.
`TIMearc_DATA_DIR` overrides the location for portable/test runs;
`TIMearc_SKIP_MIGRATION=1` disables the first-run copy.

Monitoring state is stored in the `collect_enabled` setting (`"1"`/`"0"`).
Stopping monitoring closes the tracker gracefully (no respawn while off, even
after supervisor restart or sign-in relaunch); starting monitoring spawns a
new tracker and coverage run. The dashboard window is independent: closing it
terminates only the `--window` child and its WebView2 processes and posts
`/api/window-closed` to the supervisor.

Quit paths (`--quit`, `POST /api/quit`, tray Quit, uninstall) stop the tracker
and window, remove the tray icon, close the server, remove `runtime.json` and
exit. Windows session-end (`WM_QUERYENDSESSION` / `WM_ENDSESSION`) runs the
same cleanup **synchronously inside the hidden tray window's `WM_ENDSESSION`
handler** (and returns TRUE to the query), so Windows cannot suspend or end
the process before cleanup has stopped the tracker, closed the window child,
removed the tray icon and `runtime.json`, and closed the server.

While monitoring is on, the supervisor's tracker watchdog calls
`server.supervise_tracker()` every 2 s: a dead tracker, or one whose heartbeat
went stale (or never started), is replaced and a new coverage run is opened;
after a restart the check waits 8 s. Monitoring stopped on purpose is never
respawned. If a `--window` child is still open when a supervisor starts, the
supervisor adopts it instead of opening a second window on the same WebView2
profile, and Quit/session-end closes the adopted window too.

## Signing

1.4.0 is unsigned because no certificate is configured on the build machine.
To sign a build, set **one** of these modes before running `build.ps1`:

| Variable | Meaning |
| --- | --- |
| `TIMearc_SIGN_THUMBPRINT` | Thumbprint of a code-signing certificate with a private key in `Cert:\CurrentUser\My` or `Cert:\LocalMachine\My`. |
| `TIMearc_SIGN_PFX` | Path to a code-signing `.pfx` file outside the repository. |
| `TIMearc_SIGN_PFX_PASSWORD` | Password for the PFX (never logged). Required only if the PFX is password-protected. |
| `TIMearc_TIMESTAMP_URL` | Optional RFC 3161 timestamp URL; default `http://timestamp.digicert.com`. |
| `TIMearc_SIGNTOOL` | Optional full path to `signtool.exe`; otherwise found on `PATH` or under Windows Kits 10. |

`build.ps1` validates the signing setup **before** freezing, signs
`dist\TimeArc\TimeArc.exe` after PyInstaller, signs the installer after Inno
Setup, verifies each signature with `Get-AuthenticodeSignature` (`Status` must
be `Valid` with a timestamp), aborts on any failure (`SIGNING FAILED: ...`),
and writes `"signed": true` to `release\build-info.json`. Do not describe a
build as signed unless `build-info.json` says `"signed": true` and the
signature verifies. Full details, certificate buying/importing notes and
SmartScreen caveats are in [SIGNING.md](docs/SIGNING.md).

## Verification checklist

Run this before publishing a new installer:

- `python -m unittest discover -s tests -v` passes.
- `build.ps1` completes and reports the installer, size, SHA-256 and
  `SIGNED=yes|no`; its frozen checks print
  `Frozen app, tracker, and dashboard HTTP checks passed.`
- Silent install to a sandbox directory succeeds and opt-out tasks work:

  ```powershell
  Start-Process .\release\TimeArcSetup-1.4.0.exe -Wait -ArgumentList @(
    '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',
    '/DIR=<temp>\timearc-install-test','/TASKS='
  )
  ```

- The installed `TimeArc.exe` reports version `1.4.0.0` and has the same
  SHA-256 as `dist\TimeArc\TimeArc.exe` and `release\build-info.json`.
- Upgrading over the previous release removes stale bundled files and keeps
  history, settings, `tracker_runs` and startup state.
- Launch with a sandbox data directory and port:

  ```powershell
  .\TimeArc.exe --background --data-dir <temp>\timearc-install-data --port 8797
  ```

  `/api/health` becomes healthy, the tracker reports `online: true`, and
  `/`, `/app.js`, `/styles.css`, `/api/summary` return 200.
- Fresh database starts empty (0 sessions); **Load a sample day** adds exactly
  five demo sessions; **Remove sample** removes only those rows.
- The native window renders the dashboard; the tray icon appears. Closing the
  window leaves only the supervisor and tracker (no `--window` child, no
  TimeArc-owned WebView2 processes); `/api/focus` (or `TimeArc.exe --focus`)
  brings the window back.
- The sidebar switch or Settings switch stops monitoring: the tracker exits,
  the off state survives quit/relaunch, and diagnostics show 0 failures with a
  **Start monitoring** action. Starting monitoring spawns a new tracker PID
  and coverage run; history rows are unchanged.
- Automatic backup appears in `backups\` on first launch
  (`auto-usage-*.db`, integrity `ok`, row count matches) and a same-day
  relaunch does not create a second automatic backup.
- `POST /api/notify-test` (or **Send test notification**) logs
  `notification shown: TimeArc ok=True`; a 1-second limit alert logs
  `notification shown: <app> limit reached ok=True` once.
- **Updates:** with `TIMearc_UPDATE_FEED_URL` pointing to a local loopback feed,
  the dashboard shows the update, **Install update** verifies SHA-256,
  installs silently via the apply helper, and relaunches on the new version
  with history intact. A tampered installer hash is refused and deleted.
- `POST /api/quit` (or `TimeArc.exe --quit`) stops all TimeArc and WebView2
  processes and removes `runtime.json`.
- Session-end handling: `WM_ENDSESSION` must **not return until cleanup is
  done** (verify with `SendMessageTimeoutW`); TimeArc processes exit,
  `runtime.json` is removed, the open `tracker_runs` row is closed, and
  `meta.tracker_pid=""` / `meta.state="stopped"`. A real sign-out/sleep on the
  installed build confirms it.
- Tracker watchdog: killing the tracker while monitoring is on makes the
  supervisor log `tracker watchdog restarted tracker (pid N)` and spawn a new
  PID + coverage run; stopping monitoring leaves the tracker unloaded.
- Real tray menu: Open, Stop monitoring (tracker exits), Start monitoring (new
  PID), Backup now (new file in `backups\`), Open data folder, Quit (zero
  TimeArc/WebView2 processes, no `runtime.json`, port closed).
- API input validation: forged `Host`/`Origin` → 403, wrong Content-Type →
  415, oversized body → 413, malformed values → 4xx; state unchanged after
  rejects.
- Uninstall removes the install directory and all shortcuts, while
  `%LOCALAPPDATA%\TimeArc` (usage.db and backups) remains.
- Default install: the startup shortcut
  (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\TimeArc.lnk`) points
  to the installed `TimeArc.exe --background`, and
  `HKCU\Software\TimeArc\StartupTask` is `1`.
- `/TASKS=` install: `StartupTask` is `0`, no startup shortcut is created, and
  launching the app does not recreate it (explicit opt-out).
- On a clean Windows install without WebView2, confirm the installer runs the
  bundled bootstrapper and the app opens after it finishes.

## Version bumps

Keep these in sync:

1. `desktop\paths.py` — `VERSION`.
2. `installer\TimeArc.iss` — `MyAppVersion`, `VersionInfoVersion`,
   output filename.
3. `installer\version_info.txt` — `filevers`, `prodvers`, `FileVersion`,
   `ProductVersion`.
4. `desktop\AssemblyInfo.cs` and `desktop\TrayAssemblyInfo.cs` — assembly
   versions for the legacy source-tree C# helpers (not shipped by the
   installer).
5. `README.md`, `CHANGELOG.md`, `docs\RELEASE-<version>.md`,
   `site\index.html` fallback version and download filename, and
   `site\app.js` fallback constants. (`build.ps1` reads `VERSION` from
   `desktop\paths.py`.)

## Known build limitations

- The built installer is x64 only (`ArchitecturesAllowed=x64compatible`).
- The WebView2 bootstrapper requires internet access on a machine where the
  runtime is missing. A fully offline installer would need the larger
  fixed-version WebView2 runtime.
- The app uses the Evergreen WebView2 runtime and does not bundle a browser
  engine.
- `TimeArcTray.exe` and `desktop\TimeArcLauncher.cs` are legacy source-tree
  helpers; the packaged app uses `desktop\tray.py` (native Win32 tray and
  session-end window) and is not shipped with those C# binaries.
- No CI workflow is checked in; release builds and verification run locally
  (see [docs/RELEASING.md](docs/RELEASING.md)).
