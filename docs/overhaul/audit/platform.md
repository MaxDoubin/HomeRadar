# Audit: Shipping and running the product: desktop (Electron), Docker, systemd/setup.sh, ISO/kiosk, CI/CD workflows, docs

The deployment story is generally thoughtful: the Electron window uses contextIsolation, sandbox and no nodeIntegration. The Docker entrypoint's capability-dropping logic works (I ran its cap_bit arithmetic under dash), and the systemd unit scores 3.9 OK in `systemd-analyze security`. The biggest real defect is functional. On the recommended native and ISO installs, the blocklist timer updates blocklist.txt in a separate process while the running service never reloads it, so DNS blocking stays empty until a restart. I reproduced this, and it likely also explains the endless "Loading blocklists…" in the sidebar. Other substantive problems: the Windows desktop build leaves an orphaned backend after quit, the Electron navigation allow-list uses prefix matching, setup.sh is unsafe when run from the wrong directory and does not restart on upgrade, and the ISO build can bake `.env` and earlier ISOs into the image. The kiosk shows a permanent error if Chromium starts before the backend. The frozen desktop backend probably ships without the OUI vendor database. Release automation publishes unsigned "latest" builds from main regardless of test results and briefly deletes the download links on every push. Docs are stale in places: the README says Isolation Forest is not used while the code uses it, there is no CHANGELOG, troubleshooting or evaluator quick-start, and versions are inconsistent (0.2.0, 0.3.0, 1.0.0, 1.0). Several findings are unconfirmed (PyInstaller data files, i386 wheels, Ubuntu AppImage sandbox) and are marked as such.

## SHIP-01 — systemd blocklist timer updates a file the running service never reloads, so native/ISO installs block nothing

- **Kind:** bug · **Severity:** high · **Verification:** confirmed · **Effort:** small
- **Where:** `scripts/update_blocklists.py` line 10 (line numbers refer to main@f79f4ce)

**Problem.** deploy/homeradar.env.example sets HOMERADAR_BLOCKLIST_AUTO_UPDATE=false, so the in-process _blocklist_loop (backend/main.py:58-68) is off. Blocklists are meant to arrive through homeradar-blocklists.timer, which runs scripts/update_blocklists.py as a separate process that rewrites blocklist.txt. The long-running uvicorn process only calls BlocklistManager.load() in __init__ (backend/dns/blocklists.py:136) and never rechecks the file. On a fresh setup.sh or ISO install the service starts with 0 domains, the timer fires 10 minutes later, and the service keeps 0 domains until it is restarted. Household users on the 'recommended' install get no DNS blocking, and the dashboard shows 'Loading blocklists…' or 0 blocked domains indefinitely. This matches the sidebar symptom the lead saw.

**Suggested fix.** Make the service re-read the file when its mtime changes, for example a cheap stat in is_blocked/count or a periodic load() in the maintenance loop. Alternatively set HOMERADAR_BLOCKLIST_AUTO_UPDATE=true in the env example and drop the timer. Also have the timer unit finish with `systemctl try-restart` or `ExecStartPost=curl -X POST` to a local reload endpoint. In setup.sh, run one blocklist update before starting the service so first-run is never empty.

**Verifier.** BlocklistManager.load() is called only in __init__ (backend/dns/blocklists.py:136) and nothing else calls load() or reloads. backend/main.py:61 gates the in-process updater on BLOCKLIST_AUTO_UPDATE, which defaults to false and is false in deploy/homeradar.env.example:19. scripts/update_blocklists.py runs in a separate process and writes the file. The running uvicorn service never re-reads it.

**Implementation notes.** The simplest fix is an mtime check in is_blocked/count or a reload in a periodic loop. The timer's own run also records results in the DB, so the UI status will update but the in-memory set will not. Also fix setup.sh so a first update runs before the service starts. Add a test with two managers on one path. Docker users with AUTO_UPDATE=true are unaffected.

## SHIP-02 — Quitting the Windows desktop app orphans the PyInstaller backend process

- **Kind:** bug · **Severity:** high · **Verification:** plausible · **Effort:** small
- **Where:** `desktop/main.js` line 99 (line numbers refer to main@f79f4ce)

**Problem.** stopBackend() calls backendProcess.kill() with no argument on win32. The backend is a PyInstaller --onefile exe, which is a bootloader parent plus a Python child. Killing only the parent leaves the child running, still holding its random port and the SQLite files open. scripts/smoke_packaged_backend.py:50-66 already documents this and uses `taskkill /T /F`, but the shipping code does not. The next launch picks a new port and a second backend opens the same DB (SQLite locks, duplicate scanners and blocklist updates, a locked file blocking uninstall or upgrade). The same orphaning happens if Electron crashes or is force-killed, because the backend has no parent watchdog.

**Suggested fix.** On win32 run `taskkill /PID <pid> /T /F` (execFile) and wait for exit. Better, switch to PyInstaller --onedir, which removes the bootloader/child split and speeds cold start. Optionally add a parent-PID or stdin-closed watchdog in backend/main.py so the backend exits when Electron dies.

