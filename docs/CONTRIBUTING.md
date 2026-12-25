# Contributing to Home Radar

Home Radar is open source (MIT). It began as an entry in the 2026 Congressional App
Challenge and is built in public. Contributions, bug reports, and ideas are welcome.

New to the code? [CODE_TOUR.md](CODE_TOUR.md) walks through it in ten stops, each with a
small exercise. [ARCHITECTURE.md](ARCHITECTURE.md) is the full map.

## Development setup

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar

python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/python -m pytest tests/          # run the backend test suite
.venv/bin/python -m backend.main           # run the API and dashboard at http://127.0.0.1:8000
```

Without root the ARP scan is limited, and Home Radar finds devices through the system's
neighbor table, mDNS and SSDP instead. Use `sudo` (or give Python `CAP_NET_RAW`) only when
you work on ARP discovery. The dashboard appears after `npm run build` in `frontend/`.

To work with a full, simulated household and leave your own network and database alone, use
`python3 scripts/demo.py`; add `--rebuild` after changing the dashboard.

`backend/requirements-dev.txt` pulls in `backend/requirements.txt` plus pytest and
the other test-only dependencies; `pip install -r backend/requirements.txt` alone is
not enough to run the test suite.

```bash
cd frontend
npm ci
npm test          # Vitest unit/integration tests
npm run dev       # dashboard at http://localhost:5173
```

`npm run dev` does not proxy API calls to the backend. Either set
`VITE_API_ROOT=http://localhost:8000` (and `VITE_WS_ROOT=ws://localhost:8000`) as env
vars before running `npm run dev`, and add `http://localhost:5173` to
`HOMERADAR_CORS_ORIGINS` when starting the backend, or just run `npm run build` and let
the backend serve the built dashboard from the same origin (its default behavior).

## Ground rules

- Keep the "Included features" list in the README as the source of truth for scope.
- Home Radar must never require the family to put it inline (no bridging/routing). Any
  change to network positioning needs a clear failure-mode story if the change breaks.
- New discovery/monitoring code should degrade gracefully without root privileges or a
  live LAN (tests run in CI without either).
- Add or update tests under `tests/` for any change to `backend/discovery` or
  `backend/db`.
- Before pushing, run what CI runs: `python -m pytest tests/`, `npm test` and
  `npm run build` in `frontend/`, and for JavaScript changes run `npm ci && npm run lint`
  once from the repository root (ESLint is pinned there), plus `ruff check backend scripts tests`
  and `mypy` for Python changes (both are configured in `pyproject.toml`; the versions CI
  installs are in `.github/workflows/tests.yml`, next to Bandit). The `deep-audit.yml`
  workflow additionally runs `pip-audit`/`npm audit`, CodeQL, Android and iOS analysis, and
  shell/Dockerfile/secret scanning on every pull request.
- Text a family reads goes through `t()` and gets a Spanish entry in the same change
  (`frontend/src/i18n/es/`).

## Versioning and generated docs

- The root `VERSION` file is the single source of truth for the release version. The
  desktop and frontend `package.json` (and lockfiles), the FastAPI `version=` in
  `backend/main.py`, Android `versionName` and iOS `MARKETING_VERSION` must match it. To
  bump a release, change all of them and run `python3 scripts/check_version.py`, which
  prints each identifier and exits non-zero on any mismatch. It is not wired into CI yet;
  run it before tagging a release. Also add a section to `CHANGELOG.md`.
- `docs/CONFIGURATION.md` is generated from `backend/config.py`. After adding or changing a
  `HOMERADAR_*` variable, add its meaning to `MEANINGS` in `scripts/gen_config_docs.py`, run
  `python3 scripts/gen_config_docs.py`, and commit both.
- A new part of Home Radar is a few new files, not edits all over: see
  [ADDING_A_FEATURE.md](ADDING_A_FEATURE.md), whose example a test runs.
- `docs/API.md` is generated from the routes with `python scripts/gen_api_docs.py`, which
  needs the backend's packages. Run it after adding or changing an endpoint. For both,
  `--check` exits non-zero if the file is stale, and the test suite runs the same check.
- `python3 scripts/check_docs.py` finds broken links, missing files, unknown settings and
  unused pictures in the documentation. It is part of the test suite too.
- The pictures in `docs/images/` are taken by a script; see
  [e2e/README.md](../e2e/README.md#screenshots-for-the-documentation).
- The dashboard translates text the backend writes (alerts, timeline entries, check results,
  refusals) by recognising it. After adding or rewording such a sentence, run
  `python3 scripts/gen_backend_sentences.py`, add its Spanish to
  `frontend/src/i18n/es/backend-*.js`, and commit both. `tests/test_backend_copy.py` fails
  when the list is stale or a sentence is missing from it, and
  `frontend/src/lib/backendSentences.test.js` when one has no Spanish.

## Reporting issues

Open a GitHub issue with steps to reproduce, your OS/hardware, and relevant logs. Do
**not** open a public issue for security vulnerabilities (e.g. a way to bypass the DNS
proxy or spoof a trusted device); report them privately as described in
[SECURITY.md](../SECURITY.md).
