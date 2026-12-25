# Browser E2E smoke tests

Playwright tests that boot the real backend (demo mode, throwaway data dir) serving the built dashboard
from `frontend/dist`, then drive it in Chromium. Covers first-run setup, the Home grade, the Devices list,
a simulated alert on the Alerts page (via `POST /demo/simulate-attack`), console errors, and horizontal
overflow at 390x844 (`smoke.spec.js`); the Protection, Internet health, What happened and Privacy "Your data"
pages plus the language picker and theme toggle (`tour.spec.js`); choosing what to block for the home and
for a person (`what-to-block.spec.js`); a Mac that doesn't let Home Radar talk to the home, with
made-up answers (`mac-holds-back.spec.js`); and the wall display in English and Spanish,
including the short `/status` an unpaired remote device gets (`kiosk.spec.js`). `quickstart.spec.js` starts
`scripts/demo.py` itself and does the eight steps of [docs/EVALUATOR_QUICKSTART.md](../docs/EVALUATOR_QUICKSTART.md).

## Screenshots for the documentation

`scripts/screenshots.mjs` takes every picture in `docs/images` from the demo household, at
twice the normal size, in English and Spanish, light and dark, desktop and phone. It starts
`scripts/demo.py` itself, waits until the block lists are downloaded and refuses a picture
without the app's line "Demo household · simulated data". Take the pictures last, after every
change to how a page looks, and read their alt texts next to them. Build the dashboard first (step 2 below), then:

```bash
cd e2e
npm ci
npx playwright install chromium       # skip if Chromium is already available
node scripts/screenshots.mjs          # all pictures, or only some: home family-phone
```

Run it again after a visible change, look at the pictures, and run
`python3 scripts/check_docs.py`, which reports pictures that are too large or not used.

`accessibility.spec.js` runs [axe-core](https://github.com/dequelabs/axe-core) on every page, the device panel, the
report card, the setup wizard and the wall display, in light and dark, and in Spanish on a 320px phone. It also checks
page titles, one main heading per page, 44px controls on phones, and the keyboard. It never finishes the setup
wizard, because `smoke.spec.js` needs it untouched.

## Run locally

```bash
# 1. backend deps (once)
python -m pip install -r backend/requirements.txt

# 2. build the dashboard (once, and after frontend changes)
cd frontend && npm ci && npm run build && cd ..

# 3. run the suite
cd e2e
npm ci
npx playwright install chromium   # skip if Chromium is already available
npm test                          # same as: playwright test --trace off
```

The Playwright `webServer` starts `scripts/serve.mjs`, which runs uvicorn on `127.0.0.1:8765` with
`HOMERADAR_DEMO_MODE=true` and a temp `HOMERADAR_DATA_DIR` (deleted on exit).

Environment variables:

- `E2E_PORT` - backend port (default `8765`).
- `E2E_PYTHON` - Python interpreter with backend deps (default `python3`), e.g. `../.venv/bin/python`.
- `E2E_CHROMIUM_PATH` - Chromium binary to use. Defaults to `/opt/pw-browsers/chromium` if it exists,
  otherwise Playwright's managed browser.

Tests run serially against one shared backend; the first test completes the setup wizard and later
tests tolerate either state. Failure screenshots land in `test-results/`; the HTML report in CI is in
`playwright-report/`.
