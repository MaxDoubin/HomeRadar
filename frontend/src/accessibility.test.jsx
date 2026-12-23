import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { setLanguage } from "./lib/i18n";

const mocks = vi.hoisted(() => ({ api: vi.fn(), dashboardSocket: vi.fn(), reauthenticate: vi.fn() }));
vi.mock("./api", () => mocks);

import App, { ASK_EVERY_MS, OFFLINE_NOTE_MS } from "./App";
import { Overview } from "./pages/Overview";
import { SetupWizard } from "./pages/SetupWizard";
import { openLine } from "./test/openLine";

const dashboard = { status: { security_score: 80, dns_enabled: true }, devices: [], alerts: [], traffic: { queries: 0 } };

beforeEach(() => {
  mocks.api.mockImplementation((path) => Promise.resolve(path === "/dashboard" ? dashboard : path === "/setup" ? { complete: true } : {}));
  mocks.dashboardSocket.mockReset();
});
afterEach(() => { setLanguage("en"); vi.useRealTimers(); });

describe("When Home Radar stops answering", () => {
  const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });

  const away = () => mocks.api.mockImplementation(() => Promise.reject(Object.assign(new Error("away"), { status: 0 })));
  const later = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  const note = () => screen.queryByText(/isn't answering right now/);
  let snapshot;
  let socket;

  beforeEach(async () => {
    vi.useFakeTimers();
    socket = { close: vi.fn() };
    mocks.dashboardSocket.mockImplementation((handler) => { snapshot = handler; return socket; });
    render(<App />);
    await settle();
    act(() => snapshot(dashboard));
  });

  it("says so in a status after a few seconds, and stops once it is back", async () => {
    expect(note()).toBeNull();
    away();
    act(() => socket.onclose({ code: 1006 }));
    await later(OFFLINE_NOTE_MS - 100);
    expect(note()).toBeNull();
    await later(200);
    expect(note().closest("[role='status']")).toBeTruthy();
    act(() => snapshot(dashboard));
    expect(note()).toBeNull();
  });

  it("stays quiet and current when only the live connection is missing", async () => {
    const fresh = { ...dashboard, alerts: [{ id: 7, title: "New device connected", severity: "warn", created_at: new Date().toISOString() }] };
    mocks.api.mockImplementation((path) => Promise.resolve(path === "/dashboard" ? fresh : {}));
    act(() => socket.onclose({ code: 1013 }));
    await later(OFFLINE_NOTE_MS + 100);
    expect(note()).toBeNull();
    expect(screen.getAllByText("New device connected").length).toBeGreaterThan(0);
    // It keeps asking, so a Home Radar that stops later is still noticed, and so is its return.
    away();
    await later(ASK_EVERY_MS + 100);
    expect(note()).not.toBeNull();
    mocks.api.mockImplementation((path) => Promise.resolve(path === "/dashboard" ? dashboard : {}));
    await later(ASK_EVERY_MS + 100);
    expect(note()).toBeNull();
  });

  it("does not wait forever for a computer that was switched off", async () => {
    mocks.api.mockImplementation((path, { signal } = {}) => new Promise((_, reject) => { signal?.addEventListener("abort", () => reject(new Error("gave up"))); }));
    act(() => socket.onclose({ code: 1006 }));
    await later(OFFLINE_NOTE_MS + 8000);
    expect(note()).not.toBeNull();
  });

  it("stops asking once the live connection is back", async () => {
    act(() => socket.onclose({ code: 1006 }));
    await later(OFFLINE_NOTE_MS + 100);
    act(() => snapshot(dashboard));
    const asked = () => mocks.api.mock.calls.filter(([path]) => path === "/dashboard").length;
    const before = asked();
    await later(ASK_EVERY_MS * 3);
    expect(asked()).toBe(before);
  });
});

