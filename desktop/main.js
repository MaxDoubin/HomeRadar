const { app, BrowserWindow, session, shell } = require("electron");
const { execFile, execFileSync, spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");
const lib = require("./lib");

let backendProcess = null;
let mainWindow = null;
let backendPort = null;
let backendLogPath = null;
let backendLogStream = null;
let backendOutput = [];
let backendExitDescription = "";
let backendReady = false;
let backendStopping = Promise.resolve();
let opening = null;
let quitting = false;
let backendStopped = false;

const restarts = lib.createRestartLimiter();

const LOCAL_PAGES = [path.join(__dirname, "loading.html"), path.join(__dirname, "error.html")];

function recordBackendOutput(prefix, data) {
  const text = `${prefix}${String(data)}`;
  backendOutput.push(text);
  if (backendOutput.length > 120) backendOutput = backendOutput.slice(-120);
  if (backendLogStream?.writable) backendLogStream.write(text);
}

function getBackendDiagnosticText(error) {
  const details = backendOutput.join("").trim();
  const pieces = [error?.message, backendExitDescription, details].filter(Boolean);
  return pieces.join("\n\n").slice(-12000) || "The backend exited without producing diagnostic output.";
}

function windowIsOpen() {
  return mainWindow !== null && !mainWindow.isDestroyed();
}

async function showStartupError(error) {
  if (!windowIsOpen()) return;
  const query = {
    problem: lib.problemFromOutput(backendOutput.join(""), error?.problem || "stopped"),
    details: getBackendDiagnosticText(error),
    logPath: backendLogPath || "",
  };
  await mainWindow.loadFile(LOCAL_PAGES[1], { query });
  mainWindow?.show();
}

function probeBackend(port) {
  return new Promise((resolve) => {
    const request = http.get({ hostname: "127.0.0.1", port, path: "/health", timeout: 1500 }, (response) => {
      response.resume();
      resolve(lib.isReadyResponse(response.statusCode, response.headers));
    });
    request.on("timeout", () => {
      request.destroy();
      resolve(false);
    });
    request.on("error", () => resolve(false));
  });
}

function getBackendExecutablePath() {
  const executable = process.platform === "win32" ? "homeradar-backend.exe" : "homeradar-backend";
  return app.isPackaged
    ? path.join(process.resourcesPath, executable)
    : path.join(__dirname, "resources", executable);
}

function closeBackendLog(stream = backendLogStream) {
  stream?.end();
  if (stream === backendLogStream) backendLogStream = null;
}

// Stop the backend and resolve once it is gone (or after a bounded wait).
// A PyInstaller one-file exe on Windows is a bootloader parent plus a Python
// child, so the whole tree must be killed with taskkill /T.
function stopBackend() {
  const child = backendProcess;
  const log = backendLogStream;
  backendProcess = null;
  backendPort = null;
  backendReady = false;
  if (!child || child.exitCode !== null || child.signalCode !== null) {
    closeBackendLog(log);
    return backendStopping;
  }
  backendStopping = new Promise((resolve) => {
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      closeBackendLog(log);
      resolve();
    };
    child.once("exit", finish);
    const timer = setTimeout(() => {
      try {
        child.kill("SIGKILL");
      } catch {
        // already gone
      }
      finish();
    }, 8000);
    timer.unref?.();
    try {
      if (process.platform === "win32") {
        execFile("taskkill", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true }, (error) => {
          if (error) console.error("taskkill failed", error.message);
          finish();
        });
      } else {
        child.kill("SIGTERM");
      }
    } catch (error) {
      console.error("Could not stop backend", error);
      finish();
    }
  });
  return backendStopping;
}

// Last-resort synchronous cleanup for process 'exit' (cannot await there).
function stopBackendSync() {
  const child = backendProcess;
  if (!child || child.exitCode !== null) return;
  try {
    if (process.platform === "win32") {
      execFileSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true, timeout: 5000 });
    } else {
      child.kill("SIGTERM");
    }
  } catch {
    // best effort
  }
}

