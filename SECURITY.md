# Security policy

## Reporting a vulnerability

Please report security problems **privately** through GitHub Security
Advisories:

1. Open `https://github.com/solai577/timearc/security/advisories`.
2. Click **Report a vulnerability** and describe the issue, affected version
   and reproduction steps.

Do not open a public issue for an unfixed vulnerability, and do not attach
your personal `usage.db` (it contains window titles). This project has no
dedicated security email; GitHub Security Advisories are the only reporting
channel.

Supported versions:

| Version | Supported |
| --- | --- |
| 1.4.0 | Yes (current release) |
| 1.3.1 and older | No |

## Design assumptions

- **Single-user desktop app.** TimeArc runs in your own Windows session and
  stores data under `%LOCALAPPDATA%\TimeArc`. It does not attempt to protect
  data from other processes running as your user or from administrators; use
  Windows file permissions/disk encryption for that.
- **Local API is loopback-only and unauthenticated by design.** Any local
  process (and any web page that can reach loopback in your browser) must be
  prevented from abusing it; see the hardening below. The API is not intended
  to be exposed to a network.
- **The installer is unsigned in 1.4.0.** Verify the SHA-256 of the downloaded
  installer against `SHA256SUMS.txt` on the release page before running it.
  SmartScreen may warn because the build has no Authenticode signature.

## Local API hardening (1.4.0)

The dashboard is served by a small HTTP server on `127.0.0.1` (first free port
from 8787) implemented with Python's standard library. Every request passes
these checks before any state is read or changed:

- **Loopback bind only** — `127.0.0.1`; no LAN or public interface.
- **Host allowlist** — `Host` must be `127.0.0.1:<port>` or `localhost:<port>`
  (exact port); missing/forged hosts are rejected with `403`. This blocks DNS
  rebinding.
- **Origin allowlist** — a present `Origin` must be
  `http://127.0.0.1:<port>` or `http://localhost:<port>`; any other origin is
  rejected with `403`.
- **POST content type** — must be `application/json` (parameters allowed);
  otherwise `415`.
- **Body limit** — request bodies are capped at 65,536 bytes; larger bodies are
  rejected with `413` after being read/discarded safely. Rejected requests
  still drain a bounded amount of body so clients get a clean JSON error
  instead of a connection reset.
- **No CORS headers** — cross-origin browser reads are not granted.
- **Input validation** — malformed dates/months, non-object or empty bodies,
  unknown setting keys, out-of-range values and malformed limits/categories/
  Pomodoro/startup payloads return explicit `4xx` JSON errors and leave state
  unchanged. Unknown paths and traversal attempts return `404`.
- **No authentication token** — anything with access to your local loopback
  port can call the API, including `/api/quit` and `/api/update/install`; close
  untrusted local programs/sites if you are concerned.

The real installed 1.4.0 build was exercised with an API fuzz harness (65/65
checks) covering forged Host headers, evil origins, wrong content types, raw
HTTP/1.0 requests without Host, oversized bodies, malformed values and state
preservation after rejects.

## Update integrity

- Update metadata comes only from
  `https://api.github.com/repos/solai577/timearc/releases/latest` (HTTPS). Only
  asset URLs on `github.com`, `objects.githubusercontent.com` or
  `api.github.com` are accepted; an installer asset must be named
  `TimeArcSetup-<major>.<minor>.<patch>.exe`.
- **SHA-256 is mandatory.** Before installing, the supervisor downloads
  `SHA256SUMS.txt`, finds the line for the installer and computes the
  installer's SHA-256. A missing entry, download failure or hash mismatch
  deletes the download and refuses installation. Installers larger than 100 MB
  are rejected.
- The apply helper starts only after verification, runs the installer silently
  (`/VERYSILENT /SUPPRESSMSGBOXES /NORESTART`), logs the exit code next to the
  download, relaunches only on exit code 0, and deletes itself.
- Update downloads use `User-Agent: TimeArc/<version>`; the only exception to
  HTTPS is a loopback-only `TIMearc_UPDATE_FEED_URL` override for local tests.
- **Not a substitute for code signing.** There is no signature or public-key
  chain on the downloaded installer; GitHub account security and the release
  page's `SHA256SUMS.txt` are trusted. If your GitHub release/account were
  compromised, an attacker could publish a matching sums file. Enable 2FA on
  the GitHub account and treat release access as sensitive. Code signing is
  planned for a future release (the build pipeline is signing-ready; see
  `docs/SIGNING.md`).

## Windows session and process model

TimeArc runs a lightweight supervisor (`TimeArc.exe --background`), a tracker
child (`--tracker`) and an on-demand WebView2 dashboard child (`--window`).
Monitoring can be stopped to unload the tracker. Quit paths and Windows
session-end (`WM_QUERYENDSESSION` / `WM_ENDSESSION`) run cleanup synchronously
inside the handler so the tracker, window children, tray icon, `runtime.json`
and server are torn down before Windows ends the process. The dashboard window
uses an isolated WebView2 profile under `%LOCALAPPDATA%\TimeArc\WebView2`.

## Release verification

Every release's evidence summary (unit tests, installed-app checks, hashes and
the list of anything not verified) is in `docs/RELEASE-<version>.md`; release
artifacts and `SHA256SUMS.txt` are attached to GitHub Releases.
