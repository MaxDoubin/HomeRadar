import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  try { globalThis.localStorage.setItem("homeradar_token", "restored-token"); } catch { /* ignore */ }
  // Pretend the cookie has expired / was cleared while the token survived in storage.
  document.cookie = "homeradar_token=; Path=/; Max-Age=0";
});
vi.mock("./demo", () => ({ handleDemoApi: vi.fn(), demoDashboardSocket: vi.fn() }));

import { api, dashboardSocket, getStoredToken, reauthenticate } from "./api";

describe("token cookie restore (FE-03)", () => {
  it("re-writes the cookie on module load from a token restored from localStorage", () => {
    expect(getStoredToken()).toBe("restored-token");
    expect(document.cookie).toContain("homeradar_token=restored-token");
  });
});

describe("websocket parsing (FE-02)", () => {
  let instances;
  beforeEach(() => {
    instances = [];
    class FakeWS { constructor(url) { this.url = url; instances.push(this); } close() {} }
    vi.stubGlobal("WebSocket", FakeWS);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("ignores malformed frames and still delivers valid snapshots", async () => {
    const seen = vi.fn();
    dashboardSocket(seen);
    await vi.waitFor(() => expect(instances).toHaveLength(1));
    expect(() => instances[0].onmessage({ data: "not json {" })).not.toThrow();
    instances[0].onmessage({ data: JSON.stringify({ type: "snapshot", alerts: [] }) });
    instances[0].onmessage({ data: "null" });
    expect(seen).toHaveBeenCalledTimes(1);
  });

  it("passes the close event (with its code) to onclose", async () => {
    const socket = dashboardSocket(() => {});
    const onclose = vi.fn();
    socket.onclose = onclose;
    await vi.waitFor(() => expect(instances).toHaveLength(1));
    instances[0].onclose({ code: 4401 });
    expect(onclose).toHaveBeenCalledWith({ code: 4401 });
  });
});

describe("network failures", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("turns a fetch TypeError into a friendly status-0 error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api("/dashboard")).rejects.toMatchObject({ status: 0, message: expect.stringMatching(/can't reach home radar/i) });
  });
});

describe("reauthenticate (4401)", () => {
  afterEach(() => { vi.unstubAllGlobals(); document.querySelector(".hr-pairing-gate")?.remove(); });
  it("clears the token and falls back to the pairing screen", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 403, json: async () => ({}) }));
    reauthenticate();
    expect(getStoredToken()).toBeNull();
    expect(localStorage.getItem("homeradar_token")).toBeNull();
    await vi.waitFor(() => expect(document.querySelector(".hr-pairing-gate")).not.toBeNull());
  });
});
