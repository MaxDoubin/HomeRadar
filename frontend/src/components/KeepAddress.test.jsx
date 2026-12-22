import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => null, tokenReady: async () => "t" }));

import { DnsSetupGuide } from "./DnsSetupGuide";
import { KeepAddress } from "./KeepAddress";
import { RescueCardButton, RescueSheet, dashboardUrl } from "./RescueCard";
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
const ALERT = { id: 1, severity: "critical", device_id: null, created_at: "2026-01-01T12:00:00Z", title: "Home Radar's address changed",
  // Word for word what backend/monitor/address_guard.py alert_text() writes.
  description: "This computer was at 192.168.1.50 and is now at 192.168.1.73. Any router or device still set to 192.168.1.50 can't look up websites, so the internet may seem down at home. To fix it, open your router's settings, find the DNS server 192.168.1.50 and change it to 192.168.1.73. Then turn Wi-Fi off and back on, on all your devices. When that is done, open Protection in Home Radar and choose \"Yes, I moved it\". It is also using a different connection than before (cable or Wi-Fi). Going back to that one fixes it too. This is a different network than before. If this computer is away from home or using a VPN, change nothing: bring it back home or turn the VPN off." };

beforeEach(() => { mocks.api.mockReset(); });
afterEach(() => { setLanguage("en"); document.body.className = ""; vi.unstubAllGlobals(); });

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
    expect(screen.getByText("Done. Your router keeps 192.168.1.50 for this computer.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "It's not reserved any more" }));
    expect(mocks.api).toHaveBeenLastCalledWith("/protection/address/reserved", { method: "POST", body: JSON.stringify({ address: "192.168.1.50", reserved: false }) });
  });

  it("is green for a fixed address without asking for anything", () => {
    render(<KeepAddress address={address({ state: "steady", temporary: false })} />);
    expect(screen.getByText(/has a fixed address, so 192\.168\.1\.50 stays the same/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "I've reserved it" })).toBeNull();
    expect(screen.queryByText("If the address keeps changing")).toBeNull();
  });

  it("says when it cannot tell, and works without a MAC", () => {
    render(<KeepAddress address={address({ temporary: null, mac: null, router: null, netmask: null })} />);
    expect(screen.getByText(/can't tell on this computer whether its address can change/)).toBeInTheDocument();
    expect(screen.getByText(/It's the device with the address 192\.168\.1\.50/)).toBeInTheDocument();
    expect(screen.getAllByText("the one shown there now")).toHaveLength(2);
  });

  it("opens the fixed address steps when the address keeps changing, and never offers to do it", () => {
    const { rerender } = render(<KeepAddress address={address()} />);
    expect(screen.getByText("If the address keeps changing").closest("details").open).toBe(false);
    rerender(<KeepAddress address={address({ keeps_changing: true, changes: 3 })} />);
    const details = screen.getByText("If the address keeps changing").closest("details");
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
    const thanks = await screen.findByText(/now expects your devices at 192\.168\.1\.73/);
    await waitFor(() => expect(thanks.closest("p")).toHaveFocus());
    expect(screen.queryByTestId("address-moved")).toBeNull();
    expect(screen.getByRole("heading", { name: "Your devices are protected" })).toBeInTheDocument();
  });

  it("keeps the notice and says why when it could not be confirmed", async () => {
    answers(() => { throw new Error("This computer isn't connected to your network right now. Connect it, then try again."); });
    render(<Protection />);
    await userEvent.click(await screen.findByRole("button", { name: "Yes, I moved it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("isn't connected to your network");
    expect(screen.getByRole("button", { name: "Yes, I moved it" })).toBeEnabled();
  });

  it("tells someone away from home to change nothing", async () => {
    mocks.api.mockImplementation(async (path) => (path === "/protection/setup" ? setup() : status({ address: { ...moved, other_network: true, other_connection: true } })));
    render(<Protection />);
    const notice = await screen.findByTestId("address-moved");
    expect(within(notice).getByText(/away from home or using a VPN, change nothing/)).toBeInTheDocument();
    expect(within(notice).getByText(/from cable to Wi-Fi/)).toBeInTheDocument();
  });

  it("is said on Home, and Home never calls everyone protected meanwhile", async () => {
    const onNavigate = vi.fn();
    render(<ProtectionBanner status={status()} onNavigate={onNavigate} />);
    expect(screen.getByTestId("protection-banner")).toHaveTextContent("Home Radar's address changed, so websites may not open at home.");
    await userEvent.click(screen.getByRole("button", { name: "See how to fix it" }));
    expect(onNavigate).toHaveBeenCalledWith("Protection");
    expect(coverage(status({ level: "partial", protected_devices: 3 })).level).toBe("partial");
  });

  it("gives the exact fix in the alert, with a way to the steps, and reads fully in Spanish", async () => {
    const onNavigate = vi.fn();
    const { unmount } = render(<AlertGuide alert={ALERT} onNavigate={onNavigate} />);
    expect(screen.getByText(/find the DNS server 192\.168\.1\.50 and change it to 192\.168\.1\.73/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "See how to fix it" }));
    expect(onNavigate).toHaveBeenCalledWith("Protection");
    unmount();
    setLanguage("es");
    const spanish = translateBackend(ALERT.description);
    expect(spanish).toContain("busca el servidor DNS 192.168.1.50 y cámbialo a 192.168.1.73");
    expect(spanish).not.toMatch(/\b(the|your|this|then|and|when)\b/i);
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
