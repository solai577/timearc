# Changelog

All notable changes to TimeArc are listed here. Versions follow
`MAJOR.MINOR.PATCH`; installers are named `TimeArcSetup-<version>.exe` and
published on GitHub Releases with `SHA256SUMS.txt`.

## [1.4.0] — 2026-12-26 — "Publish Edition"

Public source release (MIT), landing page and signing-ready build pipeline.

### Added

- **Automatic daily backups** — `backups\auto-usage-<date>-<time>.db` written
  once per local day by the supervisor; the newest 14 automatic copies are
  kept; manual `usage-*.db` backups are never pruned. Toggle in Settings →
  Data. Failures are logged and retried without crashing or raising.
- **One-click, hash-verified updates** — `updater.py`: checks
  `https://api.github.com/repos/solai577/timearc/releases/latest` at most once
  per 24 hours (on by default; toggle in Settings → Updates; **Check now**).
  Shows release notes and an **Install update** button; downloads the
  installer and `SHA256SUMS.txt` from the release, verifies SHA-256 (mandatory,
  installer ≤ 100 MB, GitHub asset hosts only), quits, runs the installer
  silently via a helper script, logs the exit code, and relaunches only on
  success. Update checks are the only outbound request the app makes.
- **Notification hook and observability** — the tray registers a notifier with
  the server; **Send test notification** in Usage Limits; notifications for
  test and limit-reached alerts are logged with `ok=True/False`; Fix Problems
  reports notification availability.
- **Signing-ready build pipeline** — `build.ps1` supports
  `TIMearc_SIGN_THUMBPRINT` or `TIMearc_SIGN_PFX` (+ password) with
  `signtool` and Authenticode verification, fails fast on invalid signing
  config, and writes `release\build-info.json` (`signed`, SHA-256s, size,
  UTC build time). 1.4.0 itself is unsigned (`signed: false`).
- **Public repository, landing page and release scripts** — MIT license,
  privacy/security docs, GitHub Pages landing page (`site/`),
  `tools/publish_site.ps1`, `tools/publish_release.ps1`, and release notes.
- **Sample day is now opt-in** — a brand-new database starts empty (0
  sessions) and is never auto-seeded. **Load a sample day** adds exactly five
  past-only demo sessions (`source='demo'`), anchored yesterday near midnight;
  **Remove sample** deletes only those rows. Settings always shows the sample
  data state.
- **Dashboard Updates card** — current version, automatic update-check toggle,
  **Check now**, **Install update**, release notes link, last-check status.
- **`GET /api/update`**, **`POST /api/update/check`**,
  **`POST /api/update/install`**, **`POST /api/data/add-demo`**,
  **`POST /api/notify-test`**.
- **Summary additions** — `totalSessions` and `backup` (`auto`, `lastTs`,
  `lastName`).

### Changed

- **Local API hardening** — every request enforces a `Host` allowlist
  (`127.0.0.1:<port>` / `localhost:<port>`), an `Origin` allowlist for present
  origins, `Content-Type: application/json` on POST, a 65,536-byte body limit,
  and explicit `4xx` JSON validation errors; no CORS headers. Rejected bodies
  are drained (bounded) so clients get JSON instead of a reset connection.
- **Settings whitelist** accepts `auto_backup` and `auto_update_check`
  (default on; boolean-like strings normalized; invalid values rejected).
- **Supervisor background jobs** — auto backup (starting at launch, then every
  30 minutes) and update check (starting at launch unless
  `TIMearc_DISABLE_UPDATE_CHECK=1`, then every 6 hours) run as daemon threads
  and are joined during cleanup.
- **Inbox Cleaner page removed** — it was an unimplemented placeholder; `#/inbox`
  now falls back to the Dashboard.
- **Copy corrected** — the app no longer claims "no network calls"; the single
  update check is disclosed with its toggle.
- **Updater apply helper spawn fix** — the helper is started with
  `CREATE_NO_WINDOW` and explicit `DEVNULL` stdin/stdout/stderr (no
  `DETACHED_PROCESS`), fixing a hang on the helper's first external command in
  the console-less windowed supervisor; covered by a `pythonw.exe` regression
  test. This fix is the only functional difference between the first and final
  1.4.0 builds.

### Fixed

- Automatic backups do not repeat or loop if the system clock moves backwards
  or across midnight.
- Update checks are rate-limited across clock changes (24-hour gate uses
  absolute elapsed time) and keep the last known good release state when a
  later check fails.

## [1.3.1] — 2026-12-25

- Windows session-end cleanup now runs synchronously inside the
  `WM_ENDSESSION` handler (stop tracker/window/server, remove tray and
  `runtime.json`) so Windows cannot suspend the process mid-cleanup; verified
  on real sleep/sign-out.
- Tracker watchdog respawns a dead or stale tracker while monitoring is on,
  opening a new coverage run; never respawns when monitoring is stopped.
- Orphaned dashboard window adoption after a supervisor crash.
- Input validation on the local API (dates, months, settings, limits,
  categories, Pomodoro, startup): explicit 4xx JSON errors and unchanged state
  on malformed requests.

## [1.3.0] — 2026-12-24

- Background supervisor + lazy WebView2 dashboard window; closing the window
  unloads WebView2.
- Monitoring switch (sidebar, Settings, tray) unloads the tracker and survives
  restarts and sign-in.
- Native Win32 tray icon/menu and synchronous session-end handling; clean quit
  removes all processes and `runtime.json`.
- Fix Problems diagnostics page.

## [1.2.0] — 2026-12-24

- More accurate tracking across window switches, idle periods, sleep, midnight
  and restarts; missing coverage is explained instead of shown as `0s`.
- One-time history repair; reliable "Start with Windows" across upgrades and
  broken shortcuts.

## [1.1.0] — 2026-11-02

- First packaged desktop release: per-user Windows installer carrying its own
  Python runtime, native WebView2 window, no developer tools required.
