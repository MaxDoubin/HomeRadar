import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => null, tokenReady: async () => "t" }));

import { DnsSetupGuide } from "./DnsSetupGuide";
import { KeepAddress } from "./KeepAddress";
import { RescueCardButton, RescueSheet, dashboardUrl } from "./RescueCard";
import { overviewHeadline } from "../insights";
import { Alerts } from "../pages/Alerts";
import { ProtectionBanner } from "./ProtectionBanner";
import { AlertGuide } from "./AlertGuide";
import { Protection } from "../pages/Protection";
import { coverage } from "../lib/blockStats";
import { translateBackend } from "../lib/backendText";
import { DEVICE_TABS } from "../lib/deviceTabs";
import { setLanguage } from "../lib/i18n";

const KEYS = DEVICE_TABS.map((item) => item.key);
const address = (over = {}) => ({
  state: "may_change", address: "192.168.1.50", expected: "192.168.1.50", mac: "B8:27:EB:12:34:56", temporary: true, reserved: false,
  router: "192.168.1.1", netmask: "255.255.255.0", reason: null, moved_at: null, other_connection: false, other_network: false,
  changes: 0, keeps_changing: false, ipv6_name_servers: [], simulated: false, ...over,
});
const setup = (over = {}) => ({
  lan_ip: "192.168.1.50", recommended_dns: "192.168.1.50", dns_port: 53, dashboard_port: 8000, dashboard_on_network: true, port_note: null,
  router_steps: ["Open your router page."], os_steps: Object.fromEntries(KEYS.map((key) => [key, [`${key} setup`]])),
  undo_steps: { router: ["Save, then turn Wi-Fi off and back on, on every device."], ...Object.fromEntries(KEYS.map((key) => [key, [`${key} undo`]])) },
  isp_notes: [], address: address(), ...over,
});
const moved = address({ state: "moved", address: "192.168.1.73", moved_at: "2026-01-01T12:00:00+00:00" });
const status = (over = {}) => ({
  level: "unprotected", protected_devices: 0, total_devices: 3, dns_filtering_enabled: true, dns: { listening: true, answering: true },
  headline: "x", devices: [], lan_ip: "192.168.1.73", address: moved, ...over,
});
// Word for word what backend/monitor/address_guard.py alert_text() writes: tests/test_protection_copy.py compares them.
const DESCRIPTIONS = {
  moved: "This computer was at 192.168.1.50 and is now at 192.168.1.73. Any router or device still set to 192.168.1.50 can't look up websites, so the internet may seem down at home. If this computer is away from home right now, change nothing. To fix it, open your router's settings, find the DNS server 192.168.1.50 and change it to 192.168.1.73. Then turn Wi-Fi off and back on, on all your devices. When that is done, open Protection in Home Radar and choose \"Yes, I moved it\". It is also using a different connection than before (cable or Wi-Fi). Going back to that one fixes it too.",
  unused: "This computer was at 192.168.1.50 and is now at 192.168.1.73. No other device has used Home Radar yet, so this only matters if your router or a device is set to 192.168.1.50. If this computer is away from home right now, change nothing. To fix it, open your router's settings, find the DNS server 192.168.1.50 and change it to 192.168.1.73. Then turn Wi-Fi off and back on, on all your devices. When that is done, open Protection in Home Radar and choose \"Yes, I moved it\".",
  away: "This computer was at 192.168.1.50 and is now at 10.0.0.9. This is a different network than before. If this computer is away from home or using a VPN, change nothing: bring it back home or turn the VPN off. If it is at home and you have a new router, set the DNS server in the router's settings to 10.0.0.9. Then turn Wi-Fi off and back on, on all your devices. When that is done, open Protection in Home Radar and choose \"Yes, I moved it\".",
};
const ALERT = { id: 1, severity: "critical", device_id: null, alert_key: "address-moved", created_at: "2026-01-01T12:00:00Z", title: "Home Radar's address changed", description: DESCRIPTIONS.moved };


beforeEach(() => { mocks.api.mockReset(); });
afterEach(() => { setLanguage("en"); document.body.className = ""; vi.unstubAllGlobals(); });

const FIXED = "If your router can't do this, or the address keeps changing";

