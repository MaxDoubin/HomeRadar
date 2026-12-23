"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const lib = require("../lib");

const root = path.join(__dirname, "..");
const files = [path.join(root, "loading.html"), path.join(root, "error.html")];
const classify = (url, extra = {}) => lib.classifyNavigation(url, { port: 5000, localFiles: files, ...extra });

test("navigation allows only the exact backend origin", () => {
  assert.equal(classify("http://127.0.0.1:5000/"), "allow");
  assert.equal(classify("http://127.0.0.1:5000/devices?x=1#y"), "allow");
  assert.equal(classify("http://127.0.0.1:50001/"), "deny");
  assert.equal(classify("http://127.0.0.1:5000.evil.example/"), "deny");
  assert.equal(classify("http://127.0.0.1@evil.example:5000/"), "deny");
  assert.equal(classify("http://user@127.0.0.1:5000/"), "deny");
  assert.equal(classify("http://u:p@127.0.0.1:5000/"), "deny");
  assert.equal(classify("HTTP://127.0.0.1:5000/x"), "allow");
  assert.equal(classify("http://127.0.0.1:5000/", { port: null }), "deny");
  assert.equal(classify("https://127.0.0.1:5000/"), "deny");
  assert.equal(classify("http://localhost:5000/"), "deny");
  assert.equal(classify("not a url"), "deny");
  assert.equal(classify("javascript:alert(1)"), "deny");
});

test("navigation allows only the bundled local pages", () => {
  assert.equal(classify(`${pathToFileURL(files[1]).href}?message=hi`), "allow");
  assert.equal(classify("file:///etc/passwd"), "deny");
});

test("page actions are only honoured when allowed", () => {
  assert.equal(classify("homeradar-action://retry"), "deny");
  assert.deepEqual(classify("homeradar-action://retry", { allowActions: true }), { action: "retry" });
  assert.deepEqual(classify("homeradar-action://open-log", { allowActions: true }), { action: "open-log" });
  assert.equal(classify("homeradar-action://format-disk", { allowActions: true }), "deny");
});

