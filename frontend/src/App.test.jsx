import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// vi.hoisted() gives us mock fns that exist before vi.mock's factory (which is hoisted
// above imports) runs, so the factory can close over them - and the test bodies below can
// still reach the very same fn objects to configure/inspect them per test.
const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  dashboardSocket: vi.fn(),
  setStoredToken: vi.fn(),
  reauthenticate: vi.fn(),
}));

vi.mock("./api", () => ({
  api: mocks.api,
  dashboardSocket: mocks.dashboardSocket,
  setStoredToken: mocks.setStoredToken,
  reauthenticate: mocks.reauthenticate,
}));

import App from "./App";
import { openLine } from "./test/openLine";

// ---- fixtures -------------------------------------------------------------

const deviceTrusted = {
  id: 1,
  hostname: "kitchen-echo",
  vendor: "Amazon",
  model: "Echo Dot",
  ip: "192.168.1.10",
  mac: "AA:BB:CC:DD:EE:01",
  device_type: "smart_speaker",
  is_authorized: 1,
  trust_score: 92,
  last_seen: new Date().toISOString(),
  fingerprint_confidence: 0.9,
};

const devicePending = {
  id: 2,
  hostname: "unknown-iot",
  vendor: "Shenzhen Foo",
  model: "Cam1",
  ip: "192.168.1.20",
  mac: "AA:BB:CC:DD:EE:02",
  device_type: "iot_camera",
  is_authorized: 0,
  trust_score: 40,
  last_seen: new Date().toISOString(),
  fingerprint_confidence: 0.5,
};

const alertOpen1 = {
  id: 101,
  title: "New device joined the network",
  description: "An unrecognized device connected.",
  severity: "warn",
  is_resolved: false,
  created_at: new Date().toISOString(),
};

const alertOpen2 = {
  id: 102,
  title: "Port scan detected",
  description: "Repeated connection attempts observed.",
  severity: "danger",
  is_resolved: false,
  created_at: new Date().toISOString(),
};

const trafficFixture = {
  queries: 120,
  blocked: 5,
  bytes_sent: 1000,
  bytes_received: 2000,
  timeline: [],
  top_domains: [{ domain: "example.com", count: 10 }],
};

const statusFixture = {
  security_score: 88,
  open_alert_count: 2,
  device_count: 2,
  blocklist_domains: 50,
};

const dashboardFixture = {
  status: statusFixture,
  devices: [deviceTrusted, devicePending],
  alerts: [alertOpen1, alertOpen2],
  traffic: trafficFixture,
};

const settingsFixture = {
  household_name: "Test Home",
  digest_email: "",
  dns_upstream: "1.1.1.1",
  notifications_enabled: false,
};

const healthFixture = {
  status: "healthy",
  database: "ok",
  disk: { free_percent: 80 },
  dns: { enabled: true },
  warnings: [],
};

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

// Default mock implementation for api(), dispatching on path. Individual tests can
// override with mocks.api.mockImplementation(...) for scenario-specific behavior.
function defaultApiImpl(path, options = {}) {
  if (path === "/dashboard") return Promise.resolve(clone(dashboardFixture));
  if (path === "/setup" && options.method === "POST") return Promise.resolve({ complete: true });
  if (path === "/setup") return Promise.resolve({ complete: true });
  if (path === "/scan") return Promise.resolve({});
  if (/^\/alerts\/\d+$/.test(path)) return Promise.resolve({});
  if (/^\/devices\/\d+\/trust$/.test(path)) return Promise.resolve({ reasons: ["Known vendor", "Long connection history"] });
  if (/^\/devices\/\d+\/traffic/.test(path)) return Promise.resolve([]);
  if (/^\/devices\/\d+\/policy$/.test(path) && options.method === "PUT") return Promise.resolve(JSON.parse(options.body));
  if (/^\/devices\/\d+\/policy$/.test(path)) return Promise.resolve({ internet_enabled: true, block_start: null, block_end: null, blocked_domains: [] });
  if (/^\/devices\/\d+\/findings$/.test(path)) return Promise.resolve([]);
  if (/^\/devices\/(\d+)\/authorization$/.test(path)) {
    const id = Number(path.match(/^\/devices\/(\d+)\/authorization$/)[1]);
    const { state } = JSON.parse(options.body);
    const original = dashboardFixture.devices.find((d) => d.id === id) || {};
    return Promise.resolve({ ...clone(original), is_authorized: state });
  }
  if (path === "/settings") return Promise.resolve(clone(settingsFixture));
  // Home only calls devices "protected" when the appliance says their lookups go through it.
  if (path === "/protection/status") return Promise.resolve({ level: "protected", protected_devices: 2, total_devices: 2, dns_filtering_enabled: true });
  if (path === "/health") return Promise.resolve(clone(healthFixture));
  if (path === "/backups") return Promise.resolve({ backups: [] });
  if (path === "/pair/start") return Promise.resolve({ code: "123456", expires_in: 600 });
  if (path === "/pair/regenerate") return Promise.resolve({ token: "new-token-xyz" });
  // The app has grown additional panels/endpoints since this suite was written
  // (blocklists status, etc.) that aren't under test here -- resolve them
  // harmlessly rather than rejecting, so unrelated screens don't blow up tests
  // that never asserted on those calls in the first place.
  return Promise.resolve({});
}

let snapshotCallback;
let fakeSocket;

beforeEach(() => {
  vi.clearAllMocks();
  snapshotCallback = null;
  fakeSocket = { close: vi.fn(), onclose: null, onerror: null };
  mocks.dashboardSocket.mockImplementation((cb) => {
    snapshotCallback = cb;
    return fakeSocket;
  });
  mocks.api.mockImplementation(defaultApiImpl);
  mocks.setStoredToken.mockImplementation(() => {});
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function renderApp() {
  const utils = render(<App />);
  await screen.findByTestId("overview");
  return utils;
}

// ---- initial render / navigation ------------------------------------------

describe("App navigation", () => {
  it("renders Overview by default and switches pages via the sidebar", async () => {
    await renderApp();

    const nav = screen.getByRole("navigation");
    const user = userEvent.setup();

    await user.click(within(nav).getByRole("button", { name: /devices/i }));
    await screen.findByRole("button", { name: /^scan network$/i });
    expect(screen.queryByTestId("overview")).not.toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: "What happened" }));
    await user.click(screen.getByRole("tab", { name: "Website lookups" }));
    await screen.findByRole("heading", { level: 1, name: "Website lookups" });
    expect(screen.queryByRole("button", { name: /^scan network$/i })).not.toBeInTheDocument();

    await user.click(within(nav).getByRole("button", { name: /alerts/i }));
    await screen.findByText(alertOpen1.title);
    expect(screen.getByText(alertOpen2.title)).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /resolve/i }).length).toBeGreaterThan(0);

    await user.click(within(nav).getByRole("button", { name: /settings/i }));
    await screen.findByRole("button", { name: /save settings/i });
    expect(screen.queryByText(alertOpen1.title)).not.toBeInTheDocument();
  });
});