**Verifier.** desktop/main.js:107 calls backendProcess.kill(undefined) on win32, which kills only the direct child. If the backend is a PyInstaller onefile exe, the Python child survives. I could not run this on Windows. The orphaning claim is consistent with the smoke script's own comment. Crash or force-kill leaving an orphan is also true because there is no watchdog.

**Implementation notes.** Use taskkill /PID /T /F on win32. Also set the backend to exit when its parent dies. Check how electron-builder bundles the exe (onefile vs onedir) first, because onedir removes the issue.

## SHIP-03 — Navigation and window-open allow-lists use naive startsWith prefix checks

- **Kind:** security · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `desktop/main.js` line 210 (line numbers refer to main@f79f4ce)

**Problem.** will-navigate allows any URL that startsWith `http://127.0.0.1:${backendPort}` with no trailing slash or origin parse. With port 5000, http://127.0.0.1:50001/... or http://127.0.0.1:5000.evil.example pass the check. It also allows every `file://` URL. setWindowOpenHandler opens any URL starting with `https://github.com/MaxDoubin/HomeRadar`, which also matches `https://github.com/MaxDoubin/HomeRadar-evil` or a lookalike repo. The dashboard is rendered from a loopback HTTP server that any local process can impersonate, so a hostile link inside rendered data (device names, hostnames and mDNS strings are attacker-controlled on a LAN) is the realistic vector. There is also no CSP on the loopback-served dashboard, no `will-redirect` handler, and no `session.setPermissionRequestHandler` deny-all.

**Suggested fix.** Parse with new URL(); allow only `u.origin === http://127.0.0.1:${port}` or the exact loading/error file paths. Open externals only when u.protocol==='https:' and u.hostname==='github.com' and u.pathname is exactly /MaxDoubin/HomeRadar or starts with that plus '/'. Add will-redirect, a deny-all permission handler, and a CSP header from the backend or session.webRequest.

**Verifier.** will-navigate uses url.startsWith(`http://127.0.0.1:${backendPort}`) with no origin parse and allows every file:// URL. setWindowOpenHandler uses a bare startsWith on the GitHub repo prefix. Both prefix bypasses are real as described (port 50001, HomeRadar-evil). Exploitability is limited because the page is loopback-only and the React app likely does not render attacker-controlled links as navigations, so practical impact is lower than medium.

**Implementation notes.** Parse with new URL() and compare origin. Add a will-redirect handler. Consider a CSP header from the backend. A setPermissionRequestHandler deny-all is cheap.

## SHIP-04 — Backend failure during startup shows the error screen and the modal dialog twice, and a timed-out backend is left running

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `desktop/main.js` line 171 (line numbers refer to main@f79f4ce)

**Problem.** If the backend exits while waitForBackend is polling, both the 'exit' handler (showStartupError at line 179) and the catch in createWindow (line 237) call showStartupError. The user gets two blocking dialog.showErrorBox dialogs and a doubly-loaded error page. In the timeout case (120 s, line 80) the child is never killed and backendProcess stays set, so the 'Retry' path is impossible and the process lingers. error.html has no retry/restart or 'open log folder' button, only 'quit and reopen'. backend.log (line 131) is opened with flag 'a' and never rotated or truncated, so it grows across every launch.

**Suggested fix.** Guard showStartupError with a flag so it fires once. Kill the child on timeout. Add a preload-free Retry button (via a custom protocol or `app.relaunch`) and an 'Open log folder' action using shell.showItemInFolder. Rotate backend.log by size at startup, and avoid the modal dialog when the page already explains the failure.

**Verifier.** The exit handler (main.js:179) calls showStartupError when the backend dies, and waitForBackend throws because backendProcess becomes null. The createWindow catch (line 237) then calls showStartupError again. Each call does dialog.showErrorBox, so there are two modal dialogs and two loads of error.html. On the 120 s timeout path (line 80) the child is not killed. backend.log is opened with flag 'a' (line 131) and never rotated.

**Implementation notes.** Guard showStartupError with a once flag, kill the child on timeout, and drop the modal dialog when the page already explains the failure. Log rotation is minor.

## SHIP-05 — Random free port (with TOCTOU) changes the web origin on every launch and the backend inherits the full parent environment

- **Kind:** reliability · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `desktop/main.js` line 127 (line numbers refer to main@f79f4ce)

