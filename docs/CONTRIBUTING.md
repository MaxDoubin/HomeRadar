# Contributing to Home Radar

Home Radar is open source (MIT) and built in public as part of the Congressional App
Challenge 2026. Contributions, bug reports, and ideas are welcome.

## Development setup

```bash
git clone https://github.com/MaxDoubin/HomeRadar.git
cd HomeRadar

python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/python -m pytest tests/          # run the backend test suite
sudo .venv/bin/python -m backend.main      # run the API (root/CAP_NET_RAW needed for ARP scans)
```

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
  and `mypy` for Python changes (both are configured in `pyproject.toml`). The
  `deep-audit.yml` workflow additionally runs Bandit, `pip-audit`/`npm audit`, CodeQL, and
  shell/Dockerfile/secret scanning on every pull request.

## Versioning and generated docs

- The root `VERSION` file is the single source of truth for the release version. The
  desktop and frontend `package.json` (and lockfiles), the FastAPI `version=` in
  `backend/main.py`, Android `versionName` and iOS `MARKETING_VERSION` must match it. To
  bump a release, change all of them and run `python3 scripts/check_version.py`, which
  prints each identifier and exits non-zero on any mismatch. It is not wired into CI yet;
  run it before tagging a release. Also add a section to `CHANGELOG.md`.
- `docs/CONFIGURATION.md` is generated from `backend/config.py`. After adding or changing a
  `HOMERADAR_*` variable, add its meaning to `MEANINGS` in `scripts/gen_config_docs.py`, run
  `python3 scripts/gen_config_docs.py`, and commit both. `--check` exits non-zero if the
  file is stale.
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