describe("Home when a part can't be loaded", () => {
  it("says so on the bedtime and security cards instead of checking forever", async () => {
    mocks.dashboardSocket.mockReturnValue({ close: vi.fn() });
    mocks.api.mockImplementation((path) => (path === "/dashboard" ? Promise.resolve(dashboard)
      : path === "/setup" ? Promise.resolve({ complete: true })
        : ["/bedtime", "/vulnerabilities"].includes(path) ? Promise.reject(new Error("no")) : Promise.resolve({})));
    render(<App />);
    await openLine("This week and in total");
    expect(await screen.findByText("We couldn't load the bedtimes right now.")).toBeTruthy();
    expect(await screen.findByText("We couldn't load the security checks right now.")).toBeTruthy();
    expect(screen.queryByText("Checking schedules…")).toBeNull();
  });

  it("says so when Home is opened while Home Radar is away, and fills in once it is back", async () => {
    mocks.api.mockImplementation(() => Promise.reject(new Error("away")));
    const { rerender } = render(<Overview data={dashboard} onNavigate={() => {}} onSelect={() => {}} offline />);
    await openLine("This week and in total");
    expect(await screen.findByText("We couldn't load the bedtimes right now.")).toBeTruthy();
    expect(screen.getByText("We couldn't load the security checks right now.")).toBeTruthy();
    mocks.api.mockImplementation((path) => Promise.resolve(path === "/bedtime" ? { devices: [] } : {}));
    rerender(<Overview data={dashboard} onNavigate={() => {}} onSelect={() => {}} />);
    await vi.waitFor(() => expect(screen.queryByText("We couldn't load the bedtimes right now.")).toBeNull());
  });

  it("puts what needs attention before the numbers", async () => {
    mocks.dashboardSocket.mockReturnValue({ close: vi.fn() });
    render(<App />);
    const attention = await screen.findByRole("heading", { name: "Needs your attention" });
    const numbers = screen.getByRole("region", { name: "Protection summary" });
    expect(attention.compareDocumentPosition(numbers) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

describe("Page titles", () => {
  const setup = (complete) => mocks.api.mockImplementation((path) => Promise.resolve(path === "/dashboard" ? dashboard : path === "/setup" ? { complete } : {}));
  beforeEach(() => { mocks.dashboardSocket.mockReturnValue({ close: vi.fn() }); });

  it("names the report card while it is open and gives the page its title back", async () => {
    setup(true);
    render(<App />);
    await screen.findByTestId("overview");
    expect(document.title).toBe("Home · Home Radar");
    fireEvent.click(screen.getByRole("button", { name: "Report card" }));
    expect(document.title).toBe("Report card · Home Radar");
    fireEvent.keyDown(document, { key: "Escape" });
    await vi.waitFor(() => expect(document.title).toBe("Home · Home Radar"));
  });

  it("names the setup wizard for as long as it is open, in the language chosen there", async () => {
    setup(false);
    render(<App />);
    const wizard = await screen.findByRole("dialog");
    // The dialog is on the page a moment before the effect that names the tab has run.
    await vi.waitFor(() => expect(document.title).toBe("Setup · Home Radar"));
    fireEvent.change(within(wizard).getByRole("combobox"), { target: { value: "es" } });
    expect(document.title).toBe("Configuración inicial · Home Radar");
    fireEvent.click(within(wizard).getByRole("button", { name: "Continuar" }));
    fireEvent.click(within(wizard).getByRole("button", { name: "Continuar" }));
    fireEvent.click(within(wizard).getByRole("button", { name: "Abrir Home Radar" }));
    await vi.waitFor(() => expect(document.title).toBe("Inicio · Home Radar"));
  });
});

describe("Setup when saving fails", () => {
  const openLastStep = () => {
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  };

  it("explains what happened and lets the family try again", async () => {
    const done = vi.fn();
    render(<SetupWizard onComplete={done} />);
    openLastStep();
    mocks.api.mockRejectedValueOnce(Object.assign(new Error("Failed to fetch"), { name: "TypeError" }));
    fireEvent.click(screen.getByRole("button", { name: "Open Home Radar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("couldn't save your choices. Can't reach Home Radar.");
    expect(done).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Open Home Radar" }));
    await vi.waitFor(() => expect(done).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
