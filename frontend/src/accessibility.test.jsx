import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { setLanguage } from "./lib/i18n";

const mocks = vi.hoisted(() => ({ api: vi.fn(), dashboardSocket: vi.fn(), reauthenticate: vi.fn() }));
vi.mock("./api", () => mocks);

import App, { OFFLINE_NOTE_MS } from "./App";
import { Overview } from "./pages/Overview";
import { ReportCard } from "./pages/ReportCard";
import { SetupWizard } from "./pages/SetupWizard";

const dashboard = { status: { security_score: 80, dns_enabled: true }, devices: [], alerts: [], traffic: { queries: 0 } };

beforeEach(() => {
  mocks.api.mockImplementation((path) => Promise.resolve(path === "/dashboard" ? dashboard : path === "/setup" ? { complete: true } : {}));
  mocks.dashboardSocket.mockReset();
});
afterEach(() => { setLanguage("en"); vi.useRealTimers(); });

describe("When Home Radar stops answering", () => {
  const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });

  it("says so in a status after a few seconds, and stops once it is back", async () => {
    vi.useFakeTimers();
    let snapshot;
    const socket = { close: vi.fn() };
    mocks.dashboardSocket.mockImplementation((handler) => { snapshot = handler; return socket; });
    render(<App />);
    await settle();
    act(() => snapshot(dashboard));
    expect(screen.queryByText(/isn't answering right now/)).toBeNull();
    act(() => socket.onclose({ code: 1006 }));
    await act(async () => { await vi.advanceTimersByTimeAsync(OFFLINE_NOTE_MS - 100); });
    expect(screen.queryByText(/isn't answering right now/)).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    expect(screen.getByText(/isn't answering right now/).closest("[role='status']")).toBeTruthy();
    act(() => snapshot(dashboard));
    expect(screen.queryByText(/isn't answering right now/)).toBeNull();
  });
});

describe("Home when a part can't be loaded", () => {
  it("says so on the bedtime and security cards instead of checking forever", async () => {
    mocks.dashboardSocket.mockReturnValue({ close: vi.fn() });
    mocks.api.mockImplementation((path) => (path === "/dashboard" ? Promise.resolve(dashboard)
      : path === "/setup" ? Promise.resolve({ complete: true })
        : ["/bedtime", "/vulnerabilities"].includes(path) ? Promise.reject(new Error("no")) : Promise.resolve({})));
    render(<App />);
    expect(await screen.findByText("We couldn't load the bedtimes right now.")).toBeTruthy();
    expect(await screen.findByText("We couldn't load the security checks right now.")).toBeTruthy();
    expect(screen.queryByText("Checking schedules…")).toBeNull();
  });

  it("says so when Home is opened while Home Radar is away, and fills in once it is back", async () => {
    mocks.api.mockImplementation((path) => (path === "/bedtime" ? Promise.resolve({ devices: [] }) : Promise.resolve({})));
    const { rerender } = render(<Overview data={dashboard} onNavigate={() => {}} onSelect={() => {}} offline />);
    expect(await screen.findByText("We couldn't load the bedtimes right now.")).toBeTruthy();
    expect(screen.getByText("We couldn't load the security checks right now.")).toBeTruthy();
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
  it("names the report card while it is open and gives the page its title back", () => {
    document.title = "Home · Home Radar";
    const { unmount } = render(<ReportCard data={dashboard} onClose={() => {}} />);
    expect(document.title).toBe("Report card · Home Radar");
    unmount();
    expect(document.title).toBe("Home · Home Radar");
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
    expect(document.title).toBe("Setup · Home Radar");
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