describe("Demo label", () => {
  const withStatus = (extra) => mocks.api.mockImplementation((path, options) => (path === "/dashboard"
    ? Promise.resolve({ ...clone(dashboardFixture), status: { ...statusFixture, ...extra } })
    : defaultApiImpl(path, options)));

  it("stays on every page while the household is simulated", async () => {
    withStatus({ demo_mode: true, simulated_household: true });
    await renderApp();
    expect(screen.getByText("Demo household · simulated data")).toBeInTheDocument();
    await userEvent.setup().click(within(screen.getByRole("navigation")).getByRole("button", { name: "What happened" }));
    await screen.findByRole("heading", { level: 1, name: "What happened" });
    expect(screen.getByText("Demo household · simulated data")).toBeInTheDocument();
  });

  it("never appears over a real home, not even with the demo buttons on", async () => {
    withStatus({ demo_mode: true, simulated_household: false });
    await renderApp();
    expect(screen.queryByText(/simulated data/)).toBeNull();
  });
});

// ---- run scan feedback ------------------------------------------------
// Regression guard: POST /scan used to be fired-and-forgotten with no catch
// block at all, so a network/desktop-app scan that found 0 devices (or that
// outright failed) looked identical to doing nothing -- no count, no error,
// nothing on screen.

describe("Run scan feedback", () => {
  it("reports how many devices a scan found", async () => {
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === "/scan") return Promise.resolve({ devices_found: 3, devices: [] });
      return defaultApiImpl(path, options);
    });
    await renderApp();
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: /^run scan$/i }));

    await screen.findByText(/scan complete.*found 3 devices/i);
  });

  it("tells the user when a scan finds nothing, instead of looking like a no-op", async () => {
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === "/scan") return Promise.resolve({ devices_found: 0, devices: [] });
      return defaultApiImpl(path, options);
    });
    await renderApp();
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: /^run scan$/i }));

    await screen.findByText(/scan complete.*no devices responded/i);
  });

  it.each([0, 1])("doesn't pass %i devices off as the home while a Mac holds Home Radar back", async (found) => {
    let lanAccess = "held_back";
    mocks.api.mockImplementation(async (path, options = {}) => {
      if (path === "/scan") return { devices_found: found, devices: [], lan_access: "held_back" };
      const result = await defaultApiImpl(path, options);
      return path === "/dashboard" ? { ...result, status: { ...result.status, lan_access: lanAccess } } : result;
    });
    await renderApp();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^run scan$/i }));

    const text = "Your Mac is holding Home Radar back, so this scan couldn't find most of your devices.";
    const toast = (await screen.findByRole("button", { name: "Dismiss notification" })).closest(".toast");
    expect(toast).toHaveTextContent(text);
    expect(toast).not.toHaveClass("toast-success");
    await waitFor(() => expect(document.querySelector(".scan-result")).toHaveTextContent("Your Mac is holding Home Radar back"));
    expect(screen.queryByText(/scan complete|scan finished/i)).toBeNull();

    await user.click(within(toast).getByRole("button", { name: "See how to fix it" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Am I protected?" })).toBeInTheDocument();
    // The Mac lets it through: the old result is no longer true.
    lanAccess = "ok";
    act(() => mocks.dashboardSocket.mock.calls.at(-1)[0]({ status: { lan_access: "ok" } }));
    await waitFor(() => expect(document.querySelector(".scan-result")).toBeNull());
  });

  it("shows the way to the steps for the Mac from the Privacy tab too, and only leaves it out beside them", async () => {
    mocks.api.mockImplementation(async (path, options = {}) => {
      if (path === "/scan") return { devices_found: 0, devices: [], lan_access: "held_back" };
      const result = await defaultApiImpl(path, options);
      return path === "/dashboard" ? { ...result, status: { ...result.status, lan_access: "held_back" } } : result;
    });
    await renderApp();
    const user = userEvent.setup();
    const scan = async () => {
      await user.click(screen.getByRole("button", { name: /^run scan$/i }));
      return (await screen.findByRole("button", { name: "Dismiss notification" })).closest(".toast");
    };
    await user.click(within(screen.getByRole("navigation", { name: "Primary" })).getByRole("button", { name: "Protection" }));
    await user.click(screen.getByRole("tab", { name: "Privacy" }));
    const toast = await scan();
    await user.click(within(toast).getByRole("button", { name: "See how to fix it" }));
    expect(await screen.findByRole("tab", { name: "Protection" })).toHaveAttribute("aria-selected", "true");
    await waitFor(() => expect(document.querySelector(".toast")).toBeNull());
    expect(within(await scan()).queryByRole("button", { name: "See how to fix it" })).toBeNull();
  });

  it("says a demo does not scan, instead of blaming the Wi-Fi", async () => {
    mocks.api.mockImplementation((path, options) => (path === "/scan"
      ? Promise.resolve({ devices_found: 0, devices: [], simulated: true })
      : defaultApiImpl(path, options)));
    await renderApp();
    await userEvent.setup().click(screen.getByRole("button", { name: /^run scan$/i }));
    expect((await screen.findAllByText("This demo doesn't scan. The network around it is left alone.")).length).toBeGreaterThan(0);
    expect(screen.queryByText(/no devices/i)).toBeNull();
  });

  it("surfaces a scan failure instead of swallowing it silently", async () => {
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === "/scan") return Promise.reject(new Error("Backend unreachable"));
      return defaultApiImpl(path, options);
    });
    await renderApp();
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: /^run scan$/i }));

    await screen.findByText(/scan failed: backend unreachable/i);
  });
});

// ---- devices search filter ---------------------------------------------