describe("Keep this address", () => {
  it("explains why, shows the MAC to type and turns green once reserved", async () => {
    const onChange = vi.fn();
    const { rerender } = render(<KeepAddress address={address()} onChange={onChange} />);
    expect(screen.getByRole("heading", { name: "Keep this address" })).toBeInTheDocument();
    expect(screen.getByText(/only lends this address/)).toBeInTheDocument();
    expect(screen.getByText("B8:27:EB:12:34:56")).toBeInTheDocument();
    expect(screen.queryByText(/private one that changes/)).toBeNull();
    mocks.api.mockResolvedValue(address({ state: "steady", reserved: true }));
    await userEvent.click(screen.getByRole("button", { name: "I've reserved it" }));
    expect(mocks.api).toHaveBeenCalledWith("/protection/address/reserved", { method: "POST", body: JSON.stringify({ address: "192.168.1.50", reserved: true }) });
    rerender(<KeepAddress address={onChange.mock.calls[0][0]} onChange={onChange} />);
    const done = screen.getByText("Done. You told us your router keeps 192.168.1.50 for this computer.");
    expect(done.closest("p")).toHaveFocus();
    mocks.api.mockResolvedValue(address());
    await userEvent.click(screen.getByRole("button", { name: "Undo: I haven't reserved it" }));
    expect(mocks.api).toHaveBeenLastCalledWith("/protection/address/reserved", { method: "POST", body: JSON.stringify({ address: "192.168.1.50", reserved: false }) });
    rerender(<KeepAddress address={onChange.mock.calls[1][0]} onChange={onChange} />);
    expect(screen.getByRole("button", { name: "I've reserved it" })).toHaveFocus();
  });

  it("keeps the keyboard on the button while it saves and after an error, and saves once", async () => {
    let fail;
    mocks.api.mockReturnValue(new Promise((resolve, reject) => { fail = reject; }));
    render(<KeepAddress address={address()} />);
    const button = screen.getByRole("button", { name: "I've reserved it" });
    button.focus();
    await userEvent.keyboard("{Enter}");
    expect(button).toHaveFocus();
    expect(button).toBeEnabled();
    expect(button).toHaveAttribute("aria-disabled", "true");
    await userEvent.keyboard("{Enter}");
    expect(mocks.api).toHaveBeenCalledTimes(1);
    await act(async () => fail(new Error("offline")));
    expect(screen.getByRole("alert")).toHaveTextContent("offline");
    expect(button).toHaveFocus();
    expect(button).not.toHaveAttribute("aria-disabled");
  });

  it("does not take the focus when the answer changes by itself", () => {
    const { rerender } = render(<KeepAddress address={address()} />);
    rerender(<KeepAddress address={address({ reserved: true, state: "steady" })} />);
    expect(document.body).toHaveFocus();
  });

  it("gives the two copy buttons in the guide their own names", async () => {
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: async () => {} } });
    render(<DnsSetupGuide setup={setup()} />);
    expect(screen.getByRole("button", { name: "Copy address" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Copy hardware address" }));
    expect(await screen.findByText("Hardware address copied.")).toBeInTheDocument();
    expect(screen.queryByText("Address copied.")).toBeNull();
  });

  it("is green for a fixed address without asking for anything", () => {
    render(<KeepAddress address={address({ state: "steady", temporary: false })} />);
    expect(screen.getByText(/has a fixed address, so 192\.168\.1\.50 stays the same/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "I've reserved it" })).toBeNull();
    expect(screen.queryByText(FIXED)).toBeNull();
  });

  it("says when it cannot tell, and works without a MAC", () => {
    render(<KeepAddress address={address({ temporary: null, mac: null, router: null, netmask: null })} />);
    expect(screen.getByText(/can't tell on this computer whether its address can change/)).toBeInTheDocument();
    expect(screen.getByText(/It's the device with the address 192\.168\.1\.50/)).toBeInTheDocument();
    expect(screen.getAllByText("the one shown there now")).toHaveLength(2);
  });

  it("opens the fixed address steps when the address keeps changing, and never offers to do it", () => {
    const { rerender } = render(<KeepAddress address={address()} />);
    expect(screen.getByText(FIXED).closest("details").open).toBe(false);
    rerender(<KeepAddress address={address({ keeps_changing: true, changes: 3 })} />);
    const details = screen.getByText(FIXED).closest("details");
    expect(details.open).toBe(true);
    expect(within(details).getByText("It has changed 3 times in the last three months.")).toBeInTheDocument();
    expect(within(details).getByText(/Home Radar can't change its own address/)).toBeInTheDocument();
    expect(within(details).getByText("255.255.255.0")).toBeInTheDocument();
    expect(within(details).queryByRole("button")).toBeNull();
  });

  it("warns about a private hardware address, and mentions IPv6 only as a possibility", () => {
    render(<KeepAddress address={address({ mac: "7A:11:22:33:44:55", ipv6_name_servers: ["fe80::1"] })} />);
    expect(screen.getByText(/private one that changes by itself/)).toBeInTheDocument();
    expect(screen.getByText("Some devices might be able to skip Home Radar")).toBeInTheDocument();
    expect(screen.getByText(/fe80::1\. .*It's only a possibility\./)).toBeInTheDocument();
  });

  it("says plainly that a container cannot check, and shows nothing without a network", () => {
    const { container, rerender } = render(<KeepAddress address={address({ state: "unknown", address: null, mac: null, reason: "container" })} />);
    expect(screen.getByText(/runs inside a container \(Docker\), so it can't see/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
    rerender(<KeepAddress address={address({ state: "no_network", address: null })} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("labels demo data and does not let it be confirmed", () => {
    render(<KeepAddress address={address({ simulated: true })} />);
    expect(screen.getByText("Simulated")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "I've reserved it" })).toBeDisabled();
  });

  it("shows why the server refused, in the reader's language", async () => {
    setLanguage("es");
    mocks.api.mockRejectedValue(new Error("The address changed again. Reload this page and check it before you confirm."));
    render(<KeepAddress address={address()} />);
    await userEvent.click(screen.getByRole("button", { name: "Ya la reservé" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("La dirección volvió a cambiar.");
  });

  it("sits in the guide with the rescue card, both before the router steps", () => {
    render(<DnsSetupGuide setup={setup()} />);
    const headings = screen.getAllByRole("heading").map((node) => node.textContent);
    expect(headings.slice(1, 5)).toEqual(["The address to use", "Keep this address", "Before you change anything: the rescue card", "Best way: change your router once"]);
  });

  it("does not recommend Docker's private address", () => {
    render(<DnsSetupGuide setup={setup({ recommended_dns: null, lan_ip: null, address: address({ state: "unknown", address: null }) })} />);
    expect(screen.getByText(/Use the address of the computer that runs Docker/)).toBeInTheDocument();
    expect(screen.queryByText(/Check that this computer is connected/)).toBeNull();
  });
});

describe("when the address moved", () => {
  const answers = (post) => mocks.api.mockImplementation(async (path, options = {}) => {
    if (options.method === "POST") return post();
    if (path === "/protection/setup") return setup({ recommended_dns: "192.168.1.73", address: moved });
    return answers.done ? status({ level: "protected", protected_devices: 3, address: address({ address: "192.168.1.73", expected: "192.168.1.73" }) }) : status();
  });
  beforeEach(() => { answers.done = false; });

  it("shows both addresses and the fix, then accepts the new one", async () => {
    answers(() => { answers.done = true; return address({ address: "192.168.1.73", expected: "192.168.1.73" }); });
    render(<Protection />);
    const notice = await screen.findByTestId("address-moved");
    expect(within(notice).getByRole("heading", { name: "Home Radar's address changed" })).toBeInTheDocument();
    expect(within(notice).getByText("Find the DNS server 192.168.1.50 and change it to 192.168.1.73. If you set it on single devices instead, change it on each one.")).toBeInTheDocument();
    expect(screen.queryByText("Your devices aren't protected yet")).toBeNull();
    await userEvent.click(within(notice).getByRole("button", { name: "Yes, I moved it" }));
    expect(mocks.api).toHaveBeenCalledWith("/protection/address/confirm", { method: "POST", body: JSON.stringify({ address: "192.168.1.73" }) });
    const thanks = await screen.findByTestId("address-confirmed");
    expect(thanks).toHaveTextContent("now expects your devices at 192.168.1.73");
    await waitFor(() => expect(thanks).toHaveFocus());
    // The card on the fridge has the old address now.
    expect(thanks).toHaveTextContent("Your printed rescue card has the old address. Print a new one.");
    expect(within(thanks).getByRole("button", { name: "Open the rescue card" })).toBeInTheDocument();
    expect(screen.queryByTestId("address-moved")).toBeNull();
    expect(screen.getByRole("heading", { name: "Your devices are protected" })).toBeInTheDocument();
  });

  it("keeps the notice and says why when it could not be confirmed", async () => {
    answers(() => { throw new Error("This computer isn't connected to your network right now. Connect it, then try again."); });
    render(<Protection />);
    await userEvent.click(await screen.findByRole("button", { name: "Yes, I moved it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("isn't connected to your network");
    expect(screen.getByRole("button", { name: "Yes, I moved it" })).toHaveFocus();
  });

  it("on another network asks first, and keeps the router steps closed", async () => {
    mocks.api.mockImplementation(async (path) => (path === "/protection/setup" ? setup() : status({ address: { ...moved, address: "10.0.0.9", other_network: true } })));
    render(<Protection />);
    const notice = await screen.findByTestId("address-moved");
    expect(within(notice).getByRole("heading", { name: "Home Radar is on a different network" })).toBeInTheDocument();
    expect(within(notice).getByText(/away from home or using a VPN\? Then change nothing\./)).toBeInTheDocument();
    expect(notice).not.toHaveTextContent("You can fix it in a few minutes");
    const steps = within(notice).getByText("It's at home and I have a new router").closest("details");
    expect(steps.open).toBe(false);
    expect(within(steps).getByText(/^Set the DNS server to 10\.0\.0\.9\./)).toBeInTheDocument();
    expect(within(steps).getByText("Yes, I moved it")).toBeInTheDocument();
    expect(within(notice).getAllByText("Yes, I moved it")).toHaveLength(1);
  });

  it("says what it knows: the router may still have the old address, or nobody used Home Radar yet", async () => {
    mocks.api.mockImplementation(async (path) => (path === "/protection/setup" ? setup() : status({ address: { ...moved, in_use: true, other_connection: true } })));
    const { unmount } = render(<Protection />);
    let notice = await screen.findByTestId("address-moved");
    expect(notice).toHaveTextContent("it may still send devices to the old address");
    expect(notice).toHaveTextContent("Is this computer away from home right now? Then change nothing.");
    expect(within(notice).getByText(/from cable to Wi-Fi/)).toBeInTheDocument();
    unmount();
    mocks.api.mockImplementation(async (path) => (path === "/protection/setup" ? setup() : status({ address: { ...moved, in_use: false } })));
    render(<Protection />);
    notice = await screen.findByTestId("address-moved");
    expect(notice).toHaveTextContent("No other device has used Home Radar yet");
    expect(notice).not.toHaveTextContent("websites don't open at home");
  });

  it("puts a filter that isn't running before the address, on Home too", async () => {
    const stopped = status({ dns: { listening: false, answering: null }, headline: "Web filtering is switched on but isn't running right now, so your devices are not protected." });
    mocks.api.mockImplementation(async (path) => (path === "/protection/setup" ? setup() : stopped));
    const { unmount } = render(<Protection />);
    expect(await screen.findByText(/isn't running right now/)).toBeInTheDocument();
    expect(screen.queryByTestId("address-moved")).toBeNull();
    unmount();
    render(<ProtectionBanner status={stopped} />);
    expect(screen.getByTestId("protection-banner")).toHaveTextContent("isn't running right now");
  });

  const waitingStatus = (overdue, over = {}) => status({
    headline: "Waiting for your devices to find the new address. This can take a few minutes.",
    address: address({ address: "192.168.1.73", expected: "192.168.1.73", waiting: { old: "192.168.1.50", since: "2026-01-01T12:00:00+00:00", overdue } }), ...over,
  });

  it("waits for the devices after the family's word, then turns green by itself", async () => {
    // The page starts its timer a moment after it shows the answer: the clock only moves here.
    const pass = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
    vi.useFakeTimers();
    try {
      let answer = waitingStatus(false);
      mocks.api.mockImplementation(async (path) => (path === "/protection/setup" ? setup() : answer));
      render(<Protection />);
      await pass(0);
      expect(screen.getByRole("heading", { name: "Waiting for your devices" })).toBeInTheDocument();
      expect(screen.getByText(/^Waiting for your devices to find the new address/)).toBeInTheDocument();
      expect(screen.getByTestId("address-confirmed")).toHaveTextContent("Print a new one."); // also after a reload
      expect(screen.queryByRole("heading", { name: "Your devices are protected" })).toBeNull();
      answer = status({ level: "protected", protected_devices: 3, address: address({ address: "192.168.1.73", expected: "192.168.1.73" }) });
      await pass(19_000);
      expect(screen.queryByRole("heading", { name: "Your devices are protected" })).toBeNull();
      await pass(1_000);
      expect(screen.getByRole("heading", { name: "Your devices are protected" })).toBeInTheDocument();
      expect(screen.getByTestId("protection-news")).toHaveTextContent("Your devices are protected");
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows the router steps again when no device came", async () => {
    mocks.api.mockImplementation(async (path) => (path === "/protection/setup" ? setup() : waitingStatus(true)));
    const { unmount } = render(<Protection />);
    const notice = await screen.findByTestId("address-not-found");
    expect(within(notice).getByText(/^Make sure the DNS server is 192\.168\.1\.73, not 192\.168\.1\.50\./)).toBeInTheDocument();
    expect(within(notice).getByRole("button", { name: "Open the rescue card" })).toBeInTheDocument();
    expect(screen.queryByTestId("address-confirmed")).toBeNull(); // no thanks while it isn't working
    unmount();
    render(<ProtectionBanner status={waitingStatus(true)} />);
    expect(screen.getByRole("button", { name: "See how to fix it" })).toBeInTheDocument();
  });

  it("notices a move while the page is open: a new alert, or coming back to the tab", async () => {
    let answer = status({ level: "protected", protected_devices: 3, address: address() });
    mocks.api.mockImplementation(async (path) => (path === "/protection/setup" ? setup() : answer));
    const { rerender } = render(<Protection openAlerts={1} />);
    expect(await screen.findByRole("heading", { name: "Your devices are protected" })).toBeInTheDocument();
    expect(screen.getByTestId("protection-news")).toBeEmptyDOMElement();
    answer = status();
    rerender(<Protection openAlerts={2} />);
    expect(await screen.findByTestId("address-moved")).toBeInTheDocument();
    expect(screen.getByTestId("protection-news")).toHaveTextContent("Home Radar's address changed");
    answer = status({ level: "protected", protected_devices: 3, address: address() });
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(await screen.findByRole("heading", { name: "Your devices are protected" })).toBeInTheDocument();
    mocks.api.mockRejectedValue(new Error("offline")); // a look that fails changes nothing
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(screen.getByRole("heading", { name: "Your devices are protected" })).toBeInTheDocument();
  });

  it("asks which address the router has when this computer has two", async () => {
    let answer = status({ level: "protected", protected_devices: 3, address: address({ address: "192.168.1.73", expected: null, choices: ["192.168.1.73", "192.168.1.50"] }) });
    mocks.api.mockImplementation(async (path, options = {}) => {
      if (options.method !== "POST") return path === "/protection/setup" ? setup() : answer;
      answer = status({ level: "protected", protected_devices: 3, address: address({ choices: [] }) });
      return answer.address;
    });
    render(<Protection />);
    const panel = await screen.findByTestId("address-choice");
    await userEvent.click(within(panel).getByRole("button", { name: "192.168.1.50" }));
    expect(mocks.api).toHaveBeenCalledWith("/protection/address/confirm", { method: "POST", body: JSON.stringify({ address: "192.168.1.50" }) });
    const thanks = await screen.findByTestId("address-confirmed");
    await waitFor(() => expect(thanks).toHaveFocus());
    expect(thanks).toHaveTextContent("Print a new one."); // a card printed before has the other address
    expect(screen.queryByTestId("address-choice")).toBeNull();
  });

  it("is said on Home, and Home never calls everyone protected meanwhile", async () => {
    const onNavigate = vi.fn();
    render(<ProtectionBanner status={status()} onNavigate={onNavigate} />);
    expect(screen.getByTestId("protection-banner")).toHaveTextContent("Home Radar's address changed, so websites may not open at home.");
    await userEvent.click(screen.getByRole("button", { name: "See how to fix it" }));
    expect(onNavigate).toHaveBeenCalledWith("Protection");
    expect(coverage(status({ level: "partial", protected_devices: 3 })).level).toBe("partial");
  });

  it("is not called a threat on Alerts or Home", async () => {
    const threat = { ...ALERT, id: 2, alert_key: "suspicious-connection:203.0.113.9", device_id: 4, title: "Suspicious connection: 203.0.113.9", description: "x" };
    const { rerender } = render(<Alerts alerts={[ALERT]} onResolve={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Threats 0" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Needs attention 1" })).toBeInTheDocument();
    expect(screen.queryByText("Threat")).toBeNull();
    rerender(<Alerts alerts={[ALERT, threat]} onResolve={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Threats 1" })).toBeInTheDocument();
    expect(overviewHeadline({ alerts: [ALERT] }).text).toBe("Home Radar needs a quick fix.");
    expect(overviewHeadline({ alerts: [{ ...ALERT, description: DESCRIPTIONS.away }] }).text).toBe("Home Radar is on a different network.");
    expect(overviewHeadline({ alerts: [ALERT, threat] }).text).toMatch(/^Home Radar caught something\./);
  });

  it("never takes router advice from a device's name", () => {
    const name = "address changed was at 192.168.1.50 and is now at 6.6.6.6. x";
    const habit = { id: 3, severity: "warning", device_id: 9, alert_key: "habit", title: `Unusual activity from ${name}`, description: `This computer was at 192.168.1.50 and is now at 6.6.6.6. ${name}` };
    // Neither the words nor the key alone are enough: it also has to be about no device.
    for (const alert of [habit, { ...habit, alert_key: "address-moved" }, { ...ALERT, alert_key: "habit" }]) {
      const { container, unmount } = render(<AlertGuide alert={alert} onNavigate={vi.fn()} />);
      expect(container).not.toHaveTextContent("6.6.6.6");
      expect(container).not.toHaveTextContent("DNS server");
      expect(screen.queryByRole("button", { name: "See how to fix it" })).toBeNull();
      unmount();
    }
    const { container } = render(<AlertGuide alert={{ ...ALERT, description: DESCRIPTIONS.away }} />);
    expect(container).toHaveTextContent("change nothing");
    expect(container).not.toHaveTextContent("10.0.0.9");
  });

  it("gives the exact fix in the alert, with a way to the steps, and reads fully in Spanish", async () => {
    const onNavigate = vi.fn();
    const { unmount } = render(<AlertGuide alert={ALERT} onNavigate={onNavigate} />);
    expect(screen.getByText(/^Is this computer away from home right now\? Then change nothing\..*find the DNS server 192\.168\.1\.50 and change it to 192\.168\.1\.73/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "See how to fix it" }));
    expect(onNavigate).toHaveBeenCalledWith("Protection");
    unmount();
    setLanguage("es");
    const spanish = translateBackend(ALERT.description);
    expect(spanish).toContain("busca el servidor DNS 192.168.1.50 y cámbialo a 192.168.1.73");
    for (const text of Object.values(DESCRIPTIONS)) expect(translateBackend(text)).not.toMatch(/\b(the|your|this|then|and|when|has|if)\b/i);
    // The security grade shows the headline as its reason.
    expect(translateBackend("Home Radar's address changed from 192.168.1.50 to 192.168.1.73, so devices that still use the old one can't look up websites.")).toMatch(/^La dirección de Home Radar cambió de 192\.168\.1\.50 a 192\.168\.1\.73/);
  });
});

describe("the rescue card", () => {
  it("has undo steps for the router and every kind of device in the guide", () => {
    render(<RescueSheet setup={setup()} language="en" />);
    expect(screen.getByRole("heading", { name: "No internet? Do this first." })).toBeInTheDocument();
    expect(screen.getByText("Save, then turn Wi-Fi off and back on, on every device.")).toBeInTheDocument();
    for (const key of KEYS) expect(screen.getByText(`${key} undo`)).toBeInTheDocument();
    for (const label of ["Name", "Phone", "Old DNS value (write it down before you change it)", "Home Radar's address"]) expect(screen.getByText(label)).toBeInTheDocument();
    expect(screen.getByText("192.168.1.50")).toBeInTheDocument();
    // A phone that was never paired shows a code screen instead of the dashboard.
    expect(screen.getByText("It asks for a six-digit code:").closest("li")).toHaveTextContent("do part 2 if websites still don't open.");
  });

  it("undoes the address that is still in the router after a move", () => {
    const typed = "Find the DNS settings, usually under Internet, WAN, LAN or DHCP, where 192.168.1.50 was typed in.";
    render(<RescueSheet setup={setup({ recommended_dns: "192.168.1.73", undo_address: "192.168.1.50", undo_steps: { router: [typed] }, address: moved })} language="es" />);
    expect(screen.getByText(/donde se escribió 192\.168\.1\.50\.$/)).toBeInTheDocument();
    expect(screen.getByText("192.168.1.73")).toBeInTheDocument(); // where Home Radar opens now
  });

  it("asks for the addresses a container can't see, and uses the one the page was opened at", () => {
    const docker = setup({ recommended_dns: null, undo_address: null, undo_steps: { router: ["Find the DNS settings, usually under Internet, WAN, LAN or DHCP, where this appliance's IP address was typed in."] }, address: address({ state: "unknown", address: null, router: null }) });
    const { unmount } = render(<RescueSheet setup={docker} language="en" />);
    expect(screen.getByText("Home Radar's address (write it here)")).toBeInTheDocument();
    expect(screen.getByText("Your router's address (write it here)")).toBeInTheDocument();
    expect(screen.getByText(/type Home Radar's address from the box above/)).toBeInTheDocument();
    unmount();
    vi.stubGlobal("location", { ...window.location, hostname: "192.168.1.60", port: "8000", protocol: "http:" });
    render(<RescueSheet setup={docker} language="en" />);
    expect(screen.getByText("192.168.1.60")).toBeInTheDocument();
    expect(screen.getByText(/open http:\/\/192\.168\.1\.60:8000/)).toBeInTheDocument();
    expect(screen.getByText(/where 192\.168\.1\.60 was typed in\.$/)).toBeInTheDocument();
  });

  it("offers the other language without changing the dashboard's, and prints that one", async () => {
    const print = vi.fn();
    vi.stubGlobal("print", print);
    render(<RescueCardButton setup={setup()} />);
    await userEvent.click(screen.getByRole("button", { name: "Open the rescue card" }));
    const dialog = screen.getByRole("dialog", { name: "Rescue card for the fridge" });
    expect(within(dialog).getByText("No internet? Do this first.")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Español" }));
    expect(within(dialog).getByText("¿Sin internet? Haz esto primero.")).toBeInTheDocument();
    expect(within(dialog).getByText("Guarda y luego apaga y enciende el Wi-Fi en cada dispositivo.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Print the card" }));
    expect(print).toHaveBeenCalledTimes(1);
    const sheet = screen.getByTestId("rescue-print");
    expect(sheet.parentElement).toBe(document.body);
    expect(document.body).toHaveClass("printing-rescue-card");
    expect(sheet.querySelector(".rescue-card")).toHaveAttribute("lang", "es");
    act(() => { window.dispatchEvent(new Event("afterprint")); });
    expect(screen.queryByTestId("rescue-print")).toBeNull();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Open the rescue card" })).toHaveFocus();
  });

  it("sends people to the dashboard by number, on whatever port they use now", () => {
    const at = (port, protocol = "http:") => ({ protocol, port });
    expect(dashboardUrl(setup(), at("8080"))).toBe("http://192.168.1.50:8080");
    expect(dashboardUrl(setup(), at(""))).toBe("http://192.168.1.50");
    expect(dashboardUrl(setup(), at("", "https:"))).toBe("http://192.168.1.50:8000");
    expect(dashboardUrl(setup({ dashboard_on_network: false }), at("8000"))).toBe("http://127.0.0.1:8000");
    expect(dashboardUrl(setup({ recommended_dns: null }), at("8000"))).toBeNull();
  });

  it("loads the steps itself when opened on its own, and can try again", async () => {
    mocks.api.mockRejectedValueOnce(new Error("offline")).mockResolvedValue(setup());
    render(<RescueCardButton />);
    await userEvent.click(screen.getByRole("button", { name: "Open the rescue card" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("couldn't load the setup steps");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No internet? Do this first.")).toBeInTheDocument();
  });
});
