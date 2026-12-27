# TimeArc 1.3.1 — release notes

Released 2026-12-25. This patch release fixes what customer-style testing of
1.3.0 found (empty-data dead ends, malformed API requests, tracker recovery)
and closes a real sleep/session-end gap found in the log of 2026-12-24.

Raw logs, screenshots, failing attempts and harness scripts from that test
cycle are kept in a local, non-public evidence folder outside this repository;
the log filenames cited below refer to those local runs.

## Installer

- `TimeArcSetup-1.3.1.exe` — 15,042,354 bytes
- SHA-256: `612f5997ed4b4e901600c1c804c4dba9a27144453829dc6ba67465588964468c`
  (also in `release\SHA256SUMS.txt`)
- Frozen `dist\TimeArc\TimeArc.exe` and installed
  `%LOCALAPPDATA%\Programs\TimeArc\TimeArc.exe` match:
  5,538,508 bytes, SHA-256
  `9e2da8e2b1bfb442bca4c5aa8d313f2e2f60ea5ab1aca751fb0c4274b171f36e`
- Installed file/product version: `1.3.1.0`.
- Final artifact is **build d** (fourth 1.3.1 build; see the build log in the
  local test archive): `Ran 61 tests in 41.749s`, `OK`, `Frozen app, tracker,
  and dashboard HTTP checks passed.`
- Per-user upgrade over 1.3.0 in place; history, settings and startup state
  are kept. `[InstallDelete]` still replaces `_internal`, so stale modules
  (e.g. `PIL`) do not linger.

## What changed

### 1. Windows session-end cleanup now finishes before the handler returns (build d)

The 1.3.0 release claimed clean session-end handling, but the live log of a
real Modern Standby sleep on 2026-12-24 showed otherwise:

```
2026-12-24 21:57:51,142 INFO Windows session ending (query); allowing shutdown
2026-12-24 21:57:51,144 INFO Windows session ended; stopping TimeArc
2026-12-24 21:57:51,145 INFO Windows session is ending; closing TimeArc cleanly
2026-12-24 21:57:51,146 INFO quit requested (session-end)
```

