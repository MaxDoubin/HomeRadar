"use strict";
// Runs the real main.js with a stand-in for Electron and a small stand-in backend, so
// starting, crashing, giving up and quitting are tested as the app does them.
const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const Module = require("node:module");
const os = require("node:os");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const folder = fs.mkdtempSync(path.join(os.tmpdir(), "hr-main-"));
const pidFile = path.join(folder, "backend.pid");
const backendFile = path.join(folder, "homeradar-backend");

const HEALTHY = `#!/usr/bin/env node
require("node:fs").writeFileSync(${JSON.stringify(pidFile)}, String(process.pid));
require("node:http").createServer((_request, response) => {
  response.writeHead(200, { "X-HomeRadar-API-Version": "2" });
  response.end("{}");
}).listen(Number(process.env.HOMERADAR_API_PORT), "127.0.0.1");
`;
const TOO_OLD = `#!/usr/bin/env node
console.error("backend.db.migrations.SchemaTooNewError: database schema version 9");
process.exit(1);
`;

function installBackend(source) {
  fs.writeFileSync(backendFile, source, { mode: 0o755 });
}

class FakeWindow extends EventEmitter {
  static open = [];
  static getAllWindows() {
    return FakeWindow.open;
  }
  constructor() {
    super();
    this.pages = [];
    this.webContents = Object.assign(new EventEmitter(), {
      getURL: () => this.pages.at(-1) || "",
      setWindowOpenHandler: (handler) => (this.openLink = handler),
    });
    FakeWindow.open.push(this);
  }
  async loadFile(file, { query = {} } = {}) {
    const url = pathToFileURL(file);
    url.search = new URLSearchParams(query).toString();
    this.pages.push(url.href);
  }
  async loadURL(url) {
    this.pages.push(new URL(url).href);
  }
  // What a click on a link in the page does.
  click(url) {
    this.webContents.emit("will-navigate", { preventDefault() {} }, url);
  }
  isDestroyed() {
    return false;
  }
  isMinimized() {
    return false;
  }
  show() {}
  focus() {}
  removeMenu() {}
}

const opened = [];
const app = Object.assign(new EventEmitter(), {
  isPackaged: true,
  exited: false,
  getPath: () => path.join(folder, "data"),
  requestSingleInstanceLock: () => true,
  whenReady: () => Promise.resolve(),
  quit() {
    let held = false;
    app.emit("before-quit", { preventDefault: () => (held = true) });
    if (!held) app.exited = true;
  },
});
const electron = {
  app,
  BrowserWindow: FakeWindow,
  session: {
    defaultSession: {
      setPermissionRequestHandler() {},
      setPermissionCheckHandler() {},
      webRequest: { onHeadersReceived() {} },
    },
  },
  shell: { openExternal: (url) => opened.push(url), showItemInFolder() {} },
};

async function until(what, condition) {
  const deadline = Date.now() + 30000;
  while (!condition()) {
    assert.ok(Date.now() < deadline, `never happened: ${what}`);
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
}

const running = (pid) => {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
};
const pageName = (url) => path.basename(new URL(url).pathname);
const query = (url) => new URL(url).searchParams;

test("the app from its first start to quitting", { skip: process.platform === "win32" }, async (t) => {
  installBackend(HEALTHY);
  process.resourcesPath = folder;
  const load = Module._load;
  Module._load = (request, ...rest) => (request === "electron" ? electron : load(request, ...rest));
  t.mock.method(console, "error", () => {});
  t.mock.method(console, "log", () => {});
  t.after(() => {
    Module._load = load;
    fs.rmSync(folder, { recursive: true, force: true });
  });
  require("../main");
  await until("the window", () => FakeWindow.open.length === 1);
  const [window] = FakeWindow.open;
  const page = () => window.pages.at(-1);
  const onDashboard = () => page().startsWith("http://127.0.0.1:");
  const crash = () => process.kill(Number(fs.readFileSync(pidFile, "utf8")), "SIGKILL");

  await t.test("the first start shows the ordinary loading page, then the dashboard", async () => {
    await until("the dashboard", () => window.pages.length === 2 && onDashboard());
    assert.equal(pageName(window.pages[0]), "loading.html");
    assert.equal(query(window.pages[0]).has("restarting"), false);
  });

  await t.test("a crash says so and leads back to the same page, three times", async () => {
    const place = `${new URL(page()).origin}/#/family`;
    window.pages.push(place);
    for (let count = 1; count <= 3; count += 1) {
      const before = window.pages.length;
      crash();
      await until(`restart ${count}`, () => window.pages.length === before + 2);
      assert.equal(pageName(window.pages[before]), "loading.html");
      assert.equal(query(window.pages[before]).get("restarting"), "1");
      assert.equal(page(), place);
    }
  });

  await t.test("the fourth crash asks instead of trying for ever", async () => {
    crash();
    await until("the error page", () => pageName(page()) === "error.html");
    assert.equal(query(page()).get("problem"), "crashed");
  });

  await t.test("Try again starts it, as a normal start", async () => {
    const before = window.pages.length;
    window.click("homeradar-action://retry");
    await until("the dashboard", () => window.pages.length === before + 2 && onDashboard());
    assert.equal(query(window.pages[before]).has("restarting"), false);
  });

  await t.test("a backend that names its problem gets the page for it", async () => {
    installBackend(TOO_OLD);
    crash();
    await until("the error page", () => pageName(page()) === "error.html");
    assert.equal(query(page()).get("problem"), "newer-data");
    fs.rmSync(backendFile);
    window.click("homeradar-action://retry");
    await until("the missing part", () => query(page()).get("problem") === "missing");
  });

  await t.test("the download link opens in the browser, never in the window", () => {
    const [, link] = fs.readFileSync(path.join(__dirname, "..", "error.html"), "utf8").match(/href="(https:[^"]+)"/);
    assert.deepEqual(window.openLink({ url: link }), { action: "deny" });
    assert.deepEqual(opened, [link]);
  });

  await t.test("quitting waits until the backend is gone", async () => {
    installBackend(HEALTHY);
    window.click("homeradar-action://retry");
    await until("the dashboard", onDashboard);
    const pid = Number(fs.readFileSync(pidFile, "utf8"));
    app.quit();
    assert.equal(app.exited, false);
    await until("the end", () => app.exited);
    assert.equal(running(pid), false);
  });
});