describe("Devices search filter", () => {
  it("filters the device list to matching rows only", async () => {
    const { container } = await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /devices/i }));
    await screen.findByRole("button", { name: /^scan network$/i });

    const panel = container.querySelector(".devices-panel.full");
    expect(within(panel).getByText("kitchen-echo")).toBeInTheDocument();
    expect(within(panel).getByText("unknown-iot")).toBeInTheDocument();

    const search = screen.getByPlaceholderText(/search name, ip, mac, vendor/i);
    await user.type(search, "kitchen");

    expect(within(panel).getByText("kitchen-echo")).toBeInTheDocument();
    expect(within(panel).queryByText("unknown-iot")).not.toBeInTheDocument();
  });
});

// ---- alert resolve action ------------------------------------------------

describe("the alert about a lost email password", () => {
  it("opens Settings at Messages, where the weekly email is", async () => {
    mocks.api.mockImplementation((path, options) => (path === "/dashboard"
      ? Promise.resolve({ ...clone(dashboardFixture), alerts: [{ id: 77, device_id: null, severity: "info", title: "Type your email password again", description: "", created_at: "2026-01-04T10:00:00+00:00" }] })
      : defaultApiImpl(path, options)));
    await renderApp();
    const user = userEvent.setup();
    const nav = within(screen.getByRole("navigation"));
    await user.click(nav.getByRole("button", { name: /alerts/i }));
    await user.click(await screen.findByRole("button", { name: "Go to Weekly email" }));
    await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "Messages" })).toHaveFocus());
    // The menu opens Settings at the top again.
    await user.click(nav.getByRole("button", { name: /alerts/i }));
    await user.click(nav.getByRole("button", { name: /settings/i }));
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Settings" })).toHaveFocus());
  });
});

describe("Alerts resolve action", () => {
  it("PATCHes /alerts/{id} with {resolved:true} and reloads the dashboard", async () => {
    await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /alerts/i }));
    await screen.findByText(alertOpen1.title);

    const dashboardCallsBefore = mocks.api.mock.calls.filter((c) => c[0] === "/dashboard").length;

    const card = screen.getByText(alertOpen1.title).closest(".alert-card");
    await user.click(within(card).getByRole("button", { name: /resolve/i }));

    await waitFor(() => {
      const resolveCall = mocks.api.mock.calls.find((c) => c[0] === `/alerts/${alertOpen1.id}`);
      expect(resolveCall).toBeTruthy();
      expect(resolveCall[1].method).toBe("PATCH");
      expect(JSON.parse(resolveCall[1].body)).toEqual({ resolved: true });
    });

    await waitFor(() => {
      const dashboardCallsAfter = mocks.api.mock.calls.filter((c) => c[0] === "/dashboard").length;
      expect(dashboardCallsAfter).toBeGreaterThan(dashboardCallsBefore);
    });
  });
});

// ---- device authorize / block actions -----------------------------------

describe("Device drawer authorize/block/reset actions", () => {
  it("closes the drawer and names the device that was forgotten", async () => {
    const { container } = await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /devices/i }));
    await screen.findByRole("button", { name: /^scan network$/i });
    await user.click(within(container.querySelector(".devices-panel.full")).getByText("unknown-iot"));
    await user.click(await screen.findByRole("button", { name: "Forget this device" }));
    await user.click(screen.getByRole("button", { name: "Forget it" }));
    expect(await screen.findByText("unknown-iot was forgotten.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("opens the drawer and PATCHes /devices/{id}/authorization with the right state", async () => {
    const { container } = await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /devices/i }));
    await screen.findByRole("button", { name: /^scan network$/i });

    const panel = container.querySelector(".devices-panel.full");
    await user.click(within(panel).getByText("unknown-iot"));

    await screen.findByRole("button", { name: /^trust this device$/i });

    await user.click(screen.getByRole("button", { name: /^trust this device$/i }));
    await waitFor(() => {
      const call = mocks.api.mock.calls.find((c) => c[0] === `/devices/${devicePending.id}/authorization`);
      expect(call).toBeTruthy();
      expect(call[1].method).toBe("PATCH");
      expect(JSON.parse(call[1].body)).toEqual({ state: 1 });
    });

    await user.click(screen.getByRole("button", { name: /^block this device$/i }));
    await waitFor(() => {
      const calls = mocks.api.mock.calls.filter((c) => c[0] === `/devices/${devicePending.id}/authorization`);
      expect(calls.some((c) => JSON.parse(c[1].body).state === 2)).toBe(true);
    });

    await user.click(screen.getByRole("button", { name: /^reset decision$/i }));
    await waitFor(() => {
      const calls = mocks.api.mock.calls.filter((c) => c[0] === `/devices/${devicePending.id}/authorization`);
      expect(calls.some((c) => JSON.parse(c[1].body).state === 0)).toBe(true);
    });
  });
});

// ---- SetupWizard gating --------------------------------------------------

describe("SetupWizard gating", () => {
  function apiImplWithIncompleteSetup(path, options = {}) {
    if (path === "/setup" && options.method !== "POST") return Promise.resolve({ complete: false });
    return defaultApiImpl(path, options);
  }

  it("shows the wizard overlay above the shell, gates Continue on household name, and completes via POST /setup", async () => {
    mocks.api.mockImplementation(apiImplWithIncompleteSetup);
    render(<App />);

    await screen.findByText(/turn this machine into your network lookout/i);
    // underlying shell/sidebar is still present underneath the overlay
    expect(screen.getByRole("navigation")).toBeInTheDocument();

    const user = userEvent.setup();
    const nameInput = screen.getByLabelText(/what should we call this household/i);

    await user.clear(nameInput);
    expect(screen.getByRole("button", { name: /continue/i })).toBeDisabled();

    await user.type(nameInput, "The Smiths");
    expect(screen.getByRole("button", { name: /continue/i })).toBeEnabled();

    await user.click(screen.getByRole("button", { name: /continue/i }));
    await screen.findByText("Two quick choices");

    await user.click(screen.getByRole("button", { name: /continue/i }));
    await screen.findByText("See your devices first, then turn on protection.");

    await user.click(screen.getByRole("button", { name: /open home radar/i }));

    await waitFor(() => {
      const call = mocks.api.mock.calls.find((c) => c[0] === "/setup" && c[1]?.method === "POST");
      expect(call).toBeTruthy();
      const body = JSON.parse(call[1].body);
      expect(body.household_name).toBe("The Smiths");
      expect(body.dns_upstream).toBe("1.1.1.1");
    });

    await waitFor(() => {
      expect(screen.queryByText(/turn this machine into your network lookout/i)).not.toBeInTheDocument();
    });
    expect(screen.getByRole("navigation")).toBeInTheDocument();
  });
});