Nothing after `quit requested (session-end)` — no `stopping TimeArc
(session-end)`, no `TimeArc stopped`, no runtime cleanup. The System log has
`Kernel-Power` event 42 at `2026-12-24 21:57:53` ("The system is entering
sleep. Sleep Reason: Application API"), and the next `app.log` line is the
13:56:12 auto-start on 2026-12-25. Cause: `WM_ENDSESSION` started cleanup on a
background thread and returned; Windows suspended/ended the process before
that thread did its work.

Fix:
- `desktop\tray.py` calls `ctrl._session_end()` synchronously inside the tray
  window procedure for `WM_ENDSESSION`.
- `TrayController.stop()` removes the notification-area icon inline when it is
  called on the tray thread (the process may exit before a posted stop message
  is handled).
- `desktop\launcher.py` `request_quit(reason, inline=True)` runs `cleanup()`
  inline for `session-end`, so stopping the tracker, closing the window child,
  closing the server, deleting `runtime.json` and removing the tray icon all
  complete inside the `WM_ENDSESSION` handler.

Tests added in `tests\test_desktop.py`:
- `test_session_end_messages_invoke_cleanup_callback` — sends `WM_ENDSESSION`
  with synchronous `SendMessageW`; the callback sleeps 0.4 s and the test
  proves `SendMessageW` returns only after the callback finished.
- `test_session_end_callback_can_stop_tray_inline_without_deadlock` — calls
  `tray.stop()` from inside the session-end callback through
  `SendMessageTimeoutW` and verifies no deadlock.

Observed on the installed build d (`session-end-build-d.log`): with the
dashboard window open, `WM_QUERYENDSESSION` returned `1` in 1 ms;
`WM_ENDSESSION(TRUE)` sent with `SendMessageTimeoutW` returned after
**1,937 ms**; TimeArc.exe processes were gone **2,599 ms** after the send;
`runtime.json` was removed and port 8787 closed; the open `tracker_runs` row
closed at its last heartbeat, the last session ended at that heartbeat, and
meta became `tracker_pid=""`, `state="stopped"`. At the instant TimeArc.exe
reached zero, two WebView2 children were still exiting; the next check showed
none.

### 2. Tracker watchdog

- The supervisor's `tracker_watchdog` thread checks `server.supervise_tracker()`
  every 2 s while monitoring is on. A dead tracker is respawned; a live tracker
  whose heartbeat went stale (or never wrote its first heartbeat within
  `TRACKER_START_TIMEOUT`) is replaced. After a restart the delay is 8 s.
- Monitoring stopped on purpose (`collect_enabled="0"`) is never respawned.
- A restart opens a new `tracker_runs` coverage run.
- Tests: `test_supervise_tracker_respawns_killed_tracker_and_closes_coverage`,
  `test_supervise_tracker_never_respawns_while_monitoring_is_stopped`,
  `test_supervise_tracker_replaces_live_tracker_with_stale_heartbeat`,
  `test_supervise_tracker_leaves_fresh_starting_tracker_alone`.
- Seen live in the empty-sandbox run: after the UI select restored a 5 s
  sample interval while the tracker was still sleeping on the temporary 300 s
  interval, the supervisor logged `tracker watchdog restarted tracker (pid
  14608)`.

### 3. Orphaned dashboard window adoption

- If a dashboard `--window` child is still open when a supervisor starts (for
  example after the supervisor crashed or was killed), `ensure_window()` now
  adopts the existing `--window --port N` process instead of launching a
  second window on the same WebView2 profile, focuses it, and closes it again
  on Quit/session end (`_AdoptedWindow` in `desktop\launcher.py`).

### 4. Input validation on the local API

Malformed or unknown input is now rejected with an explicit 4xx and an error
message instead of being accepted, ignored or crashing into a 500:

- `GET /api/summary`, `/api/pomodoro`, `/api/export.csv`: `date must be
  YYYY-MM-DD`; `/api/calendar`: `month must be YYYY-MM`.
- Unknown routes and traversal paths return 404 (`Not found`).
- `POST /api/settings`: body must be a JSON object; empty body / `{}` returns
  `400 "No settings provided"`; unknown keys return `Unknown setting: <key>`;
  `sample_interval`/`idle_threshold` must be integers 1..3600;
  `collect_enabled` must be boolean-like; `week_start` must be `monday` or
  `sunday`.
- `POST /api/limits`, `/api/categories`, `/api/pomodoro`, `/api/startup`: type,
  range and required-field checks with 400 responses.
- Tests: `test_invalid_posts_are_rejected_with_4xx_and_state_stays_intact`,
  `test_valid_settings_and_limits_still_work`.
- Installed build d API fuzz (`api-fuzz.log`): **22/22** checks returned the
  expected status; before/after state unchanged (tracker PID 14208 online,
  `collect_enabled=1`, limits 0, 0 fails, 0 warnings).

### 5. Empty-data UI fixes

Found by the 1.3.0 empty walkthrough (`empty-first.log`, 22/25; three real
failures) and re-verified on build d (`empty.log`, 25/25):

- **Add limit with no tracked apps**: the modal used to show a select whose
  only entry was "No tracked apps yet" (a dead end). With zero tracked apps it
  now renders a free-text `#limitAppName` field (`e.g. YouTube`), and the typed
  limit saves, renders 0% used and can be removed.
- **Categories with no data**: the empty App rules panel now explains
  `Nothing to re-categorise yet — Apps and websites you use will show up here
  so you can move them to another category.` alongside the zeroed category
  cards and `No activity yet`.
- **Websites with no data**: shows `No websites recognised yet — Open YouTube,
  GitHub or any known site in your browser and it will appear here.` with the
  0 counters.

## Verification performed (installed build d unless noted)

- **Unit tests**: 61 tests pass (`Ran 61 tests in 41.749s`, `OK`) inside
  `build.ps1`; 54 in 1.3.0. New tests cover synchronous session-end, tracker
  watchdog recovery, API validation, and the returns-false/paused watchdog
  behavior.
- **Build**: `build.ps1` completed all six steps; frozen app/tracker/dashboard
  HTTP checks passed; installer and SHA-256 as listed above.
- **Install**: silent install returned 0; installed exe version `1.3.1.0` and
  SHA-256 match `dist\TimeArc\TimeArc.exe` (5,538,508 bytes); no `PIL` folder;
  Startup shortcut points at the installed exe with `--background`;
  `HKCU\Software\TimeArc\StartupTask = 1`.
- **Customer walkthrough in the real WebView2 window** (`run3.log`,
  `results.json`): **19/19** checks, `runtimeErrors=0`; 153 requests, all to
  `127.0.0.1:8787`, `external=0`, 1 inline data URI. Covers sidebar switch
  stop/start, stopped banner, Settings switch sync, Backup, startup
  Disable/Enable (shortcut removed and recreated with correct target/args),
  Fix Problems rerun and tracker restart (new PID), stopped-state Fix Problems,
  banner **Start monitoring** (toast `Monitoring started`), reload, offline
  audit, 390 px mobile with zero horizontal overflow, zero console/runtime
  errors. Screenshots: `webview-1.3.1/01..09-*.png`.
- **Empty-data walkthrough** (`empty.log`, `results.json`): **25/25**,
  `failedRequests=[]`, `runtimeErrors=0`; 123 requests all to
  `127.0.0.1:18990`, `external=0`, `badStatus=0`. Starts from a fresh sandbox
  DB with the seeded demo day, removes the sample, deletes all history, then
  visits every page with zero data. Because the test PC was in active use, the
  harness temporarily set `sample_interval=300` and restarted the tracker
  before deleting history, so the emptied DB stayed at 0 sessions; after the
  reload/mobile checks it saved the UI interval select to 10 s and back to 5 s.
  That is test-environment setup, not app behavior.
- **Tray menu** (`tray-build-d-final.log`): real Win32 popup opened via the
  tray icon callback; each item's rectangle was read with `GetMenuItemRect`,
  hover highlight confirmed with `GetMenuState(MF_HILITE)`, then clicked with
  injected mouse down/up: Open TimeArc (window + 6 WebView2, CDP target
  reachable), Stop monitoring (`collect_enabled=0`, tracker process gone,
  health stopped), Start monitoring (`collect_enabled=1`, new tracker PID),
  Backup data now (new `usage-20261225-145521.db`, 536,576 bytes), Open data
  folder (`TimeArc - File Explorer` opened, closed via `WM_CLOSE`), Quit
  TimeArc (TimeArc.exe empty, `runtime.json` removed, port 8787 closed, log
  `quit requested` → `stopping TimeArc` → `dashboard window closed` →
  `TimeArc stopped`).
- **Session-end** (`session-end-build-d.log`): see section 1.
- **Database invariants** after all tests: 2,506 sessions across 21 days
  (2,501 tracker / 115,871 s, 5 demo); 0 bad durations, 0 local-day
  mismatches, 0 overlapping session pairs, 0 cross-midnight tracker sessions;
  62 `tracker_runs`, 0 open, 0 invalid; last run id 62 ended at its last
  heartbeat (14:55:26); `meta.state="stopped"`, `meta.tracker_pid=""`;
  `sessions_repaired="1"`.
- **Zero processes on quit**: after tray Quit and after session-end there are
  no `TimeArc.exe` processes, no TimeArc-spawned `msedgewebview2.exe`
  processes, no `runtime.json` and port 8787 is closed.

## Known limitations and things not verified

- Unsigned build: SmartScreen may warn on first run. x64 only.
- Website detection remains title-based; no URL or page content is read.
- WebView2 bootstrapper still needs internet access when the runtime is
  missing; a clean Windows 10/11 machine without WebView2 has **not** been
  tested in this round.
- Code signing has not been done.
- A complete real sign-in → all-day → sign-out/restart cycle was **not** run on
  build d. Session-end was exercised with real `WM_QUERYENDSESSION` /
  `WM_ENDSESSION` messages sent to the hidden tray window, including a
  synchronous `SendMessageTimeoutW` that proves the handler blocks until
  cleanup finishes; a physical Modern Standby sleep/lid-close was not repeated
  after the fix.
- Replacing a hung tracker is covered by unit tests (stale heartbeat mocked),
  not by freezing a real tracker process.
- Orphaned-window adoption is implemented and documented but has no automated
  test and was not reproduced live.
- Earlier build-b API fuzz: 21/22 was observed in the session because an empty
  `POST /api/settings` body returned 200; that build's raw log was overwritten
  before it could be preserved. The fix is re-verified in the preserved build-d
  `api-fuzz.log` (22/22, empty body → 400 `No settings provided`).
- The empty-data walkthrough ran on an actively used PC with the 300 s
  sampling setup described above, not on an idle test machine. Failed attempts
  (active-PC mismatch, harness-canceled font/settings requests, expired-toast
  read) are preserved in the local test archive.
- Tray attempt 1 and 2 logs/scripts are preserved; clicks were ultimately
  verified through real menu rectangles and hover highlight because fixed
  offsets with very short hover timing missed items while the PC was in use.
- Time before the tracker first started (or while monitoring was off, the app
  was not running, or not signed in) cannot be reconstructed; it is shown as
  partial coverage rather than hidden.
- An open dashboard window is rendered by WebView2, so its memory footprint is
  much larger than the background supervisor's; closing the window releases
  those processes.
