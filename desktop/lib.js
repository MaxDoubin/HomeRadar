"use strict";
// Pure, Electron-free logic for main.js so it can be unit tested with node:test.

const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const { fileURLToPath } = require("node:url");

const LOOPBACK_HOST = "127.0.0.1";
const PREFERRED_PORT = 18000;
const GITHUB_REPO_PATH = "/MaxDoubin/HomeRadar";
const ACTION_PROTOCOL = "homeradar-action:";
const MAX_LOG_BYTES = 1024 * 1024;

// Variables the backend may inherit. Compared case-insensitively because
// Windows environment names are case-insensitive. HOMERADAR_* is handled
// separately so stray SMTP/PYTHONPATH/cloud-credential values from a shell never
// leak in. Proxy settings are kept deliberately: dropping them would silently
// break outbound updates for users behind a proxy.
const ENV_ALLOW_LIST = [
  "PATH", "PATHEXT", "HOME", "USERPROFILE", "USER", "USERNAME", "LOGNAME", "USERDOMAIN",
  "TEMP", "TMP", "TMPDIR", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC",
  "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
  "COMPUTERNAME", "OS", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
  "HOMEDRIVE", "HOMEPATH",
  "LANG", "LANGUAGE", "TZ", "SHELL", "XDG_RUNTIME_DIR", "SSL_CERT_FILE", "SSL_CERT_DIR",
  // Blocklist/KEV updates must still work behind a corporate or home proxy.
  "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
];

function buildBackendEnv(parentEnv, overrides = {}) {
  const allowed = new Set(ENV_ALLOW_LIST);
  const env = {};
  for (const [key, value] of Object.entries(parentEnv || {})) {
    if (value === undefined) continue;
    const upper = key.toUpperCase();
    if (allowed.has(upper) || upper.startsWith("HOMERADAR_") || upper.startsWith("LC_")) {
      env[key] = value;
    }
  }
  return { ...env, ...overrides };
}

function parseUrl(value) {
  try {
    return new URL(String(value));
  } catch {
    return null;
  }
}

function sameFile(url, filePath) {
  try {
    return path.resolve(fileURLToPath(url)) === path.resolve(filePath);
  } catch {
    return false;
  }
}

function isBackendOrigin(url, port) {
  const parsed = typeof url === "string" ? parseUrl(url) : url;
  return (
    Boolean(port) &&
    parsed !== null &&
    parsed.origin === `http://${LOOPBACK_HOST}:${port}` &&
    // URL#origin ignores credentials; refuse http://user:pw@127.0.0.1:port/ anyway.
    parsed.username === "" &&
    parsed.password === ""
  );
}

// Decide what to do with an in-window navigation or redirect.
// Returns "allow", "deny", or { action: "retry" | "open-log" }.
function classifyNavigation(rawUrl, { port, localFiles = [], allowActions = false }) {
  const parsed = parseUrl(rawUrl);
  if (!parsed) return "deny";
  if (parsed.protocol === ACTION_PROTOCOL) {
    const action = parsed.hostname || parsed.pathname.replace(/^\/+/, "");
    if (allowActions && (action === "retry" || action === "open-log")) return { action };
    return "deny";
  }
  if (parsed.protocol === "http:") return isBackendOrigin(parsed, port) ? "allow" : "deny";
  if (parsed.protocol === "file:") {
    return localFiles.some((file) => sameFile(parsed, file)) ? "allow" : "deny";
  }
  return "deny";
}

function isAllowedExternalUrl(rawUrl) {
  const parsed = parseUrl(rawUrl);
  return (
    parsed !== null &&
    parsed.protocol === "https:" &&
    parsed.hostname === "github.com" &&
    parsed.port === "" &&
    parsed.username === "" &&
    parsed.password === "" &&
    (parsed.pathname === GITHUB_REPO_PATH || parsed.pathname.startsWith(`${GITHUB_REPO_PATH}/`))
  );
}