// ---- alert notification diffing -----------------------------------------

describe("Alert browser-notification diffing", () => {
  let notifications;

  beforeEach(() => {
    notifications = [];
    class FakeNotification {
      constructor(title, options) {
        notifications.push({ title, options });
      }
    }
    FakeNotification.permission = "granted";
    vi.stubGlobal("Notification", FakeNotification);
  });

  it("does not re-notify for already-seen alerts; only genuinely new ones trigger a Notification", async () => {
    // Start from an initially-empty-alerts dashboard so the first socket snapshot below
    // is unambiguously "genuinely new", not pre-existing data from the initial load.
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === "/dashboard") return Promise.resolve({ status: {}, devices: [], alerts: [], traffic: {} });
      if (path === "/settings") return Promise.resolve({ ...clone(settingsFixture), notifications_enabled: true });
      return defaultApiImpl(path, options);
    });

    await renderApp();
    expect(typeof snapshotCallback).toBe("function");
    expect(notifications).toHaveLength(0);

    act(() => {
      snapshotCallback({ type: "snapshot", alerts: [alertOpen1] });
    });
    await waitFor(() => expect(notifications).toHaveLength(1));
    expect(notifications[0].title).toContain(alertOpen1.title);

    act(() => {
      snapshotCallback({ type: "snapshot", alerts: [alertOpen1, alertOpen2] });
    });
    await waitFor(() => expect(notifications).toHaveLength(2));
    expect(notifications[1].title).toContain(alertOpen2.title);
    // the previously-seen alert was not re-notified
    expect(notifications.filter((n) => n.title.includes(alertOpen1.title))).toHaveLength(1);
  });

  it("does not notify for alerts that already existed on the very first real dashboard load", async () => {
    // Regression guard: `data`'s initial useState value is a placeholder (alerts left
    // undefined) specifically so the alert-tracking effect can tell "no real data yet"
    // apart from "loaded, and there happen to be zero alerts". Before that guard existed,
    // the effect ran once against the pristine placeholder and flipped its "seen before"
    // flag to true before any real fetch/socket data ever arrived -- so the very first
    // real batch of alerts (pre-existing ones, on a household's first-ever page load)
    // was wrongly treated as "new" and fired a Notification for every one of them.
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === "/dashboard") return Promise.resolve(clone(dashboardFixture));
      return defaultApiImpl(path, options);
    });

    await renderApp();
    await screen.findByText(alertOpen1.title);
    expect(notifications).toHaveLength(0);
  });
});

// ---- Settings pairing panel ------------------------------------------------

describe("Settings pairing panel", () => {
  it("generates a pairing code via POST /pair/start and displays it", async () => {
    await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /settings/i }));
    await screen.findByRole("button", { name: /save settings/i });

    await user.click(screen.getByRole("button", { name: /generate pairing code/i }));

    await waitFor(() => {
      const call = mocks.api.mock.calls.find((c) => c[0] === "/pair/start");
      expect(call).toBeTruthy();
      expect(call[1].method).toBe("POST");
    });

    expect(await screen.findByText("123456")).toBeInTheDocument();
  });

  it("signs out every phone after a confirmation, via POST /pair/regenerate and stores the new token", async () => {
    await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /settings/i }));
    await screen.findByRole("button", { name: /save settings/i });

    await user.click(screen.getByRole("button", { name: /^sign out every phone$/i }));
    expect(mocks.api.mock.calls.some((c) => c[0] === "/pair/regenerate")).toBe(false);
    await user.click(screen.getByRole("button", { name: /yes, sign them all out/i }));

    await waitFor(() => {
      const call = mocks.api.mock.calls.find((c) => c[0] === "/pair/regenerate");
      expect(call).toBeTruthy();
      expect(call[1].method).toBe("POST");
    });

    await waitFor(() => {
      expect(mocks.setStoredToken).toHaveBeenCalledWith("new-token-xyz");
    });
  });
});

// ---- Simulate-attack demo panel -------------------------------------------

describe("Settings simulate-attack panel", () => {
  async function openSettings() {
    await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /settings/i }));
    await screen.findByRole("button", { name: /save settings/i });
    return user;
  }

  it("POSTs /demo/simulate-attack with kind=deauth and reloads the dashboard", async () => {
    const user = await openSettings();
    const dashboardCallsBefore = mocks.api.mock.calls.filter((c) => c[0] === "/dashboard").length;

    await user.click(screen.getByRole("button", { name: /simulate wi-fi deauth attack/i }));

    await waitFor(() => {
      const call = mocks.api.mock.calls.find((c) => c[0] === "/demo/simulate-attack");
      expect(call).toBeTruthy();
      expect(call[1].method).toBe("POST");
      expect(JSON.parse(call[1].body)).toEqual({ kind: "deauth" });
    });

    await waitFor(() => expect(screen.getByText(/alert triggered/i)).toBeInTheDocument());
    const dashboardCallsAfter = mocks.api.mock.calls.filter((c) => c[0] === "/dashboard").length;
    expect(dashboardCallsAfter).toBeGreaterThan(dashboardCallsBefore);
  });

  it("POSTs /demo/simulate-attack with kind=malicious_dns for the other button", async () => {
    const user = await openSettings();

    await user.click(screen.getByRole("button", { name: /simulate malicious connection/i }));

    await waitFor(() => {
      const call = mocks.api.mock.calls.find((c) => c[0] === "/demo/simulate-attack");
      expect(JSON.parse(call[1].body)).toEqual({ kind: "malicious_dns" });
    });
  });

  it("shows a friendly message when the backend has demo mode disabled (404)", async () => {
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === "/demo/simulate-attack") {
        const error = new Error("Not found");
        error.status = 404;
        return Promise.reject(error);
      }
      return defaultApiImpl(path, options);
    });
    const user = await openSettings();

    await user.click(screen.getByRole("button", { name: /simulate wi-fi deauth attack/i }));

    await screen.findByText(/demo mode isn't enabled on this appliance/i);
  });
});

// ---- Household grade, plain-English alerts, report card, demo story -------

const alertNewDevice = {
  id: 103,
  device_id: devicePending.id,
  title: "New device connected",
  description: "Espressif joined the network. (Simulated for demonstration.)",
  severity: "warning",
  is_resolved: 0,
  created_at: new Date().toISOString(),
};

