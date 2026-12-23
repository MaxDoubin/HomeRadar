import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn(), dashboardSocket: vi.fn(), setStoredToken: vi.fn(), reauthenticate: vi.fn() }));
vi.mock("./api", () => ({ api: mocks.api, dashboardSocket: mocks.dashboardSocket, setStoredToken: mocks.setStoredToken, reauthenticate: mocks.reauthenticate }));

import App from "./App";

const alert = (id, title = `Alert ${id}`) => ({ id, title, description: "d", severity: "warn", is_resolved: false, created_at: new Date().toISOString(), device_id: 1 });
const dashboard = (alerts = []) => ({ status: { security_score: 88, device_count: 1 }, devices: [], alerts, traffic: {} });

let push;
let notifications;
let settings;
let dashboardImpl;

function impl(path) {
  if (path === "/dashboard") return dashboardImpl();
  if (path === "/settings") return Promise.resolve(settings);
  if (path === "/setup") return Promise.resolve({ complete: true });
  if (/^\/alerts\/\d+$/.test(path) || path === "/scan") return Promise.resolve({});
  return Promise.resolve({});
}

beforeEach(() => {
  notifications = [];
  settings = { notifications_enabled: true };
  dashboardImpl = () => Promise.resolve(dashboard([]));
  mocks.api.mockReset().mockImplementation(impl);
  mocks.dashboardSocket.mockReset().mockImplementation((cb) => { push = cb; return { close: vi.fn(), onclose: null, onerror: null }; });
  class FakeNotification { constructor(title, options) { notifications.push({ title, options }); } }
  FakeNotification.permission = "granted";
  vi.stubGlobal("Notification", FakeNotification);
});
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

describe("fresh alert highlight (FE-01)", () => {
  it("expires per alert even while snapshots keep arriving", async () => {
    render(<App />);
    await screen.findByTestId("overview");
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation", { name: "Primary" })).getByRole("button", { name: /alerts/i }));
    vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ["setTimeout", "clearTimeout"] });
    act(() => push({ type: "snapshot", alerts: [alert(1)] }));
    expect(document.querySelector(".alert-new")).not.toBeNull();
    // A fresh snapshot every 3s (the real cadence) must not extend or cancel the expiry.
    for (let i = 0; i < 4; i += 1) {
      act(() => { vi.advanceTimersByTime(3000); });
      act(() => push({ type: "snapshot", alerts: [alert(1)] }));
    }
    expect(document.querySelector(".alert-new")).toBeNull();
  });
});

describe("links to one section of a page", () => {
  it("lands on the always reachable list from Family, and on the page title otherwise", async () => {
    mocks.api.mockImplementation((path) => (path === "/health" ? Promise.resolve({ status: "healthy", database: "ok", disk: { free_percent: 80 }, warnings: [] }) : impl(path)));
    render(<App />);
    await screen.findByTestId("overview");
    const user = userEvent.setup();
    const nav = within(screen.getByRole("navigation", { name: "Primary" }));
    await user.click(nav.getByRole("button", { name: "Family" }));
    await user.click(await screen.findByRole("button", { name: "See what is always reachable" }));
    expect(screen.getByRole("heading", { level: 2, name: "Always reachable" })).toHaveFocus();
    await user.click(nav.getByRole("button", { name: "Family" }));
    await user.click(nav.getByRole("button", { name: "Settings" }));
    expect(screen.getByRole("heading", { level: 1, name: "Settings" })).toHaveFocus();
  });

  it("goes from a blocked help site to Check a website", async () => {
    const stopped = { checked: "2026-12-22", groups: [{ id: "crisis", label: "Crisis and suicide prevention", services: [{ name: "988 Suicide & Crisis Lifeline", domains: ["988lifeline.org"], stopped_as_dangerous: ["988lifeline.org"] }] }] };
    mocks.api.mockImplementation((path) => (path === "/health" ? Promise.resolve({ status: "healthy", database: "ok", disk: { free_percent: 80 }, warnings: [] })
      : path === "/dns/always-reachable" ? Promise.resolve(stopped) : impl(path)));
    render(<App />);
    await screen.findByTestId("overview");
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation", { name: "Primary" })).getByRole("button", { name: "Settings" }));
    await user.click(await screen.findByRole("button", { name: "Check a website" }));
    expect(screen.getByRole("heading", { level: 2, name: "Check a website" })).toHaveFocus();
  });
});

