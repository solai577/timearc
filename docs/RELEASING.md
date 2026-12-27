# Releasing TimeArc

This checklist covers building, verifying, tagging and publishing a TimeArc
release, plus deploying the landing page. Everything is manual and local; there
is no CI pipeline. Full evidence from the 1.4.0 test cycle lives in a separate,
gitignored evidence folder outside the public repository.

## 1. Prepare

1. Bump the version everywhere (a single release commit):
   - `desktop/paths.py` — `VERSION`
   - `installer/TimeArc.iss` — `MyAppVersion`, `VersionInfoVersion`, output
     filename
   - `installer/version_info.txt` — `filevers`, `prodvers`, `FileVersion`,
     `ProductVersion`
   - `desktop/AssemblyInfo.cs` and `desktop/TrayAssemblyInfo.cs` (legacy
     source-tree helpers; not shipped by the installer)
   - `docs/RELEASE-<version>.md`, `CHANGELOG.md`, `README.md` download hash
     and version, `site/index.html` fallback version, `site/app.js` fallback
2. Update `docs/RELEASE-<version>.md`: changes, verification numbers, artifact
   sizes and SHA-256 hashes, unsigned/signed status, and an explicit list of
   anything not verified.
3. Confirm `docs/SIGNING.md` instructions match `build.ps1`. If no code-signing
   certificate is configured, the build is **unsigned**; say so plainly in the
   release notes, README and landing page. Never describe a build as signed
   unless `release\build-info.json` has `"signed": true` and
   `Get-AuthenticodeSignature` returns `Valid` for both the installer and
   `TimeArc.exe`.

## 2. Build and verify

```powershell
py -3.13 -m unittest discover -s tests -v
powershell -ExecutionPolicy Bypass -File .\build.ps1
Get-Content .\release\build-info.json
Get-Content .\release\SHA256SUMS.txt
```

`build.ps1` runs the unit tests, freezes the app, self-checks the frozen app
and tracker, compiles the installer with Inno Setup, optionally signs when
`TIMearc_SIGN_*` is configured, writes `release\SHA256SUMS.txt` and
`release\build-info.json`, and prints `SIGNED=yes|no`.

Before publishing, verify on a real installed build:

- Silent install over the previous version (history, settings, startup state
  and `tracker_runs` preserved); installed `TimeArc.exe` version and SHA-256
  match `build-info.json`.
- Real WebView2 dashboard walkthrough, API/security fuzz, tray menu, session-end
  handling, auto-backup, notifications, updater end-to-end (install a test
  build from a local loopback feed, never published), and physical
  sleep/sign-out.
- Uninstall test, reinstall with `/TASKS="startup"`, final installed state
  (0 open coverage runs, DB integrity `ok`).
- Clean-machine test on a fresh Windows 11 VM; if it genuinely cannot complete,
  record the exact reason in the release notes as **not verified**.
- Keep every failed attempt's log; never delete failed evidence.

## 3. Public tree and tag

The public history is one clean commit on an orphan branch, not the development
history.

```powershell
git checkout --orphan public-<version>
git rm -r --cached .
# add ONLY the curated public files (source, tests, installer, public docs, site, screenshots)
git add server.py tracker.py db.py updater.py web desktop tests installer tools \
  TimeArc.spec requirements-desktop.txt build.ps1 run.bat stop.bat TimeArc.ico \
  README.md BUILD.md LICENSE CHANGELOG.md PRIVACY.md SECURITY.md site \
  docs/screenshots docs/SIGNING.md docs/RELEASING.md docs/RELEASE-<version>.md \
  docs/RELEASE-1.3.1.md .gitignore
git status --porcelain --ignored   # local evidence, data, builds must stay untracked
git commit -m "TimeArc <version>"
git tag -a v<version> -m "TimeArc <version>"
```

Scan every tracked file for secrets and personal data before pushing: GitHub
token prefixes, the maintainer's local username and email/hostname tokens,
local-only evidence directory names and old brand-asset names. Keep the exact
pattern list in local notes rather than in the repository so the scan does not
match itself, for example:

```powershell
git grep -n -I -E '<redaction-patterns>' -- .
```

Review every hit for the previous product name: only legacy migration code or
compatibility comments may remain — never in README, docs, site copy or release
notes. Check for other personal paths (for example in `tools/` or installer
comments). Public `.gitignore` must not mention local-only evidence directories
or old brand assets. Run the full test suite from the public branch before
tagging (amend and re-tag if anything fails; never publish a tag before it
passes).

Keep the same documentation updates on the development branch too.