function buildCsp(port) {
  const origin = `http://${LOOPBACK_HOST}:${port}`;
  return [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    `connect-src 'self' ws://${LOOPBACK_HOST}:${port} ${origin}`,
    "worker-src 'self'",
    "manifest-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

function isPortFree(port, host = LOOPBACK_HOST) {
  return new Promise((resolve) => {
    const server = net.createServer();
    server.unref();
    server.once("error", () => resolve(false));
    server.listen(port, host, () => server.close(() => resolve(true)));
  });
}

function getFreePort(host = LOOPBACK_HOST) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, host, () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

function validPort(value) {
  return Number.isInteger(value) && value >= 1024 && value <= 65535;
}

// Prefer the port saved last time (a stable origin keeps localStorage and the
// pairing token), then the default, then any free port.
async function choosePort({ stored, preferred = PREFERRED_PORT, isFree = isPortFree, getFree = getFreePort }) {
  const candidates = [stored, preferred].filter(validPort);
  for (const candidate of [...new Set(candidates)]) {
    if (await isFree(candidate)) return candidate;
  }
  return getFree();
}

function readStoredPort(stateFile, fsImpl = fs) {
  try {
    const value = JSON.parse(fsImpl.readFileSync(stateFile, "utf8")).port;
    return validPort(value) ? value : null;
  } catch {
    return null;
  }
}

function writeStoredPort(stateFile, port, fsImpl = fs) {
  try {
    fsImpl.writeFileSync(stateFile, JSON.stringify({ port }));
  } catch {
    // Not fatal: the next launch just picks a port again.
  }
}

// Keep one previous log generation once the live log passes maxBytes.
function rotateLog(logPath, maxBytes = MAX_LOG_BYTES, fsImpl = fs) {
  try {
    if (fsImpl.statSync(logPath).size <= maxBytes) return false;
    fsImpl.renameSync(logPath, `${logPath}.1`);
    return true;
  } catch {
    return false;
  }
}

// A response only counts when it is really our backend: another program that took the
// port must never be shown inside the Home Radar window.
function isReadyResponse(statusCode, headers = {}) {
  return statusCode === 200 && Boolean(headers["x-homeradar-api-version"]);
}

// Poll until the backend answers. `probe` resolves true when it is ready, `exited`
// returns true once the process is gone. Errors carry a `problem` for the error page.
async function waitUntilReady({
  probe,
  exited,
  timeoutMs,
  intervalMs = 250,
  now = Date.now,
  sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
}) {
  const deadline = now() + timeoutMs;
  while (now() < deadline) {
    if (exited()) throw startupError("stopped", "The Home Radar backend exited during startup.");
    if (await probe()) return;
    await sleep(intervalMs);
  }
  throw startupError("timeout", `The backend was not ready within ${Math.round(timeoutMs / 1000)} seconds.`);
}

// Every reason the error page can explain; page-text.js has the words for each.
const PROBLEMS = ["stopped", "timeout", "crashed", "missing", "newer-data", "disk-full"];

// `problem` picks the family-facing words in error.html; the message is for the details.
function startupError(problem, message) {
  if (!PROBLEMS.includes(problem)) throw new TypeError(`No words for the problem "${problem}"`);
  return Object.assign(new Error(message), { problem });
}

// Causes the backend names in its own output, more useful than "it stopped".
function problemFromOutput(output, fallback) {
  if (/SchemaTooNewError|newer than this release supports/.test(output)) return "newer-data";
  if (/No space left on device|database or disk is full|WinError 112/i.test(output)) return "disk-full";
  return fallback;
}

function isPortConflict(output) {
  return /address already in use|Errno (?:48|98)\b|(?:WinError|Errno) 100(?:48|13)\b/i.test(output);
}

// A backend that stops while the family is using it is started again, but not forever.
function createRestartLimiter({ max = 3, windowMs = 10 * 60 * 1000, now = Date.now } = {}) {
  let restarts = [];
  return {
    allow() {
      const cutoff = now() - windowMs;
      restarts = restarts.filter((at) => at > cutoff);
      if (restarts.length >= max) return false;
      restarts.push(now());
      return true;
    },
    reset() {
      restarts = [];
    },
  };
}

module.exports = {
  ACTION_PROTOCOL,
  ENV_ALLOW_LIST,
  MAX_LOG_BYTES,
  PREFERRED_PORT,
  PROBLEMS,
  buildBackendEnv,
  buildCsp,
  choosePort,
  classifyNavigation,
  createRestartLimiter,
  getFreePort,
  isAllowedExternalUrl,
  isBackendOrigin,
  isPortConflict,
  isPortFree,
  isReadyResponse,
  problemFromOutput,
  readStoredPort,
  rotateLog,
  startupError,
  waitUntilReady,
  writeStoredPort,
};