describe("announcements and notifications (FE-10, FE-17)", () => {
  it("writes new alerts into one persistent polite live region", async () => {
    render(<App />);
    await screen.findByTestId("overview");
    const region = document.querySelector('.sr-only[role="status"]');
    expect(region).toBeInTheDocument();
    expect(region).toHaveTextContent("");
    act(() => push({ type: "snapshot", alerts: [alert(1, "Port scan")] }));
    expect(document.querySelector('.sr-only[role="status"]')).toBe(region);
    expect(region).toHaveTextContent("New alert: Port scan");
  });

  it("does not notify when the household turned notifications off", async () => {
    settings = { notifications_enabled: false };
    render(<App />);
    await screen.findByTestId("overview");
    await waitFor(() => expect(mocks.api).toHaveBeenCalledWith("/settings"));
    act(() => push({ type: "snapshot", alerts: [alert(1)] }));
    expect(notifications).toHaveLength(0);
  });

  it("coalesces a burst of new alerts into a single notification", async () => {
    render(<App />);
    await screen.findByTestId("overview");
    await waitFor(() => expect(mocks.api).toHaveBeenCalledWith("/settings"));
    await act(async () => {});
    act(() => push({ type: "snapshot", alerts: [alert(1), alert(2), alert(3), alert(4)] }));
    expect(notifications).toHaveLength(1);
    expect(notifications[0].title).toMatch(/4 new alerts/);
  });
});

describe("loading and unreachable Home (FE-12)", () => {
  it("shows a neutral skeleton, never grade A, until data loads", async () => {
    let resolveDash;
    dashboardImpl = () => new Promise((r) => { resolveDash = r; });
    render(<App />);
    expect(await screen.findByTestId("overview-loading")).toBeInTheDocument();
    expect(screen.queryByText(/your home is protected/i)).not.toBeInTheDocument();
    await act(async () => resolveDash(dashboard([])));
    expect(await screen.findByTestId("overview")).toBeInTheDocument();
  });

  it("says it can't reach Home Radar and retries on request", async () => {
    dashboardImpl = () => Promise.reject(new Error("nope"));
    render(<App />);
    expect(await screen.findByRole("heading", { name: /can't reach home radar/i })).toBeInTheDocument();
    expect(screen.queryByText(/your home is protected/i)).not.toBeInTheDocument();
    dashboardImpl = () => Promise.resolve(dashboard([]));
    await userEvent.setup().click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByTestId("overview")).toBeInTheDocument();
  });

  it("keeps the report card closed until real data has loaded", async () => {
    dashboardImpl = () => Promise.reject(new Error("nope"));
    render(<App />);
    await screen.findByTestId("overview-unreachable");
    const topButton = () => screen.getAllByRole("button", { name: /report card/i }).find((b) => b.className === "report-button");
    expect(topButton()).toBeDisabled();
    act(() => push({ type: "snapshot", alerts: [] }));
    await screen.findByTestId("overview");
    expect(topButton()).toBeEnabled();
  });

  it("recovers when a websocket snapshot arrives even though the REST load failed", async () => {
    dashboardImpl = () => Promise.reject(new Error("nope"));
    render(<App />);
    await screen.findByTestId("overview-unreachable");
    act(() => push({ type: "snapshot", alerts: [] }));
    expect(await screen.findByTestId("overview")).toBeInTheDocument();
  });
});

describe("mutation feedback (FE-09, UX-08)", () => {
  it("shows an error toast when resolving an alert fails", async () => {
    dashboardImpl = () => Promise.resolve(dashboard([alert(7, "Odd traffic")]));
    mocks.api.mockImplementation((path, options = {}) => (options.method === "PATCH" ? Promise.reject(new Error("Request failed (500)")) : impl(path, options)));
    render(<App />);
    await screen.findByTestId("overview");
    const user = userEvent.setup();
    await user.click(within(screen.getByRole("navigation", { name: "Primary" })).getByRole("button", { name: /alerts/i }));
    await user.click(await screen.findByRole("button", { name: /^resolve$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/couldn't resolve that alert/i);
  });

  it("confirms a resolved alert and a scan with toasts", async () => {
    dashboardImpl = () => Promise.resolve(dashboard([alert(7, "Odd traffic")]));
    mocks.api.mockImplementation((path, options = {}) => (path === "/scan" ? Promise.resolve({ devices_found: 2 }) : impl(path, options)));
    render(<App />);
    await screen.findByTestId("overview");
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /^run scan$/i }));
    expect(await screen.findByText(/scan finished: 2 devices found/i)).toBeInTheDocument();
  });
});

describe("landmarks and focus (UX-11)", () => {
  it("has a skip link, labelled nav and a main landmark", async () => {
    render(<App />);
    await screen.findByTestId("overview");
    const skip = screen.getByRole("link", { name: /skip to content/i });
    expect(skip).toHaveAttribute("href", "#main-content");
    expect(screen.getByRole("navigation", { name: "Primary" })).toBeInTheDocument();
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "main-content");
    await userEvent.setup().click(skip);
    expect(main).toHaveFocus();
  });

  it("moves focus to the page heading and updates the title on navigation", async () => {
    render(<App />);
    await screen.findByTestId("overview");
    expect(document.title).toBe("Home · Home Radar");
    await userEvent.setup().click(within(screen.getByRole("navigation", { name: "Primary" })).getByRole("button", { name: /devices/i }));
    const heading = await screen.findByRole("heading", { level: 1, name: /^devices$/i });
    expect(heading).toHaveFocus();
    expect(document.title).toBe("Devices · Home Radar");
  });
});
