# TimeArc privacy

TimeArc is local-first. Your screen-time history stays on your PC.

## What TimeArc stores

Everything lives in `%LOCALAPPDATA%\TimeArc`:

| Path | Contents |
| --- | --- |
| `usage.db` | SQLite database: tracked sessions (app name, process, window title, inferred website, category, start/end, seconds), limits, categories, Pomodoro sessions, settings and internal bookkeeping |
| `backups\` | SQLite snapshots (`usage-*.db` manual, `auto-usage-*.db` automatic daily; the newest 14 automatic copies are kept) |
| `logs\app.log` | Local launcher, server and tracker log |
| `WebView2\` | Isolated WebView2 profile used by the dashboard window |
| `runtime.json` | Port and supervisor PID of a running instance; removed on quit or sign-out |

Window titles can contain sensitive text (document names, page titles, search
terms). They are stored only in your local `usage.db` and are never uploaded.
TimeArc does not read page content, URLs or keystrokes — only the foreground
window's process name and title, sampled every 5 seconds (configurable).

## What leaves your PC

**Nothing is uploaded.** There is no account, no analytics, no crash reporting
and no telemetry, and the dashboard never makes outbound requests itself.

The **only** outbound request TimeArc makes is the update check, from the
background supervisor process:

- **Endpoint:** `https://api.github.com/repos/solai577/timearc/releases/latest`
  (GitHub's public REST API).
- **User-Agent:** `TimeArc/1.4.0`.
- **When:** on supervisor start and at most once every 24 hours while automatic
  update checks are on. **Automatic update checks are on by default** and can be
  turned off in **Settings → Updates → Check for updates automatically**
  (`auto_update_check`). **Check now** triggers the same request on demand.
- **What GitHub can see:** your IP address and the standard HTTP request
  metadata any HTTPS request exposes (plus the `TimeArc/1.4.0` user agent).
  No history, usage data, identifiers or settings are sent.
- **If an update is available:** the check only reads release metadata and
  notes. No file is downloaded until you click **Install update**. Then the
  supervisor downloads the installer and `SHA256SUMS.txt` from that release's
  GitHub asset URLs and verifies the installer's SHA-256 against the sums file
  before running it. Installation requires the hash to match; otherwise the
  download is deleted and nothing runs.
- The update feed is restricted to HTTPS on GitHub hosts. An http URL is
  allowed only for a local loopback override (`TIMearc_UPDATE_FEED_URL`) used
  for testing.

The app's installer may run Microsoft's signed WebView2 Evergreen bootstrapper
only when the WebView2 Runtime is missing; that bootstrapper downloads
Microsoft's runtime as described in Microsoft's own privacy statement.

## Landing page

The TimeArc landing page (`https://solai577.github.io/timearc/`, source in
`site/`) is a static site with no analytics, no cookies, no third-party
scripts, no CDNs and no external fonts. Its only JavaScript request is to
GitHub's public releases API (`https://api.github.com/repos/solai577/timearc/releases/latest`)
to show the current download link, version, size and checksum; if that request
fails or is blocked, the page keeps a plain GitHub Releases fallback link.
GitHub Pages, like any web host, keeps standard server access logs.

## Your choices

- **Stop monitoring:** Settings → Monitoring (or the tray menu) stops the
  tracker; nothing is recorded until you start it again. History is kept.
- **Export:** Settings → Data → **Export CSV** saves a copy of your data.
- **Delete history:** Settings → Data → **Delete all history** wipes sessions
  and Pomodoro records (`POST /api/data/reset`). **Remove sample** deletes only
  the demo rows.
- **Delete everything:** quit TimeArc and delete `%LOCALAPPDATA%\TimeArc`.
  Uninstalling removes the app and shortcuts but intentionally keeps this
  folder; delete it yourself if you want the history gone.
- **Turn off update checks:** Settings → Updates → **Check for updates
  automatically** off. With it off, the app makes no outbound requests at all.
- **Block it at the firewall/network level:** the app works offline; only an
  update check or update install needs the network.

## Contact

Questions or privacy concerns: open a GitHub issue at
`https://github.com/solai577/timearc/issues`. Please do not include personal
data (window titles, logs with sensitive names) in a public issue.