function withDashboard(overrides) {
  mocks.api.mockImplementation((path, options = {}) => {
    if (path === "/dashboard") return Promise.resolve({ ...clone(dashboardFixture), ...clone(overrides) });
    return defaultApiImpl(path, options);
  });
}

describe("Household letter grade", () => {
  it("shows a letter grade and the protection summary on Overview", async () => {
    await renderApp();
    expect(await screen.findByTestId("household-grade")).toHaveTextContent("B+");
    expect(screen.getByText(/solid, with a few things worth reviewing/i)).toBeInTheDocument();
    const strip = screen.getByLabelText(/protection summary/i);
    expect(strip).toHaveTextContent(/2\s*devices protected/i);
    expect(strip).toHaveTextContent(/5\s*blocked lookups today/i);
    expect(strip).toHaveTextContent(/\$0\s*a month/i);
  });
});

describe("Plain-English alerts", () => {
  async function openAlerts() {
    withDashboard({ alerts: [alertNewDevice, alertOpen2] });
    await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /alerts/i }));
    const card = (await screen.findByRole("heading", { name: alertNewDevice.title })).closest(".alert-card");
    return { user, card };
  }

  it("explains what the alert means, what to do, and labels simulated alerts", async () => {
    const { card } = await openAlerts();
    expect(within(card).getByText(/what this means/i)).toBeInTheDocument();
    expect(within(card).getByText(/hasn't approved/i)).toBeInTheDocument();
    expect(within(card).getByText(/what to do/i)).toBeInTheDocument();
    expect(within(card).getByText(/^simulated$/i)).toBeInTheDocument();
  });

  it("blocks the device in one tap, then resolves the alert and refreshes", async () => {
    const { user, card } = await openAlerts();
    const dashboardCallsBefore = mocks.api.mock.calls.filter((c) => c[0] === "/dashboard").length;
    await user.click(within(card).getByRole("button", { name: /block this device/i }));
    await waitFor(() => {
      const auth = mocks.api.mock.calls.find((c) => c[0] === `/devices/${devicePending.id}/authorization`);
      expect(auth).toBeTruthy();
      expect(auth[1].method).toBe("PATCH");
      expect(JSON.parse(auth[1].body)).toEqual({ state: 2 });
      const resolveCall = mocks.api.mock.calls.find((c) => c[0] === `/alerts/${alertNewDevice.id}`);
      expect(JSON.parse(resolveCall[1].body)).toEqual({ resolved: true });
    });
    await waitFor(() => {
      expect(mocks.api.mock.calls.filter((c) => c[0] === "/dashboard").length).toBeGreaterThan(dashboardCallsBefore);
    });
  });

  it("trusts the device when the family recognizes it", async () => {
    const { user, card } = await openAlerts();
    await user.click(within(card).getByRole("button", { name: /it's mine/i }));
    await waitFor(() => {
      const auth = mocks.api.mock.calls.find((c) => c[0] === `/devices/${devicePending.id}/authorization`);
      expect(JSON.parse(auth[1].body)).toEqual({ state: 1 });
    });
  });

  it("does not offer device actions for alerts without a device", async () => {
    await openAlerts();
    const other = screen.getByRole("heading", { name: alertOpen2.title }).closest(".alert-card");
    expect(within(other).queryByRole("button", { name: /block this device/i })).not.toBeInTheDocument();
  });
});

describe("Home Security Report Card", () => {
  it("opens a printable report with the grade, alerts, steps, and devices", async () => {
    const print = vi.spyOn(window, "print").mockImplementation(() => {});
    withDashboard({ alerts: [alertNewDevice] });
    await renderApp();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^report card$/i }));

    const report = await screen.findByRole("dialog", { name: /test home/i });
    expect(within(report).getByText("B+")).toBeInTheDocument();
    expect(within(report).getByText(/new device connected \(simulated\)/i)).toBeInTheDocument();
    expect(within(report).getByText(/review 1 new device/i)).toBeInTheDocument();
    expect(within(report).getByText("kitchen-echo")).toBeInTheDocument();

    await user.click(within(report).getByRole("button", { name: /print \/ save as pdf/i }));
    expect(print).toHaveBeenCalled();

    await user.click(within(report).getByRole("button", { name: /^close$/i }));
    expect(screen.queryByRole("dialog", { name: /test home/i })).not.toBeInTheDocument();
    print.mockRestore();
  });
});

describe("Demo story", () => {
  afterEach(() => vi.useRealTimers());

  async function openDemoPanel() {
    await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /settings/i }));
    return screen.findByRole("button", { name: /play demo story/i });
  }

  const storyCalls = () => mocks.api.mock.calls
    .filter((c) => c[0] === "/demo/simulate-attack")
    .map((c) => JSON.parse(c[1].body).kind);

  it("opens the live map and fires new_device, malicious_dns, then deauth a few seconds apart", async () => {
    const button = await openDemoPanel();
    vi.useFakeTimers();
    fireEvent.click(button);

    expect(screen.getByTestId("live-view")).toBeInTheDocument();
    expect(storyCalls()).toEqual([]);

    await act(async () => { await vi.advanceTimersByTimeAsync(800); });
    expect(storyCalls()).toEqual(["new_device"]);
    expect(screen.getByText(/demo story · 1\/3 · simulated/i)).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(9000); });
    expect(storyCalls()).toEqual(["new_device", "malicious_dns"]);

    await act(async () => { await vi.advanceTimersByTimeAsync(7000); });
    expect(storyCalls()).toEqual(["new_device", "malicious_dns", "deauth"]);
    expect(screen.queryByText(/demo story ·/i)).not.toBeInTheDocument();
  });

  it("stops and explains why when demo mode is off", async () => {
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === "/demo/simulate-attack") {
        const error = new Error("Not found");
        error.status = 404;
        return Promise.reject(error);
      }
      return defaultApiImpl(path, options);
    });
    const button = await openDemoPanel();
    vi.useFakeTimers();
    fireEvent.click(button);
    await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
    expect(storyCalls()).toEqual(["new_device"]);
    expect(screen.getByText(/demo story stopped: demo mode isn't enabled/i)).toBeInTheDocument();
  });
});

// ---- Per-device bandwidth sparkline ----------------------------------------

