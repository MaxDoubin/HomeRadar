import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  try { globalThis.localStorage.setItem("homeradar_token", "restored-token"); } catch { /* ignore */ }
  // An older version left the token in a cookie as well.
  document.cookie = "homeradar_token=old-copy; Path=/";
});

import { api, dashboardSocket, getStoredToken, reauthenticate } from "./api";

describe("token restored from storage (FE-03)", () => {
  it("keeps the stored token and removes the cookie of an older version", () => {
    expect(getStoredToken()).toBe("restored-token");
    expect(document.cookie).not.toContain("homeradar_token");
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