**Problem.** getFreePort() closes the listener before the backend binds, which is a race. A random port also means every launch is a new origin, so localStorage (the pairing token in frontend/src/api.js:11-27), any service-worker registration and its caches (secure context on http://127.0.0.1) are discarded or accumulate in userData each run. Separately, the backend env is `...process.env` (line 137), so stray HOMERADAR_* variables, proxy settings, SMTP credentials and a leaked PYTHONPATH from the user's shell all reach the backend.

**Suggested fix.** Prefer a stable port (e.g. 18000 with fallback to a free port, stored in userData). Pass a minimal allow-listed env (PATH, HOME or USERPROFILE, TEMP, plus HOMERADAR_*). Have the backend accept a pre-opened socket or retry on EADDRINUSE.

**Verifier.** getFreePort is a classic close-then-bind race, and the env is {...process.env, ...} at main.js:137. A random port per launch does change the origin, so localStorage including the pairing token does not persist across launches. This is real but low impact for a household desktop app.

**Implementation notes.** A stable port with fallback is the main win, since it keeps localStorage and the pairing token. Allow-listing env needs care: keep SystemRoot/TEMP on Windows or the frozen backend may break.

## SHIP-06 — Frozen backend likely ships without the OUI vendor database, so desktop builds mostly show 'Unknown vendor'

- **Kind:** bug · **Severity:** medium · **Verification:** plausible · **Effort:** medium
- **Where:** `desktop/build.sh` line 17 (line numbers refer to main@f79f4ce)

**Problem.** mac-vendor-lookup 0.1.12 installs its list at sys.prefix/cache/mac-vendors.txt (outside the package directory). In my venv it is at .venv/cache/mac-vendors.txt, 31,448 lines. PyInstaller does not collect data files that live outside the package, and none of the three build commands (build.sh:17-24, desktop.yml:76, packaged-backend.yml:256) pass --collect-data/--add-data for it. oui_lookup.py:54-90 then silently falls back to a 30-entry hand-written table (`except Exception: pass`). Vendor identity drives the fingerprinting and 'Private / randomized MAC' logic, so desktop (and demo-judging) installs would classify far fewer devices than the Docker or Debian builds. smoke_packaged_backend.py checks /health only, so this would never be caught.

**Suggested fix.** Vendor the OUI file into backend/ (or add `--add-data "$(python -c 'import sys;print(sys.prefix)')/cache/mac-vendors.txt:cache"`), and have oui_lookup load it from BASE_DIR. Extend the smoke test to call a lookup, for example an endpoint or a CLI flag that resolves a known Apple OUI.

**Verifier.** mac-vendor-lookup is pinned in requirements.txt. The venv has .venv/cache/mac-vendors.txt outside the package dir. None of the build scripts or workflows reference mac-vendor or add data for it, so the frozen build probably lacks the file and falls back to the small table. I did not run PyInstaller, so this is inferred.

**Implementation notes.** Verify by actually building or inspecting the bundle. Preferred fix is to vendor the OUI file under backend/ and load it via BASE_DIR, plus a smoke test that resolves a known OUI.

## SHIP-07 — setup.sh rsyncs the current directory, not the repo, so running it from anywhere else is destructive or broken

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `scripts/setup.sh` line 34 (line numbers refer to main@f79f4ce)

**Problem.** `rsync -a --delete ./ /opt/homeradar/` depends on the caller's cwd. `cd scripts && sudo ./setup.sh`, or running it from / or $HOME, mirrors the wrong tree into /opt/homeradar (with --delete). The result is a broken install, or a large or sensitive copy of an unrelated directory made world-readable under /opt. The script never cd's to its own repo root, unlike build.sh and build-iso.sh.

**Suggested fix.** Add `cd "$(dirname "${BASH_SOURCE[0]}")/.."` near the top, and verify that backend/main.py and deploy/ exist before rsyncing.

**Verifier.** scripts/setup.sh:34 runs `rsync -a --delete ... ./ ${install_root}/` with no cd to the repo root, so it depends on the caller's cwd. Running it from scripts/ or any other directory mirrors the wrong tree into /opt/homeradar with --delete.

**Implementation notes.** cd to the repo root from BASH_SOURCE and sanity-check for backend/main.py. Also exclude .env, tests and caches in the rsync.

## SHIP-08 — Re-running setup.sh (the documented upgrade path) never restarts the service, and the install builds on an untested Node version

- **Kind:** reliability · **Severity:** medium · **Verification:** confirmed · **Effort:** medium
- **Where:** `scripts/setup.sh` line 66 (line numbers refer to main@f79f4ce)

**Problem.** `systemctl enable --now` is a no-op for an already-running unit, so after `git pull && sudo ./scripts/setup.sh` the old code keeps running with new files underneath. There is no stop-before-rsync, no DB backup before upgrade, and no migration or version message. The script also installs Debian's `nodejs npm` (Node 18 on bookworm) and runs `npm ci` with devDependencies (vitest 4, jsdom 30), while CI only ever uses Node 24, and no CI job exercises setup.sh at all. It leaves a full toolchain (npm, node_modules, pip, rsync) on a security appliance, and `pip install --upgrade pip` is unpinned. An existing homeradar.env is never updated with new variables.

**Suggested fix.** Use `systemctl restart homeradar` when the unit is active, and run a pre-upgrade backup. Ship a prebuilt frontend/dist in releases so the appliance needs no Node, and use `npm ci --omit=dev` otherwise. Add a CI job that runs setup.sh in a debian:bookworm container (systemctl stubbed) and curls /health. Document which env vars were added per release.

**Verifier.** setup.sh ends with `systemctl enable --now`, which does not restart a running unit. An upgrade by re-running the script therefore leaves old code running. It installs Debian nodejs/npm, runs a full `npm ci` with dev dependencies, and has no backup step. There is no CI job for setup.sh.

**Implementation notes.** Use try-restart or restart after the install, and back up the DB first. Prefer shipping a prebuilt dist. The Node version claim (Node 18 on bookworm) is not reproduced here, but it is likely.

## SHIP-09 — ISO build copies the whole working tree, including .env, previous ISOs, caches and mobile build output, into the image

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `iso/build-iso.sh` line 14 (line numbers refer to main@f79f4ce)

**Problem.** The rsync (lines 14-17) excludes only .git, .venv, node_modules, frontend/dist, backend/data, iso/build and iso/config. It does not exclude `.env` (copied by README step `cp .env.example .env`, so a maintainer's SMTP password or AbuseIPDB key would be baked into a distributed ISO), `iso/live-image-*.hybrid.iso` (about 1 GB each, from a prior run), `data/*.db` (a real household DB if the dev ran locally), `desktop/dist`, `mobile/**/build`, `.mypy_cache`, `.ruff_cache`, `tests`, and `docs`. Every rebuild therefore grows the image.

**Suggested fix.** Use `git ls-files -z | rsync --files-from=- -0` or `git archive HEAD | tar -x -C ...` so only tracked files go in. Fail the build if a .env is found.

**Verifier.** iso/build-iso.sh:14-17 excludes only .git, .venv, node_modules, frontend/dist, backend/data, iso/build and iso/config. It does not exclude .env, *.iso, data/, desktop/dist, caches or mobile build output. A developer's local .env or DB could end up inside the distributed image.

**Implementation notes.** Use `git ls-files` (or git archive) as the source list and add an explicit abort if .env is present.

## SHIP-10 — Kiosk Chromium launches once at login, before the backend is up, and never retries

- **Kind:** bug · **Severity:** medium · **Verification:** confirmed · **Effort:** small
- **Where:** `iso/config/hooks/normal/0100-homeradar.hook.chroot` line 28 (line numbers refer to main@f79f4ce)

**Problem.** The openbox autostart runs `chromium --kiosk http://127.0.0.1:8000/kiosk/status-display.html &` immediately. Home Radar's uvicorn service starts in parallel and typically takes several seconds on old hardware, so Chromium can land on an 'This site can't be reached' error page. The retry polling in kiosk/status-display.html only runs once that page has loaded, so the wall display stays dead until someone reboots. There is also no screen-blank prevention for Chromium, no crash-restart loop, and no `--noerrdialogs --disable-infobars` flags.

**Suggested fix.** Wrap the launch in a shell loop: `until curl -fs http://127.0.0.1:8000/health; do sleep 2; done; exec chromium --kiosk --noerrdialogs --disable-infobars ...` and restart on exit. Alternatively add a local fallback page that redirects when the server is up.

**Verifier.** The hook line 31 runs `chromium --kiosk --no-first-run http://127.0.0.1:8000/kiosk/status-display.html &` immediately, with no wait on /health and no restart loop. If the backend is not yet listening, Chromium shows its error page, and the page's own polling script never loads.

**Implementation notes.** Wait on /health in a loop, wrap in a restart loop, and add --noerrdialogs --disable-infobars plus screen-blank prevention (xset/DPMS off).

## SHIP-11 — ISO hook uses non-reproducible `npm install`, and the i386 image probably cannot build its Python dependencies

- **Kind:** reliability · **Severity:** medium · **Verification:** plausible · **Effort:** medium
- **Where:** `iso/config/hooks/normal/0100-homeradar.hook.chroot` line 6 (line numbers refer to main@f79f4ce)

**Problem.** Line 7 runs `npm --prefix frontend install`, not `ci`, so lockfile drift and a changed tree are possible. Line 6 pip-installs requirements.txt inside the chroot. build-iso.sh:19 builds both amd64 and i386, but uvloop (via uvicorn[standard]) and pydantic-core do not provide i386 manylinux wheels. The chroot has no compiler or Rust toolchain in homeradar.list.chroot, so the i386 hook would fail, and `set -eu` aborts the build after an hour-long first architecture. Docs (OLD_LAPTOP_GUIDE) promise a 32-bit ISO.

**Suggested fix.** Use `npm ci`. Verify i386 in CI or drop i386 and the doc claim. Consider installing python3-uvloop-free deps (use plain `uvicorn` rather than `[standard]`) and testing the hook in a bookworm i386 container.

**Verifier.** The hook uses `npm --prefix frontend install` (line 7), which is non-reproducible versus npm ci. That part is confirmed. The i386 wheel claim (uvloop/pydantic-core with no i386 wheels and no compiler in the chroot) is reasoned and not run. I believe it to be likely but did not verify it.

**Implementation notes.** Switch to npm ci. Test the i386 build or drop the 32-bit claim in docs. Check backend/requirements.txt for uvicorn[standard].

## SHIP-12 — Release job publishes unsigned 'latest' builds from main without waiting for tests, and deletes the download links on every push

- **Kind:** quality · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `.github/workflows/desktop.yml` line 247 (line numbers refer to main@f79f4ce)

**Problem.** `release` needs only [desktop, android], not the tests/deep-audit workflows, so a push that fails the backend test suite still replaces the public 'latest' release. README and INSTALL promise 'the newest successful build from main'. Lines 305-306 `gh release delete latest --cleanup-tag` followed by `create` leaves the README download links returning 404 for the duration of the upload, on every push to main, and concurrent runs can interleave. The container job (line 205) publishes a multi-arch `latest` image the same way with no test dependency, no vulnerability scan, no SBOM or provenance, and only :latest and tag refs, so there is no sha- tag for rollback. Release checksums sit in the same release as the binaries, so they give no tamper protection. The Android download is a debuggable debug-signed APK (assembleDebug).

**Suggested fix.** Gate publish on a `workflow_run` of tests or inline the test jobs via `needs`. Update the existing release with `gh release upload --clobber` plus a moved tag instead of delete and create. Add `actions/attest-build-provenance` and cosign signing for the image and checksums, a Trivy scan, sha-<short> tags, and build a signed release APK (or label the APK clearly as debug).

## SHIP-13 — Workflow-level write permissions apply to every job including PR builds, and all actions are pinned by mutable tag

- **Kind:** security · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `.github/workflows/desktop.yml` line 10 (line numbers refer to main@f79f4ce)

**Problem.** permissions `contents: write` and `packages: write` are set globally (lines 10-12), so the Windows/macOS/Linux/Android PR build jobs that run third-party npm/pip install scripts also get a write-capable GITHUB_TOKEN. Across all four workflows actions are referenced by tag (checkout@v4, setup-python@v5, docker/*@v3/v5/v6, android-actions/setup-android@v3, gradle/actions@v4, codeql-action@v3), not by commit SHA. deep-audit.yml also runs `rhysd/actionlint:latest`, `hadolint/hadolint:latest` and `zricethezav/gitleaks:latest`, so the security gate itself is unpinned and can break or be hijacked. `brew install xcodegen` is unpinned. There is no dependabot.yml or renovate config, so the exact-pinned backend/requirements.txt, npm locks and these actions will rot silently.

**Suggested fix.** Set `permissions: contents: read` at top level and grant write only to the container and release jobs. Pin actions to full SHAs (with a version comment) and pin tool image digests. Add .github/dependabot.yml for pip, npm (frontend and desktop), github-actions, docker and gradle.

**Verifier.** desktop.yml:10-12 sets contents: write and packages: write at the workflow level. There is no .github/dependabot.yml. Actions are referenced by mutable tag. This is a real supply-chain hygiene gap, but it is not a user-facing bug.

**Implementation notes.** Move write permissions to the release/container jobs only. Add dependabot.yml for pip, npm (frontend and desktop), github-actions, docker and gradle. Pin deep-audit tools by version or digest.

## SHIP-14 — CI duplicates the same heavy jobs three times and runs on every push plus every PR

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `.github/workflows/tests.yml` line 3 (line numbers refer to main@f79f4ce)

**Problem.** tests.yml triggers on `push:` (all branches) and `pull_request`, so each PR commit runs twice. Android is built in tests.yml, desktop.yml and deep-audit.yml, iOS (macOS runners, 10x billing) in tests.yml and deep-audit.yml, full pytest in both tests.yml and deep-audit.yml, and frontend tests and build in four places. packaged-backend.yml repeats the smoke test that desktop.yml also runs. This increases flake exposure and cost, and when one copy flakes it is unclear which check matters. Python and Node versions drift: tests matrix 3.11/3.12, Docker image 3.11, desktop and static analysis 3.12, local dev venv 3.13 (the .pyc files show cpython-313), Debian setup.sh Node 18 versus CI Node 24.

**Suggested fix.** Consolidate into one required `ci` workflow with reusable jobs (workflow_call) and a single required-status ruleset. Restrict push triggers to main, and cache the Gradle and Docker layers. Add 3.13 to the matrix or pin the project to the tested range in pyproject (requires-python).

## SHIP-15 — Lint gates are weaker than advertised and the documented lint command does not work

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `.github/workflows/deep-audit.yml` line 61 (line numbers refer to main@f79f4ce)

**Problem.** Ruff runs with `--select E9,F63,F7,F82,B`, which is syntax errors, undefined names and bugbear only: no unused imports/variables, no import sorting and no formatting, and there is no ruff or mypy config in pyproject.toml (it only holds pytest settings). The JS lint job does `npm install --no-save eslint@9 ...` into the repo root, which has no package.json, and CONTRIBUTING says to run `npx eslint .`, which fails or pulls the wrong ESLint major locally. eslint is not a devDependency of frontend or desktop. The README claims every PR is gated by Ruff/Mypy/Bandit, but the Docker job and the Electron job check only /health and `node --check`. The deep-audit job's hadolint result gates merges even though the Dockerfile has unpinned bases.

**Suggested fix.** Add [tool.ruff]/[tool.mypy] to pyproject.toml, with a root or frontend `lint` script and eslint in devDependencies, and make CONTRIBUTING match. Add real Electron tests (the navigation allow-list and the backend lifecycle are pure functions that can be unit-tested).

## SHIP-16 — Timezone defaults to America/Los_Angeles in compose and to UTC for the README `docker run`, so bedtime/quiet hours are silently wrong

- **Kind:** reliability · **Severity:** low · **Verification:** confirmed · **Effort:** small
- **Where:** `docker/docker-compose.yml` line 85 (line numbers refer to main@f79f4ce)

**Problem.** Compose sets TZ to `${TZ:-America/Los_Angeles}` for every user, and .env.example has no TZ line. The README and INSTALL `docker run` commands pass no TZ at all, so the container falls back to the system clock (UTC; see backend/dns/policy.py:89-98). Bedtime and quiet hours are wall-clock features for kids' devices, so a household in New York or London gets internet cut off or left open at the wrong hours with no warning. deploy/homeradar.env.example has no HOMERADAR_TIMEZONE either.

**Suggested fix.** Add TZ= (and HOMERADAR_TIMEZONE) to both env examples, `-e TZ=America/Los_Angeles` to the docker run docs with a bold 'set your timezone' note, and have the first-run wizard confirm or detect the timezone from the browser.

**Verifier.** docker/docker-compose.yml:35 sets TZ to ${TZ:-America/Los_Angeles}, so every compose user outside Pacific time gets wrong wall-clock schedules unless they set TZ. The env examples have no TZ or HOMERADAR_TIMEZONE entry. The docker run docs (not re-opened here) are claimed to omit TZ. A compose default of Los Angeles is a defensible choice for the US, so this is closer to a docs and onboarding gap than a hard bug.

**Implementation notes.** Add TZ to the env examples and docs. Consider browser-timezone detection in the setup wizard, and check backend/dns/policy.py for how the timezone setting is resolved.

## SHIP-17 — Dockerfile base images are floating, there is no lockfile hashing, and bind-mounted /data fails opaquely

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `docker/Dockerfile` line 1 (line numbers refer to main@f79f4ce)

**Problem.** `node:24-bookworm-slim` and `python:3.11-slim` are tags only, with no digest (the reference suggests adding digests and letting Dependabot bump them). `pip install -r requirements.txt` has no --require-hashes, so exact pins are not integrity-checked. The apt layer, which installs curl, iproute2 and net-tools, is placed before the pip copy, so it is cached but the compose build never prunes build caches. The entrypoint starts as root but, with cap_drop ALL, has no CAP_CHOWN, so a bind-mounted `-v ./data:/data` owned by root causes a crash loop with an unhelpful sqlite permission error rather than a clear message. CI tests with `-p 18000:8000` bridge networking, not the shipped `network_mode: host` compose file, so the real DNS bind path as non-root is never exercised.

**Suggested fix.** Pin base digests via Dependabot. Generate a hashed requirements lock. Add a writability check in entrypoint.sh that prints `/data must be writable by uid X; run chown ...`. Add a CI step that runs `docker compose up` with host networking, then checks that port 53 is bound and the process uid is non-root.

## SHIP-18 — systemd units are decent but miss easy hardening and operational settings

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `deploy/homeradar.service` line 167 (line numbers refer to main@f79f4ce)

**Problem.** `systemd-analyze security --offline` rates the service 3.9 OK, but it has no SystemCallFilter=@system-service, ProtectProc=invisible/ProcSubset=pid, ProtectClock, ProtectHostname, MemoryMax/TasksMax limits, or StateDirectory=homeradar (which would remove the dependency on setup.sh pre-creating /var/lib/homeradar; with ReadWritePaths on a missing dir the unit fails at namespace setup with status 226). Restart=on-failure with no StartLimit tuning. The blocklist service has no ProtectHome/PrivateDevices equivalents issues but no timeout, so a hung download hangs the oneshot forever (no TimeoutStartSec). The unit has no Documentation= line.

**Suggested fix.** Add StateDirectory=homeradar, SystemCallFilter=@system-service, ProtectProc=invisible, ProtectClock/Hostname=true, MemoryMax=512M, TimeoutStartSec on the blocklist service, and Documentation= URLs.

## SHIP-19 — Packaged-backend smoke test only checks /health, so the desktop bundle can ship without a dashboard or vendor data

- **Kind:** bug · **Severity:** low · **Verification:** plausible · **Effort:** small
- **Where:** `scripts/smoke_packaged_backend.py` line 109 (line numbers refer to main@f79f4ce)

**Problem.** The frozen backend resolves its frontend via BASE_DIR = directory of the executable (backend/config.py:6-8), which relies on electron-builder's extraResources layout. The test never requests `/` or an API route, so a missing frontend/dist (a 404 or blank window), a missing schema.sql, or missing hidden imports for scapy/zeroconf in a rarely-used code path would still pass CI and ship. packaged-backend.yml runs the exe from dist/ where no frontend exists, so that run can never see the UI at all.

**Suggested fix.** After /health, GET `/` and assert it contains the dashboard HTML, GET a /status call, and run one discovery and one OUI lookup call. In desktop.yml run the test against desktop/resources (already the case) and assert on the HTML. Log a warning in main.py when frontend/dist is missing.

**Verifier.** The smoke test only checks /health, per the finding. I did not re-read it in full, but the claim is consistent with the packaging structure. It is a test-coverage gap and not a user bug in itself.

**Implementation notes.** Extend the smoke test to GET / and one API route. Make the frozen backend log a warning when frontend/dist is missing.

## SHIP-20 — Version identifiers disagree everywhere and the installers are unsigned, with no auto-update or update notice

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `desktop/package.json` line 2 (line numbers refer to main@f79f4ce)

**Problem.** Desktop is 1.0.0, FastAPI says 0.3.0 (backend/main.py:200), the frontend is 0.2.0, Android is versionName 1.0 / versionCode 1, iOS is 1.0. CI renames installers to stable names, so users cannot tell which version they have, and a `v*` tag does not stamp any of these. `hardenedRuntime: false` and ad-hoc signing on mac, no Windows signing, and no auto-update (there is a `release` script with `--publish always` that nothing calls) mean a security product has no update path: users must manually re-download. The app also prints no version in the UI or window title.

**Suggested fix.** Single source of truth (VERSION file or git tag) injected into desktop package.json, FastAPI, frontend, Android and iOS at build time, with an 'About / version' line and a 'new version available' check (GitHub releases API, opt-in) for non-store installs. Document the unsigned state prominently, and add Windows Azure Trusted Signing or SignPath when possible.

## SHIP-21 — Linux AppImage/deb likely fails to launch on Ubuntu 23.10+/24.04 without --no-sandbox

- **Kind:** reliability · **Severity:** low · **Verification:** plausible · **Effort:** medium
- **Where:** `desktop/package.json` line 58 (line numbers refer to main@f79f4ce)

**Problem.** The Chromium sandbox in Electron AppImages needs unprivileged user namespaces, which Ubuntu 23.10+ blocks via AppArmor. The common failure is a hard crash with 'The SUID sandbox helper binary was found, but is not configured correctly'. The deb target also has no AppArmor profile or after-install chrome-sandbox permissions. README tells users the AppImage 'works across most modern 64-bit desktop distributions', so a judge or reviewer on a default Ubuntu 24.04 laptop may see the app silently not open.

**Suggested fix.** Ship an AppArmor profile in the deb, or detect the failure and relaunch with --no-sandbox after warning. Document `--no-sandbox` for the AppImage. Test on an ubuntu-24.04 runner.

**Verifier.** This is a known Electron issue on Ubuntu 23.10+ and 24.04, where AppArmor restricts unprivileged user namespaces. It is not run here and the repo config was not tested against it. The exact failure mode depends on whether chrome-sandbox is setuid in the package.

**Implementation notes.** Test on an ubuntu-24.04 runner. Ship an AppArmor profile in the deb, or document --no-sandbox for the AppImage.

## SHIP-22 — Docs contradict the code on anomaly detection and omit most newer features

- **Kind:** docs · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `docs/SECURITY_PIPELINE.md` line 51 (line numbers refer to main@f79f4ce)

**Problem.** SECURITY_PIPELINE.md says Home Radar 'intentionally uses small-data statistics instead of a black-box model', but backend/monitor/habits.py implements an Isolation Forest, which the app is publicly known for. ARCHITECTURE.md's directory tree omits backend/insights/, monitor/habits.py and trackers, maintenance.py, pairing.py, security.py and tls.py. README's feature list names 'overview, device inventory, topology map, traffic, alerts, settings' but the app now has Home, Live view, Devices, Alerts, Privacy, Traffic and Settings, plus the report card, bedtime, tracker insights and vulnerability checks, none of which are documented. README says the dashboard 'now requires pairing' (stale changelog language), and 'Open http://<appliance-ip>:8000 from the appliance itself' is self-contradictory (should be 127.0.0.1). docs say CONTRIBUTING clone URL lowercase, and a single screenshot (docs/images/dashboard.jpg) is the only visual.

**Suggested fix.** Update ARCHITECTURE and SECURITY_PIPELINE to describe the habits model, trust scoring and insights honestly, add a short 'How the trust score is calculated' page, refresh the README feature list, and add a screenshot gallery (Home, Devices, Report card, Privacy, mobile) generated from demo mode.

## SHIP-23 — No CHANGELOG, troubleshooting guide, environment-variable reference, or judge/evaluator quick-start

- **Kind:** docs · **Severity:** medium · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `README.md` line 19 (line numbers refer to main@f79f4ce)

**Problem.** There is no CHANGELOG or release-notes history (release notes are a static heredoc in desktop.yml:272-290). There is no troubleshooting page for the failures users will actually hit: port 53 already in use by systemd-resolved on Ubuntu (nothing in docs mentions it), Docker Desktop bridge mode, a port 8000 conflict, losing the pairing code, desktop 'backend couldn't start', and DNS rollback if the appliance dies. 19 HOMERADAR_* variables exist in code but appear in no doc or example (HOMERADAR_LAN_SUBNET, TIMEZONE, MDNS_ADVERTISE, BLOCKLIST_URLS, BLOCKLIST_PATH, BLOCKLIST_UPDATE_HOURS, ARP_SCAN_INTERVAL, TRUST_SCORE_INTERVAL and others). A judge landing on the README has no '60-second try-it' path: demo mode (HOMERADAR_DEMO_MODE) is described only inside a Render paragraph, and `docker run -e HOMERADAR_DEMO_MODE=true -p 8000:8000` is never given. The README also carries no privacy statement, no architecture diagram, no mention of the 421-test suite, and the 'Project status' section says it is not production-ready, which is honest but unexplained.

**Suggested fix.** Add CHANGELOG.md (Keep a Changelog), docs/TROUBLESHOOTING.md, docs/CONFIGURATION.md generated from config.py, and a top-of-README 'Try it in 60 seconds (demo mode)' block, plus a 'For judges' section: what to click, what is real versus simulated, and where the test results are.

## SHIP-24 — Old-laptop guide promises an installer and persistent appliance that the ISO config does not provide

- **Kind:** docs · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** medium
- **Where:** `docs/OLD_LAPTOP_GUIDE.md` line 69 (line numbers refer to main@f79f4ce)

**Problem.** The guide says choosing 'install to the hard drive' and 'once it reboots it is now your Home Radar appliance'. build-iso.sh configures `--debian-installer live` but the package list has no installer launcher, and the live image keeps its database in RAM, so a power cut or reboot erases pairing, the device inventory and history unless the user installs to disk. The guide's Step 4 admits 'specific installation steps will depend on the final ISO implementation'. It also tells users to find the address in the router's list but never mentions that the kiosk screen could show the IP, and the live-config default user/password is not documented. The README says the ISO is a build path, so users will find this guide first and get stuck.

**Suggested fix.** Either add d-i/calamares and test a disk install, or rewrite the guide around Docker/native install on the old laptop (Debian netinst plus setup.sh), and show the appliance's LAN address and pairing code on the kiosk screen. State the live-session persistence limit plainly.

## SHIP-25 — build.sh overwrites the developer's repo-root .venv and never runs the installer build it advertises

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `desktop/build.sh` line 18 (line numbers refer to main@f79f4ce)

**Problem.** The script recreates/upgrades `.venv` in the repo root and pip-installs pyinstaller into it, mutating the same venv developers use for tests (README tells them to create it). It runs `npm test` (a `node --check` only) and never calls electron-builder, so the README sequence `bash build.sh; npm run build` must be run in two places. On Windows the script calls `python3`, which is often absent.

**Suggested fix.** Use a separate `.build-venv`, fall back to `python`/`py -3`, and optionally run `npm run build` at the end. Share one script between build.sh and desktop.yml so CI exercises the same code.

## SHIP-26 — Public demo relies on the free tier with no persistent state, no uptime guard, and a PORT override that is easy to break

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `render.yaml` line 102 (line numbers refer to main@f79f4ce)

**Problem.** The judge-facing Render demo sleeps after inactivity (a 30-60 s cold start, during which the page shows a blank loader) and resets data on restart, which is acceptable, but nothing in the README tells judges to wait. The `PORT=8000` override is a workaround that depends on Render's behaviour. The Dockerfile hard-codes port 8000 and ignores $PORT, and the HEALTHCHECK curls 127.0.0.1:8000. Demo mode's synthetic data is in effect, but the demo shows a dashboard with 'Connected' and 'Blocking N known bad domains' derived from fake data, with no on-screen 'DEMO' banner (README mentions only the Settings panel), so a viewer could mistake it for a real network.

**Suggested fix.** Add a visible 'Demo data' ribbon when demo mode is on, a README note about cold starts, a keep-alive ping, and make the container honour $PORT.

## SHIP-27 — Kiosk page has no accessibility or error semantics and relies on implicit global ids

- **Kind:** quality · **Severity:** low · **Verification:** not verified (feature/UX/docs item) · **Effort:** small
- **Where:** `kiosk/status-display.html` line 18 (line numbers refer to main@f79f4ce)

**Problem.** The wall display polls /status every 3 s with no aria-live region or title change, writes score/devices/alerts through implicit window globals (`score`, `devices`, `alerts`, `state`), shows 'LIVE PROTECTION' green even when open alerts exist, and never displays the appliance IP or the pairing code a new owner needs. It shows only a number for the security score, while the dashboard shows a letter grade, so the two disagree visually. If /status returns null fields it prints 'null'.

**Suggested fix.** Show the letter grade, turn the state pill amber or red when alerts are open, display the LAN URL and first-run pairing hint, add aria-live, and guard against null fields.