describe("Devices bandwidth sparkline", () => {
  it("fetches the per-device timeseries and renders a sparkline when there is traffic", async () => {
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === `/devices/${deviceTrusted.id}/traffic/timeseries?hours=24`) {
        return Promise.resolve({
          hours: 24,
          buckets: [
            { bucket: "2026-01-01T00:00:00Z", bytes_sent: 100, bytes_received: 200 },
            { bucket: "2026-01-01T01:00:00Z", bytes_sent: 300, bytes_received: 400 },
          ],
        });
      }
      if (path === `/devices/${devicePending.id}/traffic/timeseries?hours=24`) {
        return Promise.resolve({ hours: 24, buckets: [] });
      }
      return defaultApiImpl(path, options);
    });

    const { container } = await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /devices/i }));
    await screen.findByRole("button", { name: /^scan network$/i });

    await waitFor(() => {
      expect(
        mocks.api.mock.calls.some((c) => c[0] === `/devices/${deviceTrusted.id}/traffic/timeseries?hours=24`),
      ).toBe(true);
    });

    const panel = container.querySelector(".devices-panel.full");
    await waitFor(() => expect(panel.querySelector(".sparkline")).toBeTruthy());
    expect(within(panel).getByText(/no traffic/i)).toBeInTheDocument();
  });
});

// ---- Live view: staged "watch it catch an intruder" demo -------------------

describe("Live map", () => {
  const intruder = {
    id: 9,
    hostname: null,
    vendor: "Espressif",
    model: null,
    ip: "192.168.1.77",
    mac: "24:0A:C4:12:34:56",
    device_type: "iot_device",
    is_authorized: 0,
    trust_score: 35,
    first_seen: new Date().toISOString(),
    last_seen: new Date().toISOString(),
    fingerprint_confidence: 0.62,
  };
  const intruderAlert = {
    id: 201,
    device_id: intruder.id,
    title: "New device connected",
    description: "Espressif joined the network. (Simulated for demonstration.)",
    severity: "warning",
    is_resolved: 0,
    created_at: new Date().toISOString(),
  };

  function mockLive({ demoOff = false } = {}) {
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === "/demo/simulate-attack") {
        if (demoOff) {
          const error = new Error("Not found");
          error.status = 404;
          return Promise.reject(error);
        }
        const { kind } = JSON.parse(options.body);
        if (kind === "malicious_dns") {
          return Promise.resolve({ kind, alert_id: 202, device: clone(intruder), alert: { ...intruderAlert, id: 202, severity: "critical", title: "Suspicious connection: 203.0.113.9" } });
        }
        return Promise.resolve({ kind, alert_id: 201, alert: clone(intruderAlert), device: clone(intruder) });
      }
      if (path === "/devices/9/trust") return Promise.resolve({ score: 35, reasons: ["Not approved by the household yet"] });
      return defaultApiImpl(path, options);
    });
  }

  async function openLive() {
    await renderApp();
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /devices/i }));
    await user.click(screen.getByRole("tab", { name: "Live map" }));
    await screen.findByTestId("live-view");
    return user;
  }

  const kinds = () => mocks.api.mock.calls.filter((c) => c[0] === "/demo/simulate-attack").map((c) => JSON.parse(c[1].body).kind);

  it("fires the scenario's kind and investigates the device the backend returned", async () => {
    mockLive();
    const user = await openLive();
    await user.click(screen.getByRole("button", { name: /unknown device joins/i }));
    expect(kinds()).toEqual(["new_device"]);

    const panel = await screen.findByText(/investigating new device|investigation complete/i);
    const investigation = panel.closest(".investigation");
    expect(within(investigation).getByText(/24:0A:C4:12:34:56/)).toBeInTheDocument();
    await waitFor(() => expect(within(investigation).getByText("Espressif")).toBeInTheDocument(), { timeout: 3000 });
    await waitFor(() => expect(within(investigation).getByText("35 / 100")).toBeInTheDocument(), { timeout: 5000 });
    expect(screen.getByText(/demo: simulated events/i)).toBeInTheDocument();
  });

  it("blocks the investigated device through the authorization API", async () => {
    mockLive();
    const user = await openLive();
    await user.click(screen.getByRole("button", { name: /unknown device joins/i }));
    const block = await screen.findByRole("button", { name: /block this device/i }, { timeout: 6000 });
    await user.click(block);
    await waitFor(() => {
      const auth = mocks.api.mock.calls.find((c) => c[0] === "/devices/9/authorization");
      expect(auth).toBeTruthy();
      expect(JSON.parse(auth[1].body)).toEqual({ state: 2 });
      const resolveCall = mocks.api.mock.calls.find((c) => c[0] === "/alerts/201");
      expect(JSON.parse(resolveCall[1].body)).toEqual({ resolved: true });
    });
  });

  it("says a block waits for protection, and leads there, while protection is off", async () => {
    mockLive();
    const base = mocks.api.getMockImplementation();
    mocks.api.mockImplementation(async (path, options) => {
      const reply = await base(path, options);
      return path === "/devices/9/authorization" ? { ...reply, protection_on: false } : reply;
    });
    const user = await openLive();
    await user.click(screen.getByRole("button", { name: /unknown device joins/i }));
    await user.click(await screen.findByRole("button", { name: /block this device/i }, { timeout: 6000 }));
    expect(await screen.findByText(/^Marked as blocked\. This takes effect once protection is on\./)).toBeInTheDocument();
    expect(screen.queryByText("Device blocked and alert resolved.")).not.toBeInTheDocument();
    const region = screen.getByRole("region", { name: "Notifications" });
    await user.click(within(region).getByRole("button", { name: "See Protection" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Am I protected?" })).toBeInTheDocument();
  });

  it("shows the blocked destination from the real alert for the malware scenario", async () => {
    mockLive();
    const user = await openLive();
    await user.click(screen.getByRole("button", { name: /dangerous website/i }));
    expect(kinds()).toEqual(["malicious_dns"]);
    expect(await screen.findByRole("heading", { name: /blocked 203\.0\.113\.9/i })).toBeInTheDocument();
  });

  it("hides the scenarios and explains why when demo mode is off", async () => {
    mockLive({ demoOff: true });
    const user = await openLive();
    await user.click(screen.getByRole("button", { name: /wi-fi attack/i }));
    expect(await screen.findByText(/demo mode isn't enabled/i)).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /demo scenarios/i })).not.toBeInTheDocument();
  });
});

// ---- household checks: privacy, bedtime, vulnerabilities -------------------

const privacyReport = {
  hours: 24,
  devices: [{
    device_id: 1, name: "Living room TV", vendor: "Samsung", device_type: "smart_tv",
    dns_queries: 200, tracker_requests: 80, blocked_requests: 30,
    companies: [{ company: "Samsung Ads", category: "Advertising", requests: 50, blocked: 20 }, { company: "Google", category: "Analytics", requests: 30, blocked: 10 }],
  }],
  top_companies: [
    { company: "Samsung Ads", category: "Advertising", requests: 50, blocked: 20, devices: 1 },
    { company: "Google", category: "Analytics", requests: 30, blocked: 10, devices: 1 },
  ],
  totals: { dns_queries: 200, tracker_requests: 80, blocked_requests: 30, companies: 2, devices_tracked: 1 },
};

const netgearMatch = {
  device_id: 1, name: "kitchen-echo", vendor: "NETGEAR", brand: "NETGEAR", status: "catalog_matches", kev_count: 2,
  recent: [{ cve_id: "CVE-2017-5521", product: "Multiple Devices", vulnerability_name: "NETGEAR Multiple Devices Exposure of Sensitive Information Vulnerability", date_added: "2022-09-08", known_ransomware_use: false }],
  advice: "CISA lists 2 actively exploited vulnerabilities in products from NETGEAR. That doesn't mean this device is affected, but make sure its software is up to date.",
};

function withHousehold(routes) {
  mocks.api.mockImplementation((path, options = {}) => {
    for (const [pattern, handler] of routes) {
      if (typeof pattern === "string" ? path === pattern : pattern.test(path)) {
        return typeof handler === "function" ? handler(path, options) : Promise.resolve(clone(handler));
      }
    }
    return defaultApiImpl(path, options);
  });
}

async function openPrivacy(user) {
  await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: "Protection" }));
  await user.click(screen.getByRole("tab", { name: "Privacy" }));
  return screen.findByTestId("privacy-page");
}

