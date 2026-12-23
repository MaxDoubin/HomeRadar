import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => null, tokenReady: async () => "t" }));

import { setLanguage } from "../lib/i18n";
import { plantSlots } from "../lib/slots";
import { openLine } from "../test/openLine";
import { Protection } from "./Protection";
import { DnsSetupGuide } from "../components/DnsSetupGuide";
import { ProtectionBanner } from "../components/ProtectionBanner";

const setup = {
  lan_ip: "192.168.1.5", recommended_dns: "192.168.1.5", dns_port: 53, port_note: null,
  router_steps: ["Open your router page.", "Set DNS to the address above."],
  os_steps: { windows: ["Open Settings, Network."], macos: ["Open System Settings."], ios: ["Open Wi-Fi, tap the i."], android: ["Open Wi-Fi settings."], chromeos: ["Open Network."], game_consoles: ["Open network settings."] },
  isp_notes: [{ title: "Cox Panoramic gateways", note: "Cox locks DNS.", alternatives: ["Use bridge mode.", "Set DNS on each device."] }],
};
const status = (over = {}) => ({
  protected_devices: 2, total_devices: 4, dns_filtering_enabled: true, dns: { listening: true, listen: "0.0.0.0:53", answering: true }, lan_ip: "192.168.1.5",
  headline: "2 of 4 devices are protected.", level: "partial",
  devices: [
    { device_id: 1, name: "Kitchen Echo", ip: "192.168.1.10", coverage: "covered", last_query_at: new Date().toISOString() },
    { device_id: 2, name: "Dad's laptop", ip: "192.168.1.11", coverage: "not_covered", last_query_at: null },
    { device_id: 3, name: "Old camera", ip: "192.168.1.12", coverage: "unknown", last_query_at: null },
    { device_id: 4, name: "Phone", ip: "192.168.1.13", coverage: "covered", last_query_at: null },
  ], ...over,
});

function route(map) {
  mocks.api.mockImplementation(async (path, options = {}) => {
    const key = `${options.method || "GET"} ${path}`;
    const value = map[key];
    if (value instanceof Error) throw value;
    if (value === undefined) throw new Error(`unmocked ${key}`);
    return typeof value === "function" ? value() : value;
  });
}

beforeEach(() => { mocks.api.mockReset(); });
afterEach(() => { plantSlots(); vi.restoreAllMocks(); });

