# Changelog

All notable changes to Home Radar are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0] — unreleased

<!-- LEAD: add overhaul highlights here -->

### Added

- Root `VERSION` file and `scripts/check_version.py`, which fails when the desktop,
  frontend, backend, Android or iOS version identifiers disagree with it.
- `docs/CONFIGURATION.md`, a reference for every `HOMERADAR_*` environment variable,
  generated from `backend/config.py` by `scripts/gen_config_docs.py`.
- `docs/TRUST_SCORE.md`, explaining exactly how device trust scores, the household score
  and the letter grade are calculated.
- `docs/TROUBLESHOOTING.md`: port 53 and systemd-resolved, Docker Desktop bridge mode, port
  8000 conflicts, lost pairing codes, desktop startup failures, DNS rollback, empty
  blocklists.
- `docs/EVALUATOR_QUICKSTART.md`, a five-minute path for judges and reviewers.
- README "Try it in 60 seconds (demo mode)" section.

### Changed

- All version identifiers are now 2.0.0 (they were 0.2.0, 0.3.0, 1.0.0 and 1.0). Android
  `versionCode` is 20000.
- `docs/SECURITY_PIPELINE.md` now describes the Isolation Forest habit model honestly,
  alongside the statistical baselines.
- `docs/ARCHITECTURE.md` directory tree matches the real `backend/` layout.
- README feature list, security wording and install commands corrected; `docker run`
  examples now set `TZ`.

### Fixed

- Removed stale "now requires pairing" wording and the contradictory instruction to open
  `http://<appliance-ip>:8000` from the appliance itself (it is `http://127.0.0.1:8000`).
- Corrected the clone URL case in `docs/CONTRIBUTING.md`.
