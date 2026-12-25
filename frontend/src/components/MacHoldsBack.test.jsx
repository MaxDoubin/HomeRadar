import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => null, tokenReady: async () => "t" }));

import { ProtectionBanner } from "./ProtectionBanner";
import { gradeActions } from "./GradeActions";
import { DnsSetupGuide } from "./DnsSetupGuide";
import { overviewHeadline } from "../insights";
import { Protection } from "../pages/Protection";
import { Devices } from "../pages/Devices";
import { Overview } from "../pages/Overview";
import { SetupWizard } from "../pages/SetupWizard";
import { setLanguage } from "../lib/i18n";
import { plantSlots } from "../lib/slots";

const HEADLINE = "Your Mac is holding Home Radar back. It won't let Home Radar talk to the devices in your home.";
const TITLE = "Your Mac is holding Home Radar back";
const address = (over = {}) => ({
  state: "may_change", address: "192.168.1.50", expected: "192.168.1.50", mac: null, temporary: null, reserved: false, router: null,
  netmask: null, reason: null, moved_at: null, other_connection: false, other_network: false, choices: [], waiting: null, in_use: null,
  changes: 0, keeps_changing: false, ipv6_name_servers: [], simulated: false, ...over,
});
const free = (over = {}) => ({
  level: "protected", protected_devices: 3, total_devices: 3, dns_filtering_enabled: true, dns: { listening: true, answering: true },
  headline: "All 3 of your devices are protected.", devices: [], lan_ip: "192.168.1.50", address: address(), lan_access: { state: "ok", in_use: false }, ...over,
});
const held = (over = {}) => free({ level: "unprotected", protected_devices: 0, headline: HEADLINE, lan_access: { state: "held_back", in_use: false }, ...over });
// What the desktop app on a Mac answers: it runs without the filter.
const off = { level: "off", dns_filtering_enabled: false, dns: { listening: false, answering: null } };

let answer; // GET /protection/status
let checked; // POST /protection/lan-access/check
beforeEach(() => {
  answer = held();
  checked = async () => ({ state: "held_back", in_use: false });
  mocks.api.mockReset();
  mocks.api.mockImplementation(async (path) => {
    if (path === "/protection/status") return answer;
    if (path === "/protection/lan-access/check") return checked();
    if (path === "/protection/self-test") return { ok: true, summary: "" };
    if (path === "/protection/setup") return { lan_ip: "192.168.1.50", recommended_dns: "192.168.1.50", dns_port: 53, router_steps: [], os_steps: {}, undo_steps: { router: [] }, isp_notes: [], address: address() };
    throw new Error("not here");
  });
});
afterEach(() => { vi.useRealTimers(); setLanguage("en"); plantSlots(); });

const card = () => screen.findByTestId("mac-holds-back");
const statusCalls = () => mocks.api.mock.calls.filter(([path]) => path === "/protection/status").length;