## 4. Publish the landing page

`tools/publish_site.ps1` copies `site/` into a throwaway git repository, commits
it and force-pushes it to the `gh-pages` branch, then enables/updates GitHub
Pages through the REST API:

```powershell
powershell -ExecutionPolicy Bypass -File tools\publish_site.ps1            # push + enable Pages
powershell -ExecutionPolicy Bypass -File tools\publish_site.ps1 -DryRun    # commit only, no push
```

- Defaults: `-Owner solai577 -Repo timearc -Branch gh-pages`.
- Authentication uses the saved Git Credential Manager login for
  `https://github.com` (`git credential fill`); the token is read in memory and
  never printed or written to disk. If the saved login has expired, Git/GCM
  opens one browser sign-in — approve it as the repository owner.
- If the Pages API returns a 403/404 scope error, the script prints the exact
  error and the manual fallback: repository **Settings → Pages → Source:
  branch `gh-pages`, folder `/ (root)`**.
- Pages URL: `https://<owner>.github.io/<repo>/`.

## 5. Create the GitHub repository and draft release

`tools/publish_release.ps1` does the GitHub setup and release asset upload via
the REST API:

```powershell
powershell -ExecutionPolicy Bypass -File tools\publish_release.ps1 -Tag v1.4.0
powershell -ExecutionPolicy Bypass -File tools\publish_release.ps1 -Tag v1.4.0 -Publish -SkipPush   # only after owner review
```

What it does:

1. **Preflight** — version in `desktop/paths.py` equals the tag;
   `release\TimeArcSetup-<version>.exe`, `SHA256SUMS.txt` and
   `build-info.json` exist and their hashes match; prints `SIGNED=yes|no`;
   confirms the tag exists; reads a token via `git credential fill` in memory.
2. **Repository** — `GET /repos/<owner>/<repo>`; if 404, creates it public via
   `POST /user/repos` with description
   `Private, local-first screen time tracker for Windows`, homepage
   `https://<owner>.github.io/<repo>/`, issues enabled and MIT license.
   Sets topics and homepage with `PUT /repos/<owner>/<repo>/topics` and
   `PATCH /repos/<owner>/<repo>`.
3. **Push** (unless `-SkipPush`) — adds/updates the `origin` remote to
   `https://github.com/<owner>/<repo>.git`, pushes
   `public-<version>:main`, and pushes the annotated tag `v<version>`.
4. **Draft release** — if no release exists for the tag, creates a **draft**
   (`draft: true`, `prerelease: false`, name `TimeArc <version>`, body from
   `docs/RELEASE-<version>.md`) and uploads `TimeArcSetup-<version>.exe` and
   `SHA256SUMS.txt` to `uploads.github.com` (Bearer token, user agent
   `TimeArc-release`).
5. **Publish** (only with `-Publish`, after explicit owner approval) —
   `PATCH /repos/<owner>/<repo>/releases/<id>` with `draft: false` and
   `make_latest: "true"`.

The token is never printed. A draft is not visible as the latest release to
the public; the owner reviews the draft release URL and the Pages URL first.

## 6. Owner review, publish, live checks

1. Give the owner the draft release URL and the Pages URL to inspect.
2. Only after explicit approval run
   `publish_release.ps1 -Tag v<version> -Publish -SkipPush` to publish the
   release as latest.
3. Verify live (do not claim "live" before these pass):
   - Real browser opens `https://<owner>.github.io/<repo>/`: the download
     button resolves to the release asset URL, displayed version/size/SHA-256
     match `SHA256SUMS.txt`, no cookies, the only external request is
     `api.github.com`, desktop and mobile layouts have no horizontal overflow
     and no console errors. Capture screenshots.
   - `curl.exe -L -o downloaded-setup.exe <public asset URL>` and
     `Get-FileHash -Algorithm SHA256`: equals `SHA256SUMS.txt` and
     `build-info.json`.
   - GitHub API and `git ls-remote` show tag `v<version>`, `main` at the public
     commit, the release's asset list, and rendered README/docs.
   - Repository is public, MIT is recognized, description/homepage/topics set.
   - If Pages is still building, retry the URL (bounded retries) until 200 and
     record the time.

## 7. After publishing

- Finalize `docs/RELEASE-<version>.md` and README numbers if needed (push doc
  updates to `main` — safe). **Do not move the tag.** If a real defect requires
  a changed installer, bump the patch version and start a new release; never
  replace an asset or re-tag a published release.
- Save logs and screenshots in the local evidence folder and update the
  release notes' "not verified" list honestly.