async function startBackend() {
  if (backendProcess && backendReady) return;
  // Reopening the window right after closing it (macOS): let the old backend release its
  // port and the database first.
  await backendStopping;
  // An earlier attempt must not explain this one.
  backendOutput = [];
  backendExitDescription = "";

  const backendPath = getBackendExecutablePath();
  if (!fs.existsSync(backendPath)) {
    throw lib.startupError("missing", `The bundled Home Radar backend is missing: ${backendPath}`);
  }

  const dataDirectory = app.getPath("userData");
  fs.mkdirSync(dataDirectory, { recursive: true });
  // A stable port keeps the web origin (localStorage, pairing token) across launches.
  const stateFile = path.join(dataDirectory, "desktop-state.json");
  backendPort = await lib.choosePort({ stored: lib.readStoredPort(stateFile) });
  lib.writeStoredPort(stateFile, backendPort);
  backendLogPath = path.join(dataDirectory, "backend.log");
  lib.rotateLog(backendLogPath);
  backendLogStream = fs.createWriteStream(backendLogPath, { flags: "a" });
  // A full disk must not take the whole app down with an unhandled stream error.
  backendLogStream.on("error", (error) => console.error("Could not write the backend log", error.message));
  backendLogStream.write(`\n\n=== Home Radar startup ${new Date().toISOString()} ===\n`);

  const environment = lib.buildBackendEnv(process.env, {
    HOMERADAR_PARENT_PID: String(process.pid),
    HOMERADAR_API_HOST: "127.0.0.1",
    HOMERADAR_API_PORT: String(backendPort),
    HOMERADAR_DATA_DIR: dataDirectory,
    HOMERADAR_DB_PATH: path.join(dataDirectory, "homeradar.db"),
    HOMERADAR_BACKUP_DIR: path.join(dataDirectory, "backups"),
    HOMERADAR_DNS_ENABLED: "false",
    HOMERADAR_TRAFFIC_MONITOR_ENABLED: "false",
    // A desktop copy isn't a LAN appliance; phones shouldn't discover it.
    HOMERADAR_MDNS_ADVERTISE: "false",
    HOMERADAR_BLOCKLIST_AUTO_UPDATE: "true",
    PYTHONUNBUFFERED: "1",
  });

  const selectedPort = backendPort;
  backendProcess = spawn(backendPath, [], {
    env: environment,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });

  const spawnedProcess = backendProcess;
  spawnedProcess.stdout?.on("data", (data) => {
    recordBackendOutput("[stdout] ", data);
    console.log(`[backend] ${data}`);
  });
  spawnedProcess.stderr?.on("data", (data) => {
    recordBackendOutput("[stderr] ", data);
    console.error(`[backend] ${data}`);
  });
  spawnedProcess.on("error", (error) => {
    // Never started (blocked by antivirus, wrong architecture): no 'exit' event follows.
    backendExitDescription = `Backend process failed: ${error.message}`;
    recordBackendOutput("[process error] ", `${error.stack || error.message}\n`);
    if (backendProcess === spawnedProcess && spawnedProcess.pid === undefined) backendProcess = null;
  });
  const processLog = backendLogStream;
  spawnedProcess.on("close", () => closeBackendLog(processLog));
  spawnedProcess.on("exit", (code, signal) => {
    backendExitDescription = `Backend exited with code ${code ?? "unknown"} and signal ${signal ?? "none"}.`;
    recordBackendOutput("[process] ", `${backendExitDescription}\n`);
    if (backendProcess !== spawnedProcess) return; // we stopped it ourselves
    const wasInUse = backendReady;
    backendProcess = null;
    backendReady = false;
    if (wasInUse && !quitting) recoverFromCrash().catch(console.error);
  });

  try {
    await lib.waitUntilReady({
      probe: () => probeBackend(selectedPort),
      exited: () => backendProcess !== spawnedProcess,
      timeoutMs: 120000,
    });
    backendReady = true;
  } catch (error) {
    // Don't leave a hung or half-started backend running behind the error page.
    if (backendProcess === spawnedProcess) await stopBackend();
    throw error;
  }
}

async function startBackendOnAFreePort() {
  try {
    await startBackend();
  } catch (error) {
    // Another program took the port between our check and the backend's bind.
    if (!lib.isPortConflict(backendOutput.join(""))) throw error;
    await startBackend();
  }
}