describe("Your Mac is holding Home Radar back", () => {
  it("says what it means and the exact way to the switch", async () => {
    render(<Protection />);
    const notice = await card();
    expect(within(notice).getByRole("heading", { level: 2, name: TITLE })).toBeInTheDocument();
    expect(within(notice).getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "On the Mac that runs Home Radar, open the Apple menu and choose System Settings.",
      "Choose Privacy & Security, then Local Network.",
      "Turn on Home Radar.",
      "Come back here and press Check again.",
    ]);
    expect(notice).toHaveTextContent("Home Radar isn't in the list? Quit it, open it again, and choose Allow when your Mac asks.");
    expect(notice).toHaveTextContent("closing its window isn't enough: with Home Radar in front, hold down the Command key (⌘) and press Q.");
    expect(notice).not.toHaveTextContent(/router|websites/);
    expect(within(notice).queryByRole("button", { name: "Open the rescue card" })).toBeNull();
  });

  it("uses the names the Mac shows in Spanish", async () => {
    setLanguage("es");
    render(<Protection />);
    const notice = await card();
    for (const name of ["Configuración del Sistema", "Privacidad y seguridad", "Red local", "elige Permitir", "la tecla Comando (⌘) y presiona Q"]) expect(notice).toHaveTextContent(name);
    expect(within(notice).getByRole("button", { name: "Revisar de nuevo" })).toBeInTheDocument();
  });

  it("offers the way back for the router only when devices already use this Mac", async () => {
    answer = held({ lan_access: { state: "held_back", in_use: true } });
    render(<Protection />);
    const notice = await card();
    expect(notice).toHaveTextContent("so websites may not open on them."); // what the family notices, said first
    expect(notice).toHaveTextContent("Do websites not open at home right now? Set your router's DNS back to automatic until this is fixed.");
    expect(within(notice).getByRole("button", { name: "Open the rescue card" })).toBeInTheDocument();
  });

  it.each([
    ["with the filter off, as in the desktop app", off],
    ["before a changed address", { address: address({ state: "moved", address: "192.168.1.73", moved_at: "2026-01-01T12:00:00Z" }) }],
    ["before devices that look for a new address", { address: address({ waiting: { old: "192.168.1.40", since: "2026-01-01T12:00:00Z", overdue: true } }) }],
    ["before the question which address the router has", { protected_devices: 1, address: address({ choices: ["192.168.1.50", "192.168.1.73"] }) }],
  ])("is the only notice, %s", async (_name, over) => {
    answer = held(over);
    render(<Protection />);
    await card();
    expect(document.querySelectorAll(".protection-hero")).toHaveLength(1);
    for (const id of ["address-moved", "address-not-found", "address-confirmed", "address-choice"]) expect(screen.queryByTestId(id)).toBeNull();
  });

  it.each(["ok", "unknown", "no_network", undefined])("says nothing when the state is %s", async (state) => {
    answer = free({ lan_access: state && { state, in_use: false } });
    render(<><Protection /><ProtectionBanner /></>);
    expect(await screen.findByRole("heading", { name: "Your devices are protected" })).toBeInTheDocument();
    expect(screen.queryByText(new RegExp(TITLE))).toBeNull();
  });
});

describe("Check again", () => {
  it("says so when nothing changed, and keeps the keyboard where it is", async () => {
    render(<Protection />);
    const button = within(await card()).getByRole("button", { name: "Check again" });
    button.focus();
    await userEvent.keyboard("{Enter}");
    expect(mocks.api).toHaveBeenCalledWith("/protection/lan-access/check", { method: "POST" });
    expect(await screen.findByText("Your Mac still isn't letting Home Radar through. If the switch next to Home Radar is on, quit Home Radar and open it again.")).toBeInTheDocument();
    expect(button).toHaveFocus();
  });

  it("asks once, however often it is pressed", async () => {
    let done;
    checked = () => new Promise((resolve) => { done = resolve; });
    render(<Protection />);
    const button = within(await card()).getByRole("button", { name: "Check again" });
    await userEvent.dblClick(button);
    expect(button).toHaveTextContent("Checking…");
    expect(mocks.api.mock.calls.filter(([path]) => path.endsWith("/check"))).toHaveLength(1);
    await act(async () => done({ state: "held_back", in_use: false }));
  });

  it("takes the notice away and says that it worked", async () => {
    render(<Protection />);
    const button = within(await card()).getByRole("button", { name: "Check again" });
    checked = async () => { answer = free(); return { state: "ok", in_use: false }; };
    await userEvent.click(button);
    const thanks = await screen.findByTestId("mac-lets-go");
    expect(thanks).toHaveTextContent("Your Mac lets Home Radar through now. Home Radar is looking for your devices again, which can take a minute or two.");
    expect(thanks).toHaveFocus();
    expect(screen.queryByTestId("mac-holds-back")).toBeNull();
    expect(screen.getByRole("heading", { name: "Your devices are protected" })).toBeInTheDocument();
  });

  it("goes away without a thank-you when it is no longer sure", async () => {
    render(<Protection />);
    const button = within(await card()).getByRole("button", { name: "Check again" });
    checked = async () => { answer = free({ lan_access: { state: "unknown", in_use: false } }); return { state: "unknown", in_use: false }; };
    await userEvent.click(button);
    await waitFor(() => expect(screen.queryByTestId("mac-holds-back")).toBeNull());
    expect(screen.queryByTestId("mac-lets-go")).toBeNull();
    expect(screen.getByRole("heading", { name: "Your devices are protected" })).toHaveFocus();
  });

  it("leaves the focus alone when a part another feature added asks for a new look", async () => {
    plantSlots({ protection: [{ id: "added", card: "status", Section: ({ reload }) => <button type="button" onClick={reload}>Look again</button> }] });
    render(<Protection />);
    await card();
    const added = await screen.findByRole("button", { name: "Look again" });
    answer = free();
    await userEvent.click(added);
    expect(await screen.findByTestId("mac-lets-go")).not.toHaveFocus();
    expect(added).toHaveFocus();
    expect(screen.getByTestId("protection-news")).toHaveTextContent("Your Mac lets Home Radar through now.");
  });

  it("says why when Home Radar doesn't answer", async () => {
    checked = async () => { throw new Error("Failed to fetch"); };
    render(<Protection />);
    await userEvent.click(within(await card()).getByRole("button", { name: "Check again" }));
    expect(await screen.findByRole("alert")).not.toBeEmptyDOMElement();
    expect(screen.getByTestId("mac-holds-back")).toBeInTheDocument();
  });
});

