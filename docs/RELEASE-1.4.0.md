# TimeArc 1.4.0 — release notes

Released 2026-12-26. TimeArc 1.4.0 is the **Publish Edition**: the first public,
MIT-licensed source release, with a GitHub Pages landing page, automatic daily
backups, verified limit notifications, a hardened local API, and one-click
updates from GitHub Releases that verify SHA-256 before installing.

**This build is unsigned.** Windows SmartScreen may show "Unknown publisher"
the first time you run the installer. Verify the SHA-256 below before running.

## Download

- `TimeArcSetup-1.4.0.exe` — 15,062,205 bytes
- SHA-256: `59c78f4e13be5f82e5fd44a0c7bffa13fb26c46f70b076a1d535af2d44a5074b`
  (also in `SHA256SUMS.txt` on this release)

Verify in PowerShell:

```powershell
Get-FileHash .\TimeArcSetup-1.4.0.exe -Algorithm SHA256
```

Installed `TimeArc.exe`: 5,557,238 bytes, file/product version `1.4.0.0`,
SHA-256 `077f77c8d253fe4d526eef191d8bc190fe47364ba34ad82505daa56b2d0289ec`
(also in `build-info.json`; matches the frozen build).

Requires Windows 10/11 x64. Per-user install under
`%LOCALAPPDATA%\Programs\TimeArc`, no administrator prompt. If WebView2 is
missing, the installer runs the included signed Microsoft Evergreen
bootstrapper (internet needed for that step). History and settings are kept on
upgrade and uninstall; data lives in `%LOCALAPPDATA%\TimeArc`.

## What's new

- **Automatic daily backups** — once per local day the supervisor writes
  `backups\auto-usage-<date>-<time>.db`; the newest 14 automatic copies are
  kept and manual `usage-*.db` backups are never pruned. Failure is logged and
  retried; clock changes do not repeat a backup. Toggle in Settings → Data.
- **One-click, hash-verified updates** — the supervisor checks
  `https://api.github.com/repos/solai577/timearc/releases/latest` at most once
  every 24 hours (on by default; toggle in Settings → Updates; **Check now**).
  The dashboard shows an update banner and **Install update**. The supervisor
  downloads the installer and `SHA256SUMS.txt` from the release, requires a
  matching SHA-256 (installer ≤ 100 MB, GitHub asset hosts only), quits, runs
  the installer silently, logs the exit code, and relaunches only on success.
  The update check is the **only** outbound request the app makes.
- **Limit notifications + observability** — tray notifications are registered
  through a notifier hook; **Send test notification** in Usage Limits confirms
  they work; test and limit-reached alerts log `notification shown: … ok=True`.
- **Sample day is opt-in** — a fresh database starts empty (0 sessions) and is
  never auto-seeded. **Load a sample day** adds five clearly labelled demo
  sessions in the past; **Remove sample** deletes only those rows.
- **Local API hardening** — every request enforces a `Host` allowlist
  (`127.0.0.1:<port>` / `localhost:<port>`), an `Origin` allowlist, JSON
  content type on POST, a 65,536-byte body limit, no CORS headers, and explicit
  4xx JSON validation errors. Oversized/malformed requests reject cleanly and
  leave state untouched.
- **Inbox Cleaner placeholder removed** — `#/inbox` falls back to Dashboard;
  copy no longer claims "no network calls" (the single update check is
  disclosed with its toggle).
- **Signing-ready build** — `build.ps1` accepts a certificate
  (`TIMearc_SIGN_THUMBPRINT` or `TIMearc_SIGN_PFX` + password), signs and
  verifies with Authenticode, fails fast on bad signing config, and writes
  `release\build-info.json`. No certificate was configured for 1.4.0, so
  `SIGNED=no` and `signed: false`. See `docs/SIGNING.md`.
- **Public project infrastructure** — MIT license, privacy/security policy,
  landing page (`site/`), release scripts (`tools/publish_release.ps1`,
  `tools/publish_site.ps1`) and these release notes.

## Fixed during the 1.4.0 test cycle

- **Updater apply helper hung in the windowed supervisor.** The first 1.4.0
  build started the helper with `CREATE_NO_WINDOW | DETACHED_PROCESS`; in the
  console-less windowed supervisor `cmd.exe` started but hung on its first
  external command, so the downloaded installer never ran. The helper now uses
  `CREATE_NO_WINDOW` with explicit `DEVNULL` stdin/stdout/stderr and no
  `DETACHED_PROCESS`; a `pythonw.exe` regression test covers it. The release
  was rebuilt (final build; installer hash above); the end-to-end update test
  then passed 50/50.

## Verification (2026-12-26)

All checks ran on the final build (installed `TimeArc.exe` SHA-256
`077f77c8…89ec`, installer SHA-256 `59c78f4e…5074b`) on Windows 11 x64 unless
noted. The first 1.4.0 build was used for tests that did not touch the changed
updater-spawn code, and those surfaces were re-verified where noted.

