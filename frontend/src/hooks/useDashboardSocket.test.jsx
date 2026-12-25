import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ dashboardSocket: vi.fn(), reauthenticate: vi.fn() }));
vi.mock("../api", () => ({ dashboardSocket: mocks.dashboardSocket, reauthenticate: mocks.reauthenticate }));

import { backoffDelay, useDashboardSocket } from "./useDashboardSocket";

let sockets;
beforeEach(() => {
  vi.useFakeTimers();
  sockets = [];
  mocks.reauthenticate.mockReset().mockResolvedValue("tok");
  mocks.dashboardSocket.mockImplementation((cb) => {
    const socket = { cb, close: vi.fn(), onclose: null, onerror: null };
    sockets.push(socket);
    return socket;
  });
});
afterEach(() => vi.useRealTimers());

describe("backoffDelay", () => {
  it("grows 1s -> 30s with jitter between 50% and 100%", () => {
    expect(backoffDelay(0, () => 1)).toBe(1000);
    expect(backoffDelay(0, () => 0)).toBe(500);
    expect(backoffDelay(3, () => 1)).toBe(8000);
    expect(backoffDelay(10, () => 1)).toBe(30000);
    expect(backoffDelay(50, () => 0)).toBe(15000);
  });
});

describe("useDashboardSocket", () => {
  it("reports connected after a snapshot and forwards it", () => {
    const seen = vi.fn();
    const { result } = renderHook(() => useDashboardSocket(seen));
    expect(result.current).toBe(false);
    act(() => sockets[0].cb({ type: "snapshot", a: 1 }));
    expect(result.current).toBe(true);
    expect(seen).toHaveBeenCalledWith({ type: "snapshot", a: 1 });
  });

  it("reconnects with growing backoff and resets after a snapshot", () => {
    vi.spyOn(Math, "random").mockReturnValue(1);
    renderHook(() => useDashboardSocket(() => {}));
    act(() => sockets[0].onclose({ code: 1006 }));
    act(() => vi.advanceTimersByTime(999));
    expect(sockets).toHaveLength(1);
    act(() => vi.advanceTimersByTime(2));
    expect(sockets).toHaveLength(2);
    act(() => sockets[1].onclose({ code: 1006 }));
    act(() => vi.advanceTimersByTime(1999));
    expect(sockets).toHaveLength(2);
    act(() => vi.advanceTimersByTime(2));
    expect(sockets).toHaveLength(3);
    act(() => sockets[2].cb({ type: "snapshot" }));
    act(() => sockets[2].onclose({ code: 1006 }));
    act(() => vi.advanceTimersByTime(1001));
    expect(sockets).toHaveLength(4);
    Math.random.mockRestore();
  });

  it("does not reconnect (or double-schedule on error+close) and stops after unmount", () => {
    const { unmount } = renderHook(() => useDashboardSocket(() => {}));
    act(() => { sockets[0].onerror(new Event("error")); sockets[0].onclose({ code: 1006 }); });
    act(() => vi.advanceTimersByTime(1100));
    expect(sockets).toHaveLength(2);
    act(() => sockets[1].onclose({ code: 1006 }));
    unmount();
    act(() => vi.advanceTimersByTime(60000));
    expect(sockets).toHaveLength(2);
    expect(sockets[1].close).toHaveBeenCalled();
  });

  it("ignores late snapshots after unmount", () => {
    const seen = vi.fn();
    const { unmount } = renderHook(() => useDashboardSocket(seen));
    unmount();
    sockets[0].cb({ type: "snapshot" });
    expect(seen).not.toHaveBeenCalled();
  });

  it("re-runs pairing on close code 4401 and then reconnects immediately", async () => {
    renderHook(() => useDashboardSocket(() => {}));
    await act(async () => { sockets[0].onclose({ code: 4401 }); });
    expect(mocks.reauthenticate).toHaveBeenCalledTimes(1);
    expect(sockets).toHaveLength(2);
  });
});