describe("following the switch by itself", () => {
  it("changes back when the live data says so, reads it aloud and leaves the focus alone", async () => {
    const { rerender } = render(<Protection lanAccess="held_back" />);
    await card();
    answer = free();
    rerender(<Protection lanAccess="ok" />);
    const thanks = await screen.findByTestId("mac-lets-go");
    expect(thanks).not.toHaveFocus();
    expect(screen.getByTestId("protection-news")).toHaveTextContent("Your Mac lets Home Radar through now.");
    answer = held();
    rerender(<Protection lanAccess="held_back" />);
    await card();
    expect(screen.queryByTestId("mac-lets-go")).toBeNull();
    expect(screen.getByTestId("protection-news")).toHaveTextContent(TITLE);
  });

  it("also asks every 20 seconds while it is held back, and stops after", async () => {
    vi.useFakeTimers();
    render(<Protection />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByTestId("mac-holds-back")).toBeInTheDocument();
    answer = free();
    await act(async () => { await vi.advanceTimersByTimeAsync(20_000); });
    expect(screen.queryByTestId("mac-holds-back")).toBeNull();
    const before = statusCalls();
    await act(async () => { await vi.advanceTimersByTimeAsync(120_000); });
    expect(statusCalls()).toBe(before);
  });
});

describe("the good news afterwards", () => {
  const wait = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  const letGo = async (over) => {
    vi.useFakeTimers();
    const view = render(<Protection lanAccess="held_back" />);
    await wait(0);
    answer = free(over);
    view.rerender(<Protection lanAccess="ok" />);
    await wait(0);
    expect(screen.queryByTestId("mac-holds-back")).toBeNull();
    return view;
  };

  it("continues there when the focus was on Check again, although nobody pressed it", async () => {
    vi.useFakeTimers();
    render(<Protection />);
    await wait(0);
    screen.getByRole("button", { name: "Check again" }).focus();
    answer = free();
    await wait(20_000);
    expect(screen.getByTestId("mac-lets-go")).toHaveFocus();
    expect(screen.getByTestId("protection-news")).toBeEmptyDOMElement(); // the focus reads it already
    await wait(3 * 60_000);
    expect(screen.queryByTestId("mac-lets-go")).toBeNull();
    expect(screen.getByRole("heading", { name: "Your devices are protected" })).toHaveFocus();
  });

  it("leaves after a few minutes, and the focus alone when it is somewhere else", async () => {
    await letGo();
    const test = screen.getByRole("button", { name: "Test my protection" });
    test.focus();
    await wait(2 * 60_000);
    expect(screen.getByTestId("mac-lets-go")).toBeInTheDocument();
    await wait(60_000);
    expect(screen.queryByTestId("mac-lets-go")).toBeNull();
    expect(test).toHaveFocus();
  });

  it("doesn't stay above a network that is gone, and doesn't come back with it", async () => {
    const { rerender } = await letGo();
    expect(screen.getByTestId("mac-lets-go")).toBeInTheDocument();
    answer = free({ level: "unprotected", lan_access: { state: "no_network", in_use: false }, address: address({ state: "no_network" }) });
    rerender(<Protection lanAccess="no_network" />);
    await wait(0);
    expect(screen.getByRole("heading", { name: "Home Radar isn't connected to your network" })).toBeInTheDocument();
    expect(screen.queryByTestId("mac-lets-go")).toBeNull();
    answer = free();
    rerender(<Protection lanAccess="ok" />);
    await wait(0);
    expect(screen.queryByTestId("mac-lets-go")).toBeNull();
  });

  it("leaves too when a self-test finds the Mac holding it back again", async () => {
    await letGo();
    answer = held();
    fireEvent.click(screen.getByRole("button", { name: "Test my protection" }));
    await wait(0);
    expect(screen.getByTestId("mac-holds-back")).toBeInTheDocument();
    expect(screen.queryByTestId("mac-lets-go")).toBeNull();
  });

  it.each([
    ["a changed address", { address: address({ state: "moved", address: "192.168.1.73" }) }, "address-moved"],
    ["devices that look for a new address", { address: address({ waiting: { old: "192.168.1.40", since: "2026-01-01T12:00:00Z", overdue: false } }) }, "address-confirmed"],
    ["the question which address the router has", { address: address({ choices: ["192.168.1.50", "192.168.1.73"] }) }, "address-choice"],
  ])("leaves the place to %s", async (_name, over, notice) => {
    await letGo(over);
    expect(screen.getByTestId(notice)).toBeInTheDocument();
    expect(screen.queryByTestId("mac-lets-go")).toBeNull();
  });
});