describe("Privacy page", () => {
  it("shows the top tracking companies and a per-device breakdown", async () => {
    withHousehold([[/^\/privacy\/report/, privacyReport]]);
    await renderApp();
    const user = userEvent.setup();
    const page = await openPrivacy(user);
    expect(await within(page).findByRole("heading", { name: /who's tracking you/i })).toBeInTheDocument();
    expect(within(page).getAllByText("Samsung Ads").length).toBeGreaterThan(0);
    expect(within(page).getByText(/80 of 200 lookups \(40%\) went to trackers/i)).toBeInTheDocument();
    expect(within(page).getByText("blocked by Home Radar")).toBeInTheDocument();
  });

  it("asks for a different period when switching to 7 days", async () => {
    withHousehold([[/^\/privacy\/report/, privacyReport]]);
    await renderApp();
    const user = userEvent.setup();
    await openPrivacy(user);
    await user.click(screen.getByRole("button", { name: /last 7 days/i }));
    await waitFor(() => expect(mocks.api.mock.calls.some((c) => c[0] === "/privacy/report?hours=168")).toBe(true));
  });

  it("shows an honest empty state before any DNS data exists", async () => {
    withHousehold([[/^\/privacy\/report/, { hours: 24, devices: [], top_companies: [], totals: { dns_queries: 0, tracker_requests: 0, blocked_requests: 0, companies: 0 } }]]);
    await renderApp();
    const user = userEvent.setup();
    const page = await openPrivacy(user);
    expect(await within(page).findByText(/nothing to report yet/i)).toBeInTheDocument();
  });

  it("explains a failure and retries", async () => {
    let calls = 0;
    withHousehold([[/^\/privacy\/report/, () => { calls += 1; return calls === 1 ? Promise.reject(new Error("down")) : Promise.resolve(clone(privacyReport)); }]]);
    await renderApp();
    const user = userEvent.setup();
    const page = await openPrivacy(user);
    expect(await within(page).findByText(/couldn't load the report/i)).toBeInTheDocument();
    await user.click(within(page).getByRole("button", { name: /try again/i }));
    expect(await within(page).findByText(/80 of 200 lookups/i)).toBeInTheDocument();
  });
});

describe("Bedtime", () => {
  async function openDrawer(user, name = "unknown-iot") {
    const panel = (await screen.findByTestId("overview")).querySelector(".devices-panel");
    await user.click(within(panel).getByText(name));
    return screen.findByTestId("device-bedtime");
  }

  it("lists devices with a bedtime on Home", async () => {
    withHousehold([["/bedtime", { timezone: "America/Los_Angeles", devices: [{ device_id: 2, name: "Kids' tablet", block_start: "21:00", block_end: "07:00", internet_enabled: true, active_now: true, next_change_at: null, schedule_valid: true, summary: "Bedtime until 7:00 AM" }] }]]);
    await renderApp();
    await openLine("This week and in total");
    const card = await screen.findByTestId("bedtime-card");
    expect(await within(card).findByText("Kids' tablet")).toBeInTheDocument();
    expect(within(card).getByText("Bedtime until 7:00 AM")).toBeInTheDocument();
    expect(within(card).getByText(/every night, 9:00 PM to 7:00 AM/i)).toBeInTheDocument();
    // Said once, not in a line and again in a chip.
    expect(within(card).getAllByText(/bedtime (until|now)/i)).toHaveLength(1);
  });

  it("shows an empty state when nothing has a bedtime", async () => {
    withHousehold([["/bedtime", { devices: [] }]]);
    await renderApp();
    await openLine("This week and in total");
    expect(await within(await screen.findByTestId("bedtime-card")).findByText(/no bedtimes yet/i)).toBeInTheDocument();
  });

  it("saves the 9 PM to 7 AM preset through the device policy API", async () => {
    await renderApp();
    const user = userEvent.setup();
    const section = await openDrawer(user);
    await user.click(within(section).getByRole("button", { name: /9 pm to 7 am/i }));
    await user.click(within(section).getByRole("button", { name: /save bedtime/i }));
    await waitFor(() => {
      const put = mocks.api.mock.calls.find((c) => c[0] === `/devices/${devicePending.id}/policy` && c[1]?.method === "PUT");
      expect(put).toBeTruthy();
      expect(JSON.parse(put[1].body)).toMatchObject({ block_start: "21:00", block_end: "07:00" });
    });
    expect(await within(section).findByText(/bedtime saved: 9:00 PM to 7:00 AM/i)).toBeInTheDocument();
  });

  it("shows the server's message when a bedtime is rejected", async () => {
    withHousehold([[/^\/devices\/\d+\/policy$/, (path, options) => {
      if (options.method === "PUT") {
        const error = new Error("Use a 24-hour time like 21:00.");
        error.status = 422;
        error.fields = { block_start: "Use a 24-hour time like 21:00." };
        return Promise.reject(error);
      }
      return Promise.resolve({ internet_enabled: true, block_start: null, block_end: null, blocked_domains: [] });
    }]]);
    await renderApp();
    const user = userEvent.setup();
    const section = await openDrawer(user);
    await user.click(within(section).getByRole("button", { name: /9 pm to 7 am/i }));
    await user.click(within(section).getByRole("button", { name: /save bedtime/i }));
    expect(await within(section).findByText(/use a 24-hour time like 21:00/i)).toBeInTheDocument();
  });
});

describe("Vulnerability checks", () => {
  it("offers to download the catalog when it is empty", async () => {
    let updated = false;
    withHousehold([
      ["/vulnerabilities", () => Promise.resolve(updated
        ? { status: "ok", catalog_size: 1756, catalog_updated_at: "2026-10-20T00:00:00", catalog_is_sample: false, devices_with_matches: 0, devices: [] }
        : { status: "catalog_empty", message: "The CISA catalog hasn't been downloaded yet. Update it from Settings to check your devices.", catalog_size: 0, devices: [] })],
      ["/threat-intel/cisa-kev/update", () => { updated = true; return Promise.resolve({ records: 1756 }); }],
    ]);
    await renderApp();
    await openLine("This week and in total");
    const card = await screen.findByTestId("security-checks");
    expect(await within(card).findByText(/hasn't been downloaded yet/i)).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(within(card).getByRole("button", { name: /update catalog/i }));
    expect(await within(card).findByText(/1,756 actively exploited vulnerabilities/i)).toBeInTheDocument();
  });

  it("phrases matches as affecting a maker's products, never as this device being vulnerable", async () => {
    withHousehold([
      ["/vulnerabilities", { status: "ok", catalog_size: 1756, catalog_updated_at: null, catalog_is_sample: false, devices_with_matches: 1, devices: [netgearMatch] }],
      [/^\/devices\/\d+\/vulnerabilities$/, { status: "ok", catalog_size: 1756, device: netgearMatch }],
    ]);
    await renderApp();
    await openLine("This week and in total");
    const card = await screen.findByTestId("security-checks");
    expect(await within(card).findByText(/2 known exploited vulnerabilities affect products from NETGEAR/i)).toBeInTheDocument();

    const user = userEvent.setup();
    const panel = screen.getByTestId("overview").querySelector(".devices-panel");
    await user.click(within(panel).getByText("kitchen-echo"));
    const section = await screen.findByTestId("device-vulnerabilities");
    expect(await within(section).findByText(/affect products from NETGEAR/i)).toBeInTheDocument();
    expect(within(section).getByText(/doesn't mean this device is affected/i)).toBeInTheDocument();
    expect(within(section).getByText("CVE-2017-5521")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/your device is vulnerable/i);
  });
});

describe("Settings validation and demo household", () => {
  async function openSettings(user) {
    await user.click(within(screen.getByRole("navigation")).getByRole("button", { name: /settings/i }));
    return screen.findByRole("heading", { name: /^settings$/i });
  }

  it("shows the server's message next to the field it applies to", async () => {
    withHousehold([["/settings", (path, options) => {
      if (options.method === "PATCH") {
        const error = new Error("Household name can't be empty.");
        error.status = 422;
        error.fields = { household_name: "Household name can't be empty." };
        return Promise.reject(error);
      }
      return Promise.resolve(clone(settingsFixture));
    }]]);
    await renderApp();
    const user = userEvent.setup();
    await openSettings(user);
    await user.click(screen.getByRole("button", { name: /save settings/i }));
    expect(await screen.findByText("Household name can't be empty.")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(/fix the highlighted fields/i);
  });

  it("loads labeled sample household activity in demo mode", async () => {
    withHousehold([["/demo/household-activity", { simulated: true, devices: [{ device_id: 7, name: "Living room TV" }, { device_id: 8, name: "Kids' tablet" }], dns_queries: 740, tracker_requests: 325, bedtime: { device_id: 8, block_start: "21:00", block_end: "07:00" }, kev_sample_added: 8 }]]);
    await renderApp();
    const user = userEvent.setup();
    await openSettings(user);
    const dashboardCalls = mocks.api.mock.calls.filter((c) => c[0] === "/dashboard").length;
    await user.click(screen.getByRole("button", { name: /load sample household activity/i }));
    expect(await screen.findByText(/added simulated activity: 2\sdevices, 740 website lookups, a 9:00 PM bedtime for Kids' tablet/i)).toBeInTheDocument();
    expect(mocks.api.mock.calls.some((c) => c[0] === "/demo/household-activity" && c[1]?.method === "POST")).toBe(true);
    await waitFor(() => expect(mocks.api.mock.calls.filter((c) => c[0] === "/dashboard").length).toBeGreaterThan(dashboardCalls));
  });
});

describe("Report card household insights", () => {
  it("adds privacy, vulnerability, and bedtime findings to the report", async () => {
    vi.spyOn(window, "print").mockImplementation(() => {});
    withHousehold([
      [/^\/privacy\/report/, privacyReport],
      ["/vulnerabilities", { status: "ok", catalog_size: 1756, catalog_is_sample: false, devices_with_matches: 1, devices: [netgearMatch] }],
      ["/bedtime", { devices: [{ device_id: 2, name: "Kids' tablet", block_start: "21:00", block_end: "07:00", internet_enabled: true, active_now: false, schedule_valid: true, summary: "Bedtime starts at 9:00 PM" }] }],
    ]);
    await renderApp();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^report card$/i }));
    const section = await screen.findByTestId("report-privacy-security");
    expect(await within(section).findByText(/contacted 2\stracking companies 80 times/i)).toBeInTheDocument();
    expect(within(section).getByText(/kitchen-echo/)).toBeInTheDocument();
    expect(within(section).getByText(/bedtime for kids' tablet: every night, 9:00 PM to 7:00 AM/i)).toBeInTheDocument();
    const report = screen.getByRole("dialog", { name: /test home/i });
    expect(within(report).getByText(/update kitchen-echo/i)).toBeInTheDocument();
  });
});
