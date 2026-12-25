import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn(), dashboardSocket: vi.fn(), setStoredToken: vi.fn(), reauthenticate: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, dashboardSocket: mocks.dashboardSocket, setStoredToken: mocks.setStoredToken, reauthenticate: mocks.reauthenticate }));

import App from "../App";
import { setLanguage } from "../lib/i18n";
import { NAV } from "../lib/nav";
import { HIGHLIGHTS, WHATS_NEW_KEY, WHATS_NEW_VERSION, WhatsNew, availableHighlights, markWhatsNewSeen, resetWhatsNewDecision, whatsNewPending } from "./WhatsNew";

const TITLE = "What's new in Home Radar 2.0";

// A browser that used Home Radar before this version: a saved sign-in, no notes seen yet.
const returningBrowser = () => { window.localStorage.clear(); window.localStorage.setItem("homeradar_token", "saved-sign-in"); resetWhatsNewDecision(); };
const newBrowser = () => { window.localStorage.clear(); resetWhatsNewDecision(); };

beforeEach(newBrowser);
afterEach(() => { setLanguage("en"); window.localStorage.clear(); resetWhatsNewDecision(); });

describe("WhatsNew dialog", () => {
  it("lists the highlights with a 'Take me there' button each", () => {
    render(<WhatsNew onClose={() => {}} onNavigate={() => {}} />);
    const dialog = screen.getByRole("dialog", { name: TITLE });
    for (const title of ["Protection", "Internet health", "What happened", "Español", "Dark mode"]) {
      expect(within(dialog).getByText(title)).toBeInTheDocument();
    }
    const expected = availableHighlights().length;
    expect(expected).toBeGreaterThanOrEqual(5);
    expect(within(dialog).getAllByRole("listitem")).toHaveLength(expected);
    expect(within(dialog).getAllByRole("button", { name: /^Take me there/ })).toHaveLength(expected);
  });

  it("explains why the numbers changed overnight, in both languages", () => {
    const { unmount } = render(<WhatsNew onClose={() => {}} />);
    expect(screen.getByText(/^Your scores may look different\./)).toBeInTheDocument();
    unmount();
    setLanguage("es");
    render(<WhatsNew onClose={() => {}} />);
    expect(screen.getByText(/^Tus puntuaciones pueden verse distintas\./)).toBeInTheDocument();
  });

  it("defines six highlights and shows Family only when that page exists", () => {
    expect(HIGHLIGHTS).toHaveLength(6);
    const hasFamily = NAV.some((item) => item.id === "Family");
    expect(availableHighlights().some((item) => item.id === "family")).toBe(hasFamily);
    render(<WhatsNew onClose={() => {}} nav={[...NAV.filter((item) => item.id !== "Family"), { id: "Family" }]} />);
    expect(screen.getByText("Family")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(6);
  });

  it("every highlight points at a real page", () => {
    const pages = new Set(NAV.map((item) => item.id));
    for (const item of availableHighlights()) expect(pages.has(item.page)).toBe(true);
  });

  it("'Take me there' navigates to the page and closes", async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    const onClose = vi.fn();
    render(<WhatsNew onClose={onClose} onNavigate={onNavigate} />);
    await user.click(screen.getByRole("button", { name: "Take me there: Internet health" }));
    expect(onNavigate).toHaveBeenCalledWith("Health");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("closes on 'Got it', the close button and Escape", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<WhatsNew onClose={onClose} />);
    await user.click(screen.getByRole("button", { name: "Got it" }));
    await user.click(screen.getByRole("button", { name: "Close" }));
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it("is translated into Spanish", () => {
    setLanguage("es");
    render(<WhatsNew onClose={() => {}} />);
    const dialog = screen.getByRole("dialog", { name: "Novedades de Home Radar 2.0" });
    expect(within(dialog).getByText("Salud del internet")).toBeInTheDocument();
    expect(within(dialog).getByText("Modo oscuro")).toBeInTheDocument();
    expect(within(dialog).getAllByText("Llévame ahí").length).toBeGreaterThan(0);
    expect(within(dialog).getByRole("button", { name: "Entendido" })).toBeInTheDocument();
  });

  it("is pending for a returning browser until it is marked seen", () => {
    returningBrowser();
    expect(whatsNewPending()).toBe(true);
    expect(window.localStorage.getItem(WHATS_NEW_KEY)).toBeNull(); // only closing it counts as seen
    markWhatsNewSeen();
    expect(window.localStorage.getItem(WHATS_NEW_KEY)).toBe(WHATS_NEW_VERSION);
    expect(whatsNewPending()).toBe(false);
    resetWhatsNewDecision();
    expect(whatsNewPending()).toBe(false);
  });

  it("is never pending in a browser that has not used Home Radar, and marks it up to date", () => {
    newBrowser();
    expect(whatsNewPending()).toBe(false);
    expect(window.localStorage.getItem(WHATS_NEW_KEY)).toBe(WHATS_NEW_VERSION);
    // A sign-in saved later in the same visit must not flip the decision.
    window.localStorage.setItem("homeradar_token", "saved-sign-in");
    expect(whatsNewPending()).toBe(false);
    resetWhatsNewDecision();
    expect(whatsNewPending()).toBe(false);
  });

  it("comes back once for the next version", () => {
    newBrowser();
    window.localStorage.setItem(WHATS_NEW_KEY, "1.9");
    expect(whatsNewPending()).toBe(true);
  });
});

describe("WhatsNew in the app shell", () => {
  const dashboard = { status: { blocklist_domains: 10 }, devices: [], alerts: [], traffic: {} };
  const apiWith = (setup) => (path) => {
    if (path === "/dashboard") return Promise.resolve(JSON.parse(JSON.stringify(dashboard)));
    if (path === "/setup") return typeof setup === "function" ? setup() : Promise.resolve(setup);
    if (path === "/settings") return Promise.resolve({ household_name: "Test Home", notifications_enabled: false });
    return Promise.resolve({});
  };
  beforeEach(() => {
    mocks.api.mockReset();
    mocks.dashboardSocket.mockReset();
    mocks.dashboardSocket.mockReturnValue({ close: () => {} });
  });

  it("stays hidden in a browser that is new to Home Radar", async () => {
    mocks.api.mockImplementation(apiWith({ complete: true }));
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Report card" })).toBeEnabled());
    await Promise.resolve();
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
  });

  it("shows once after load when setup is complete, then never again", async () => {
    returningBrowser();
    mocks.api.mockImplementation(apiWith({ complete: true }));
    const user = userEvent.setup();
    const first = render(<App />);
    const dialog = await screen.findByRole("dialog", { name: TITLE });
    await user.click(within(dialog).getByRole("button", { name: "Take me there: Protection" }));
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Protection", current: "page" })).toBeInTheDocument();
    expect(window.localStorage.getItem(WHATS_NEW_KEY)).toBe(WHATS_NEW_VERSION);
    first.unmount();
    resetWhatsNewDecision(); // a later visit

    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Report card" })).toBeEnabled());
    await Promise.resolve();
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
  });

  it("does not show during the first-run setup wizard, or right after finishing it", async () => {
    returningBrowser();
    mocks.api.mockImplementation((path, options = {}) => {
      if (path === "/setup" && options.method === "POST") return Promise.resolve({ complete: true });
      return apiWith({ complete: false })(path);
    });
    const user = userEvent.setup();
    render(<App />);
    await screen.findByText(/turn this machine into your network lookout/i);
    await waitFor(() => expect(screen.getByRole("button", { name: "Report card", hidden: true })).toBeEnabled());
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();

    await user.type(screen.getByLabelText(/what should we call this household/i), "Smiths");
    await user.click(screen.getByRole("button", { name: /continue/i }));
    await user.click(await screen.findByRole("button", { name: /continue/i }));
    await user.click(await screen.findByRole("button", { name: /open home radar/i }));
    await waitFor(() => expect(screen.queryByText(/turn this machine into your network lookout/i)).not.toBeInTheDocument());
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
    expect(whatsNewPending()).toBe(false);
    expect(window.localStorage.getItem(WHATS_NEW_KEY)).toBe(WHATS_NEW_VERSION);
  });

  it("does not show when the setup status could not be read", async () => {
    returningBrowser();
    mocks.api.mockImplementation(apiWith(() => Promise.reject(new Error("offline"))));
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Report card" })).toBeEnabled());
    await Promise.resolve();
    expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
  });
});