describe("Protection page", () => {
  it("shows a partial hero, the count, and devices with not-yet first", async () => {
    route({ "GET /protection/status": status(), "GET /protection/setup": setup });
    render(<Protection />);
    expect(await screen.findByRole("heading", { name: "Some devices aren't protected yet" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /^2 of 4.devices protected$/ })).toBeInTheDocument();
    expect(screen.queryByText("Dad's laptop")).toBeNull(); // the cards below stay near
    await openLine("See all 4 devices");
    const items = screen.getAllByRole("listitem").filter((li) => li.closest(".coverage-list"));
    expect(items[0]).toHaveTextContent("Dad's laptop");
    expect(within(items[0]).getByText("Not yet")).toBeInTheDocument();
    expect(screen.getByText("Not sure yet")).toBeInTheDocument();
    expect(screen.getAllByText(/no website lookups seen yet/)).toHaveLength(3);
    expect(await screen.findByRole("heading", { name: "Set up protection" })).toBeInTheDocument();
  });

  it("names an unnamed device like Devices does, in Spanish too", async () => {
    const device = { device_id: 5, name: "Phone (private address)", display_name: "Phone (private address)", custom_name: null, hostname: null, device_type: "phone", uses_private_address: true, ip: "192.168.1.14", coverage: "covered", last_query_at: null };
    route({ "GET /protection/status": status({ devices: [device] }), "GET /protection/setup": setup });
    setLanguage("es");
    try {
      render(<Protection />);
      expect(await screen.findByText("Teléfono (dirección privada)")).toBeInTheDocument();
      expect(screen.queryByText(/private address/)).toBeNull();
    } finally { setLanguage("en"); }
  });

  it("never says protected when protection is off", async () => {
    route({ "GET /protection/status": status({ level: "off", dns_filtering_enabled: false, protected_devices: 0, headline: "Protection is off." }), "GET /protection/setup": setup });
    render(<Protection />);
    expect(await screen.findByRole("heading", { name: "Protection is turned off" })).toBeInTheDocument();
    expect(screen.queryByText("Your devices are protected")).not.toBeInTheDocument();
  });

  it.each([["off", false], ["partial", true]])("takes Set up protection to the guide when protection is %s", async (level, listening) => {
    route({
      "GET /protection/status": status({ level, dns: { listening } }), "GET /protection/setup": setup,
      "GET /dns/categories": { categories: [{ id: "gambling", enabled: false, locked: false, list_state: "ready", people: [], people_count: 0, device_overrides_count: 0, blocked_24h: 0 }], people: [], protection_on: false },
    });
    render(<Protection />);
    await userEvent.click(await screen.findByRole("button", { name: "Set up protection" }));
    expect(screen.getByRole("heading", { name: "Set up protection" })).toHaveFocus();
    // Pointing a router at a service that is off would take the home offline.
    expect(screen.queryAllByText(/lookup service is off\. Ask whoever set it up/)).toHaveLength(listening ? 0 : 1);
  });

  it("collapses the setup guide when fully protected", async () => {
    route({ "GET /protection/status": status({ level: "protected", protected_devices: 4, headline: "All good." }), "GET /protection/setup": setup });
    render(<Protection />);
    expect(await screen.findByRole("heading", { name: "Your devices are protected" })).toBeInTheDocument();
    expect(screen.getByText("Add more devices or review the setup steps")).toBeInTheDocument();
  });

  it("runs the self-test and announces friendly results", async () => {
    route({
      "GET /protection/status": status(), "GET /protection/setup": setup,
      "POST /protection/self-test": { ok: true, filtering_enabled: true, summary: "Protection is working.", allowed_test: { name: "Normal website", passed: true, detail: "Answered" }, blocked_test: { name: "Known ad site", passed: true, detail: "Blocked" } },
    });
    render(<Protection />);
    await userEvent.click(await screen.findByRole("button", { name: "Test my protection" }));
    expect(await screen.findByText("Protection is working.")).toBeInTheDocument();
    expect(screen.getAllByText("Passed")).toHaveLength(2);
    expect(screen.getByText("Protection is working.").closest("[aria-live='polite']")).not.toBeNull();
  });

  it("shows a friendly message when a test is already running (429)", async () => {
    const busy = Object.assign(new Error("busy"), { status: 429 });
    route({ "GET /protection/status": status(), "GET /protection/setup": setup, "POST /protection/self-test": busy });
    render(<Protection />);
    await userEvent.click(await screen.findByRole("button", { name: "Test my protection" }));
    expect(await screen.findByText(/already running/)).toBeInTheDocument();
  });

  it("offers retry when the status fails", async () => {
    route({ "GET /protection/status": new Error("down") });
    render(<Protection />);
    const box = (await screen.findByText("Couldn't check your protection")).closest(".panel");
    expect(within(box).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("still checks and allows websites when only the first answer is missing, and keeps what was typed", async () => {
    route({ "GET /protection/status": new Error("down"), "GET /protection/setup": setup, "GET /dns/allow": { household: [], devices: [] } });
    render(<Protection section="website-check" />);
    await waitFor(() => expect(screen.getByRole("heading", { name: "Check a website" })).toHaveFocus());
    await userEvent.type(screen.getByLabelText("Website to check"), "school.example");
    expect(await screen.findByLabelText("Website to always allow")).toBeInTheDocument();
    // Whether a router may point here is not known, so there are no steps for it.
    expect(screen.queryByRole("heading", { name: "Set up protection" })).toBeNull();
    route({ "GET /protection/status": status(), "GET /protection/setup": setup, "GET /dns/allow": { household: [], devices: [] } });
    await userEvent.click(within(screen.getByText("Couldn't check your protection").closest(".panel")).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Set up protection" })).toBeInTheDocument();
    expect(screen.getByLabelText("Website to check")).toHaveValue("school.example");
  });

  it("draws each added part once, also when the first answer only comes after Try again", async () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    const part = (id, card, Section = () => <p>{`added ${id}`}</p>) => ({ id, order: 1, card, Section });
    plantSlots({ protection: [
      part("one", "check"), part("two", "broken", () => <label>What looks wrong<input /></label>), part("three", "block"), part("four", "allowed"),
      part("five", "allowed", ({ status: known }) => <p>{`added five at ${known.level}`}</p>), // breaks until the answer is there
    ] });
    const rest = { "GET /protection/setup": setup, "GET /dns/allow": { household: [], devices: [] } };
    route({ "GET /protection/status": new Error("down"), ...rest });
    render(<Protection />);
    await screen.findByText("added four");
    const added = () => screen.getAllByText(/^added /).map((item) => item.textContent);
    expect(added()).toEqual(["added one", "added three", "added four"]);
    await userEvent.type(screen.getByLabelText("What looks wrong"), "no pictures");
    route({ "GET /protection/status": status(), ...rest });
    await userEvent.click(within(screen.getByText("Couldn't check your protection").closest(".panel")).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("added five at partial")).toBeInTheDocument();
    expect(added().sort()).toEqual(["added five at partial", "added four", "added one", "added three"]);
    expect(screen.getByLabelText("What looks wrong")).toHaveValue("no pictures"); // one field, as it was left
    expect(errors.mock.calls.filter(([text]) => /same key/.test(String(text)))).toEqual([]);
  });

  it("checks a website right after the answer and the test, before anything about single devices", async () => {
    route({ "GET /protection/status": status(), "GET /protection/setup": setup });
    render(<Protection />);
    await screen.findByRole("heading", { name: "Set up protection" });
    expect(screen.getAllByRole("heading", { level: 2 }).map((item) => item.textContent.replace(/\u00a0/g, " ")).slice(0, 4)).toEqual(["Some devices aren't protected yet", "Test my protection", "Check a website", "2 of 4 devices protected"]);
  });

  it("keeps the part a link asked for in place while the cards above it load", async () => {
    let grown;
    vi.stubGlobal("ResizeObserver", class { constructor(callback) { grown = callback; } observe() {} disconnect() {} });
    const scrolled = [];
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function show() { scrolled.push(this.id); };
    try {
      route({ "GET /protection/status": status(), "GET /protection/setup": setup, "GET /dns/allow": { household: [], devices: [] } });
      render(<Protection section="always-allowed" />);
      await waitFor(() => expect(screen.getByRole("heading", { name: "Always allowed websites" })).toHaveFocus());
      grown();
      expect(scrolled).toEqual(["always-allowed-title", "always-allowed-title"]);
    } finally { Element.prototype.scrollIntoView = original; vi.unstubAllGlobals(); }
  });
});

describe("DnsSetupGuide", () => {
  it("shows the address, port note, ISP alternatives and switches device tabs", async () => {
    route({ "GET /protection/setup": { ...setup, port_note: "Home Radar listens on port 5353." } });
    render(<DnsSetupGuide />);
    expect(await screen.findByLabelText("DNS address 192.168.1.5")).toBeInTheDocument();
    expect(screen.getByText("Home Radar listens on port 5353.")).toBeInTheDocument();
    expect(screen.getByText("Set DNS to the address above.")).toBeInTheDocument();
    expect(screen.getByText("Cox Panoramic gateways")).toBeInTheDocument();
    expect(screen.getByText("Use bridge mode.")).toBeInTheDocument();
    expect(screen.getByText("Open Settings, Network.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "iPhone / iPad" }));
    expect(screen.getByText("Open Wi-Fi, tap the i.")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "iPhone / iPad" })).toHaveAttribute("aria-selected", "true");
    screen.getByRole("tab", { name: "iPhone / iPad" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Android" })).toHaveAttribute("aria-selected", "true");
  });

  it("copies the address", async () => {
    const writeText = vi.fn().mockResolvedValue();
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<DnsSetupGuide setup={setup} />);
    await userEvent.click(screen.getByRole("button", { name: /copy address/i }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("192.168.1.5"));
    expect(await screen.findByText("Address copied.")).toBeInTheDocument();
  });
});

describe("ProtectionBanner", () => {
  it("shows for partial and links to Protection", async () => {
    route({ "GET /protection/status": status() });
    const onNavigate = vi.fn();
    render(<ProtectionBanner onNavigate={onNavigate} />);
    expect(await screen.findByText(/2 of 4.devices are protected/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Finish setup" }));
    expect(onNavigate).toHaveBeenCalledWith("Protection");
  });
  it("says protection is off when off", async () => {
    route({ "GET /protection/status": status({ level: "off" }) });
    render(<ProtectionBanner />);
    expect(await screen.findByText(/Protection is turned off/)).toBeInTheDocument();
  });
  it("renders nothing when protected", async () => {
    route({ "GET /protection/status": status({ level: "protected" }) });
    const { container } = render(<ProtectionBanner />);
    await waitFor(() => expect(mocks.api.mock.calls.length).toBeGreaterThan(0));
    expect(container).toBeEmptyDOMElement();
  });
  it("renders nothing when the request fails", async () => {
    route({ "GET /protection/status": new Error("x") });
    const { container } = render(<ProtectionBanner />);
    await waitFor(() => expect(mocks.api.mock.calls.length).toBeGreaterThan(0));
    expect(container).toBeEmptyDOMElement();
  });
});