describe("the other places", () => {
  it("leads from Home to the steps, also with the filter off", async () => {
    const go = vi.fn();
    const { container, rerender } = render(<ProtectionBanner status={held(off)} onNavigate={go} />);
    expect(screen.getByText(HEADLINE)).toBeInTheDocument();
    expect(container.querySelector(".protection-banner")).toHaveClass("off");
    await userEvent.click(screen.getByRole("button", { name: "See how to fix it" }));
    expect(go).toHaveBeenCalledWith("Protection");
    rerender(<ProtectionBanner status={held({ lan_access: { state: "held_back", in_use: true } })} />);
    expect(container.querySelector(".protection-banner")).toHaveClass("moved");
  });

  it("Home doesn't claim to be watching meanwhile, and follows the live data", async () => {
    const data = (lan_access) => ({ status: { device_count: 2, open_alert_count: 0, security_score: 100, dns_enabled: true, lan_access }, devices: [], alerts: [], traffic: {} });
    const { rerender } = render(<Overview data={data("held_back")} onNavigate={() => {}} onSelect={() => {}} />);
    expect(await screen.findByRole("heading", { level: 1, name: "Home Radar needs a quick fix." })).toBeInTheDocument();
    expect(screen.getByText("Home Radar looks for your devices again as soon as your Mac lets it.")).toBeInTheDocument();
    expect(screen.queryByText(/is watching/)).toBeNull();
    answer = free();
    rerender(<Overview data={data("ok")} onNavigate={() => {}} onSelect={() => {}} />);
    await waitFor(() => expect(screen.queryByTestId("protection-banner")).toBeNull());
    expect(screen.queryByText("Home Radar needs a quick fix.")).toBeNull();
  });

  it("a real threat still comes first on Home, and the line about the Mac doesn't answer it", async () => {
    const alerts = [{ id: 1, severity: "critical", title: "x" }];
    expect(overviewHeadline({ alerts, held: true }).tone).toBe("danger");
    render(<Overview data={{ status: { device_count: 2, open_alert_count: 1, security_score: 80, dns_enabled: true, lan_access: "held_back" }, devices: [], alerts, traffic: {} }} onNavigate={() => {}} onSelect={() => {}} />);
    expect(await screen.findByTestId("protection-banner")).toHaveTextContent(HEADLINE);
    expect(screen.getByText("Home Radar is watching 2\u00a0devices.", { normalizer: (text) => text })).toBeInTheDocument();
    expect(screen.queryByText(/as soon as your Mac lets it/)).toBeNull();
  });

  it("an empty list on Home waits for the Mac, not for another scan", async () => {
    render(<Overview data={{ status: { device_count: 0, open_alert_count: 0, security_score: 100, dns_enabled: true, lan_access: "held_back" }, devices: [], alerts: [], traffic: {} }} onNavigate={() => {}} onSelect={() => {}} />);
    expect(await screen.findByText("No devices found yet. They'll appear here once your Mac lets Home Radar through.")).toBeInTheDocument();
    expect(screen.queryByText(/Run a scan to find/)).toBeNull();
  });

  it("Devices says that its list isn't complete and leads to the steps", async () => {
    const go = vi.fn();
    const { rerender } = render(<Devices devices={[]} onSelect={() => {}} heldBack onNavigate={go} />);
    const line = screen.getByTestId("mac-hides-devices");
    expect(line).toHaveTextContent("Your Mac is holding Home Radar back, so most of your devices may be missing here.");
    await userEvent.click(within(line).getByRole("button", { name: "See how to fix it" }));
    expect(go).toHaveBeenCalledWith("Protection");
    rerender(<Devices devices={[]} onSelect={() => {}} />);
    expect(screen.queryByTestId("mac-hides-devices")).toBeNull();
  });

  it("the Protection page warns before the router steps while it is held back", async () => {
    const { rerender } = render(<Protection lanAccess="held_back" />);
    await card();
    expect(await screen.findByText(/Let Home Radar through on your Mac first, with the steps at the top of this page/)).toBeInTheDocument();
    expect(screen.getByText("No devices found yet. They'll appear here once your Mac lets Home Radar through.")).toBeInTheDocument();
    answer = free();
    rerender(<Protection lanAccess="ok" />);
    await waitFor(() => expect(screen.queryByText(/Let Home Radar through on your Mac first/)).toBeNull());
  });

  it("the setup guide says to fix the Mac before the router", async () => {
    const { rerender } = render(<DnsSetupGuide heldBack />);
    expect(await screen.findByText(/Let Home Radar through on your Mac first, with the steps at the top of this page/)).toBeInTheDocument();
    rerender(<DnsSetupGuide heldBack notRunning />); // one warning is enough
    expect(screen.queryByText(/Let Home Radar through on your Mac first/)).toBeNull();
  });

  it("the grade doesn't send anyone to the router first", () => {
    const [step] = gradeActions({ actions: [{ id: "free-mac-then-point-dns", title: "x", detail: "y", points_gain: 4, target: { screen: "dns", device_id: null } }] });
    expect(step.title).toBe("Let Home Radar through on your Mac, then send your devices through it");
    expect(step.go.page).toBe("Protection");
  });

  it("setup tells a family to choose Allow, only when the appliance says it runs on a Mac", () => {
    const line = "If your Mac asks whether Home Radar may find devices on your network, choose Allow.";
    vi.spyOn(window.navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)");
    const { rerender } = render(<SetupWizard onComplete={() => {}} />);
    expect(screen.queryByText(line)).toBeNull();
    rerender(<SetupWizard macAsks onComplete={() => {}} />);
    expect(screen.getByText(line)).toBeInTheDocument();
    vi.restoreAllMocks();
  });
});