// Show the loading page, start the backend if it is not running, then open the dashboard.
// `returnTo` is the page to go back to after a crash; the loading page then says what happened.
function openDashboard(returnTo = "") {
  opening ??= (async () => {
    try {
      await mainWindow.loadFile(LOCAL_PAGES[0], { query: returnTo ? { restarting: "1" } : {} });
      mainWindow?.show();
      await startBackendOnAFreePort();
      if (!windowIsOpen()) return;
      const home = `http://127.0.0.1:${backendPort}`;
      await mainWindow.loadURL(lib.isBackendOrigin(returnTo, backendPort) ? returnTo : home);
    } catch (error) {
      console.error("Home Radar startup failed", error);
      await showStartupError(error);
    }
  })().finally(() => {
    opening = null;
  });
  return opening;
}

async function recoverFromCrash() {
  if (!windowIsOpen()) return;
  if (!restarts.allow()) {
    await showStartupError(lib.startupError("crashed", backendExitDescription));
    return;
  }
  const returnTo = mainWindow.webContents.getURL();
  await opening;
  await openDashboard(returnTo);
}

function handleNavigation(event, url) {
  const currentUrl = mainWindow?.webContents.getURL() || "";
  const onErrorPage =
    lib.classifyNavigation(currentUrl, { port: backendPort, localFiles: [LOCAL_PAGES[1]] }) === "allow";
  const verdict = lib.classifyNavigation(url, {
    port: backendPort,
    localFiles: LOCAL_PAGES,
    allowActions: onErrorPage,
  });
  if (verdict === "allow") return;
  event.preventDefault();
  if (typeof verdict === "object") {
    if (verdict.action === "retry") {
      restarts.reset();
      openDashboard().catch(console.error);
    } else if (verdict.action === "open-log" && backendLogPath && fs.existsSync(backendLogPath)) {
      shell.showItemInFolder(backendLogPath);
    }
  }
}

function hardenSession() {
  const ses = session.defaultSession;
  ses.setPermissionRequestHandler((_webContents, _permission, callback) => callback(false));
  ses.setPermissionCheckHandler(() => false);
  ses.webRequest.onHeadersReceived({ urls: ["http://127.0.0.1:*/*"] }, (details, callback) => {
    const headers = { ...details.responseHeaders };
    if (lib.isBackendOrigin(details.url, backendPort)) {
      for (const key of Object.keys(headers)) {
        if (key.toLowerCase() === "content-security-policy") delete headers[key];
      }
      headers["Content-Security-Policy"] = [lib.buildCsp(backendPort)];
    }
    callback({ responseHeaders: headers });
  });
}

async function createWindow() {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.show();
    mainWindow.focus();
    return;
  }

  mainWindow = new BrowserWindow({
    width: 1360,
    height: 860,
    minWidth: 940,
    minHeight: 650,
    title: "Home Radar",
    backgroundColor: "#f6f5f1",
    show: false,
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      webSecurity: true,
    },
  });

  mainWindow.removeMenu();
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (lib.isAllowedExternalUrl(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  mainWindow.webContents.on("will-navigate", handleNavigation);
  mainWindow.webContents.on("will-redirect", handleNavigation);
  mainWindow.once("ready-to-show", () => mainWindow?.show());
  mainWindow.on("closed", () => {
    mainWindow = null;
    if (!quitting) stopBackend().catch(console.error);
  });

  // The loading page shows at once rather than leaving the window hidden for the whole
  // backend cold start. A frozen backend can take tens of seconds to unpack on the older
  // hardware this project is for, and an invisible window reads as "it didn't open".
  await openDashboard();
}

const hasSingleInstanceLock = app.requestSingleInstanceLock();
if (!hasSingleInstanceLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    } else {
      createWindow();
    }
  });

  app.whenReady().then(() => {
    hardenSession();
    return createWindow();
  });

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
}

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", (event) => {
  quitting = true;
  if (backendStopped) return;
  // Hold the quit until the backend process tree is really gone.
  event.preventDefault();
  stopBackend()
    .catch(console.error)
    .finally(() => {
      backendStopped = true;
      app.quit();
    });
});

process.on("exit", stopBackendSync);