| Area | Result |
| --- | --- |
| Unit tests (`python -m unittest discover -s tests -v`) | **116/116 OK** (58.1 s) |
| Silent upgrade over 1.3.1 | PASS — ProductVersion `1.4.0.0`; 2,732 sessions / 132,152 s / 22 days preserved; existing `tracker_runs` unchanged; settings gained only `auto_backup=1`, `auto_update_check=1`; `StartupTask=1` and startup shortcut unchanged |
| Real WebView2 dashboard walkthrough (installed app, real pointer clicks) | **31/31**, 0 runtime/console errors, 265 requests all to `127.0.0.1`, 0 external |
| Empty-data sandbox walkthrough | **26/26**, 0 errors; first-run dashboard empty with `Load a sample day`; 112 requests all local |
| Local API + security fuzz | **65/65**; forged Host/Origin → 403, wrong Content-Type → 415, HTTP/1.0 no-Host → 403, 65,537-byte body → 413; state unchanged after rejects |
| Real tray menu (menu rects + hover + injected clicks) | **20/20** — Open, Stop monitoring, Start monitoring, Backup now, Open data folder, Quit |
| Windows session-end (`WM_QUERYENDSESSION`/`WM_ENDSESSION`) | **11/11** — handler blocked 2,620 ms until cleanup finished; `open_runs 1→0`; meta stopped; no processes left; port closed |
| Auto-backup live | PASS — `auto-usage-20261226-095309.db` integrity `ok`, 2,732 sessions; same-day relaunch created no second copy |
| Notifications live | **10/10** — test notification and a 1-second live limit alert both logged `notification shown: … ok=True`; limit removed and table restored |
| Updater end-to-end (installed 1.4.0 → local test 1.4.1 → reinstall 1.4.0) | **50/50** — real click on **Install update** → HTTP 200 → hash verified → helper `installer exit=0` → 1.4.1 relaunched healthy → history preserved → final 1.4.0 reinstall with matching hash; test feed on loopback only, never published |
| Physical sign-out gate (real owner sign-out) | **PASS** — at 12:07:36 `Windows session is ending; closing TimeArc cleanly` → `quit requested (session-end)` → `TimeArc stopped` in 355 ms; open run closed, no session spans the 56 s gap; after sign-in the startup shortcut relaunched supervisor + tracker healthy; DB integrity `ok` (2,762 sessions / 124,483 s / 22 days) |
| Uninstall / reinstall / final installed state | **40/40** checks PASS — silent uninstall removed the app, the Start-menu folder, the startup and desktop shortcuts and the HKCU uninstall entry while keeping history and backups in `%LOCALAPPDATA%\TimeArc`; silent reinstall restored 1.4.0 with the startup shortcut; final read-only state: 2,776 sessions / 125,051 s / 22 days, 91 coverage runs (0 open), integrity `ok`, 0 invalid rows |
| Clean-machine VM install (fresh Windows 11 VM) | **Skipped — not verified.** The Windows 11 evaluation ISO download reached 427.79 MiB of 7,844 MiB at ~0.30 MiB/s (about 6.8 h remaining) and was stopped; no VM was created |
| Published release + landing page live checks | Pending — verified immediately after publishing |

## Not verified / known limits

- **Unsigned:** no Authenticode signature on the installer or `TimeArc.exe`;
  SmartScreen may warn. No reputation exists for this binary.
- **Physical Modern Standby sleep** was not separately re-exercised on 1.4.0;
  the sign-out path above passed on the real instrumented Windows session-end
  messages. Synchronous cleanup runs inside `WM_ENDSESSION`; behavior on a real
  sleep was verified for 1.3.1 and the cleanup code path is the same.
- **Clean-machine install was not verified.** No fresh Windows 11 VM could be
  built: the evaluation ISO download reached 427.79 MiB of 7,844 MiB at about
  0.30 MiB/s and was stopped after ~23 minutes. Installing on a clean Windows
  machine without WebView2 (and the included bootstrapper path) remains
  untested.
- **Notification visual:** Windows accepted both notifications
  (`Shell_NotifyIconW` returned TRUE, logged `ok=True`, alert visible in
  `/api/tray`), but in this Windows session the OS did not paint a visible
  toast/balloon in the captured desktop screenshots (Focus Assist/notification
  settings); delivery to Windows was verified programmatically, not visually.
- **No blocking:** limits are notifications only.
- **Websites from tab titles only** (Chrome/Edge); no URL/page-content access.
- **5-second sampling** undercounts very brief window switches; idle after
  2 minutes; no tracking before sign-in; Windows 10/11 x64 only.
- **Automated tests do not cover** real WebView2 clicks, tray menus, Windows
  notification visuals, physical sleep/sign-out or VM installation; those were
  verified live as above (or listed here when not).
- **No auto-update for 1.0-style feed changes beyond GitHub Releases**; update
  verification trusts GitHub account/release integrity plus SHA-256 in
  `SHA256SUMS.txt` (no signature chain).

## Privacy and security

TimeArc keeps history in `%LOCALAPPDATA%\TimeArc`. No account, no telemetry,
no analytics. The only outbound request is the update check described above
(`User-Agent: TimeArc/1.4.0`), on by default at most once a day and toggleable
in Settings → Updates. See `PRIVACY.md`, `SECURITY.md` and `docs/SIGNING.md`.

## License

MIT — Copyright (c) 2026 solai.
