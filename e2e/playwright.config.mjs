import { defineConfig } from "@playwright/test";
import { existsSync } from "node:fs";

const port = process.env.E2E_PORT || "8765";
const baseURL = `http://127.0.0.1:${port}`;

// Use the preinstalled Chromium when present (sandboxes); otherwise Playwright's own.
const preinstalled = "/opt/pw-browsers/chromium";
const executablePath =
  process.env.E2E_CHROMIUM_PATH || (existsSync(preinstalled) ? preinstalled : undefined);

export default defineConfig({
  testDir: "./tests",
  // Tests share one backend + DB, so run them serially for determinism.
  workers: 1,
  fullyParallel: false,
  retries: process.env.CI ? 1 : 0,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL,
    trace: "off",
    screenshot: "only-on-failure",
    launchOptions: executablePath ? { executablePath } : {},
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  webServer: {
    command: "node scripts/serve.mjs",
    url: `${baseURL}/health`,
    reuseExistingServer: false,
    timeout: 90_000,
    stdout: "pipe",
    stderr: "pipe",
  },
});
