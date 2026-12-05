// Starts the Home Radar backend in demo mode against a throwaway data dir,
// serving the built dashboard from frontend/dist. Used by Playwright's webServer.
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
if (!existsSync(join(root, "frontend", "dist", "index.html"))) {
  console.error("frontend/dist is missing. Run: cd frontend && npm ci && npm run build");
  process.exit(1);
}
const port = process.env.E2E_PORT || "8765";
const dataDir = mkdtempSync(join(tmpdir(), "homeradar-e2e-"));
const python = process.env.E2E_PYTHON || "python3";

const child = spawn(
  python,
  ["-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", port, "--log-level", "warning"],
  {
    cwd: root,
    stdio: "inherit",
    env: {
      ...process.env,
      HOMERADAR_DEMO_MODE: "true",
      HOMERADAR_DATA_DIR: dataDir,
      HOMERADAR_DB_PATH: join(dataDir, "homeradar.db"),
      HOMERADAR_API_PORT: port,
      HOMERADAR_DNS_ENABLED: "false",
      HOMERADAR_TRAFFIC_MONITOR_ENABLED: "false",
      HOMERADAR_MDNS_ADVERTISE: "false",
      HOMERADAR_BLOCKLIST_AUTO_UPDATE: "false",
    },
  },
);

const cleanup = (code) => {
  try { rmSync(dataDir, { recursive: true, force: true }); } catch {}
  process.exit(code ?? 0);
};
child.on("exit", cleanup);
for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, () => { child.kill(sig); });