test("error.html action links are recognised by the navigation filter", () => {
  const html = fs.readFileSync(files[1], "utf8");
  const hrefs = [...html.matchAll(/href="(homeradar-action:[^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(hrefs.sort(), ["homeradar-action://open-log", "homeradar-action://retry"]);
  for (const href of hrefs) {
    assert.equal(typeof classify(href, { allowActions: true }), "object", href);
  }
});

test("external links are limited to the repository", () => {
  const ok = [
    "https://github.com/MaxDoubin/HomeRadar",
    "https://github.com/MaxDoubin/HomeRadar/",
    "https://github.com/MaxDoubin/HomeRadar/issues/1",
    "HTTPS://GITHUB.COM/MaxDoubin/HomeRadar",
  ];
  const bad = [
    "https://github.com/MaxDoubin/HomeRadar-evil",
    "https://github.com/MaxDoubin/HomeRadarX/y",
    "http://github.com/MaxDoubin/HomeRadar",
    "https://github.com.evil.example/MaxDoubin/HomeRadar",
    "https://evil@github.com/MaxDoubin/HomeRadar",
    "https://github.com:444/MaxDoubin/HomeRadar",
    "https://user:pw@github.com/MaxDoubin/HomeRadar",
    "https://github.com./MaxDoubin/HomeRadar",
    "https://github.com/MaxDoubin/HomeRadar/../../evil/x",
    "file:///MaxDoubin/HomeRadar",
    "garbage",
  ];
  for (const u of ok) assert.equal(lib.isAllowedExternalUrl(u), true, u);
  for (const u of bad) assert.equal(lib.isAllowedExternalUrl(u), false, u);
});

test("backend env is allow-listed", () => {
  const env = lib.buildBackendEnv(
    {
      PATH: "/bin", SystemRoot: "C:\\Windows", TEMP: "/tmp", LC_ALL: "C",
      HOMERADAR_TOKEN: "t", HTTPS_PROXY: "http://p", PYTHONPATH: "/evil", SMTP_PASSWORD: "s",
      AWS_SECRET_ACCESS_KEY: "k",
    },
    { HOMERADAR_API_PORT: "1" },
  );
  assert.deepEqual(
    Object.keys(env).sort(),
    ["HOMERADAR_API_PORT", "HOMERADAR_TOKEN", "HTTPS_PROXY", "LC_ALL", "PATH", "SystemRoot", "TEMP"].sort(),
  );
});

test("CSP pins the loopback origin", () => {
  const csp = lib.buildCsp(5000);
  assert.match(csp, /default-src 'self'/);
  assert.match(csp, /ws:\/\/127\.0\.0\.1:5000/);
  assert.match(csp, /object-src 'none'/);
});

test("choosePort prefers stored, then default, then any free port", async () => {
  const free = new Set([18000, 20000]);
  const isFree = async (p) => free.has(p);
  const getFree = async () => 33333;
  assert.equal(await lib.choosePort({ stored: 20000, isFree, getFree }), 20000);
  assert.equal(await lib.choosePort({ stored: 20001, isFree, getFree }), 18000);
  assert.equal(await lib.choosePort({ stored: null, isFree, getFree }), 18000);
  free.clear();
  assert.equal(await lib.choosePort({ stored: 20000, isFree, getFree }), 33333);
});

test("isPortFree sees a busy port", async () => {
  const server = net.createServer();
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const { port } = server.address();
  assert.equal(await lib.isPortFree(port), false);
  await new Promise((r) => server.close(r));
  assert.equal(await lib.isPortFree(port), true);
});

test("stored port round-trips and rejects junk", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hr-"));
  const state = path.join(dir, "state.json");
  assert.equal(lib.readStoredPort(state), null);
  lib.writeStoredPort(state, 18001);
  assert.equal(lib.readStoredPort(state), 18001);
  fs.writeFileSync(state, JSON.stringify({ port: 80 }));
  assert.equal(lib.readStoredPort(state), null);
  fs.writeFileSync(state, "{bad");
  assert.equal(lib.readStoredPort(state), null);
});

test("rotateLog moves only oversized logs", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hr-"));
  const log = path.join(dir, "backend.log");
  fs.writeFileSync(log, "x".repeat(10));
  assert.equal(lib.rotateLog(log, 100), false);
  assert.equal(lib.rotateLog(log, 5), true);
  assert.equal(fs.existsSync(log), false);
  assert.equal(fs.readFileSync(`${log}.1`, "utf8").length, 10);
  assert.equal(lib.rotateLog(path.join(dir, "missing.log"), 5), false);
});

test("the Linux launcher drops the sandbox only when nothing lets it start", { skip: process.platform !== "linux" }, () => {
  const { LINUX_LAUNCHER } = require("../afterPack");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hr-launcher-"));
  const file = (name, text, mode = 0o644) => {
    fs.writeFileSync(path.join(dir, name), text);
    fs.chmodSync(path.join(dir, name), mode);
    return path.join(dir, name);
  };
  const { execFileSync } = require("node:child_process");
  const start = (restricted, profile, helperMode) => {
    file("app.bin", "#!/bin/sh\necho \"$@\"\n", 0o755);
    file("chrome-sandbox", "", helperMode);
    const launcher = file("app", LINUX_LAUNCHER.replaceAll("@@BIN@@", "app.bin")
      .replaceAll("/proc/sys/kernel/apparmor_restrict_unprivileged_userns", file("restricted", restricted))
      .replaceAll("/proc/self/attr/current", profile === null ? path.join(dir, "missing") : file("profile", profile)), 0o755);
    return execFileSync(launcher, ["--x"], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim();
  };
  try {
    assert.equal(start("1\n", "unconfined\n", 0o755), "--no-sandbox --x");
    assert.equal(start("1\n", null, 0o755), "--no-sandbox --x");
    assert.equal(start("1\n", "homeradar (unconfined)\n", 0o755), "--x"); // the .deb's profile
    assert.equal(start("1\n", "unconfined\n", 0o4755), "--x");
    assert.equal(start("0\n", "unconfined\n", 0o755), "--x");
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
