import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("../api", () => ({ api: vi.fn(() => Promise.resolve({ buckets: [] })) }));
import { DeviceRow } from "./DeviceRow";
import { TrustBreakdown } from "../pages/DeviceDrawer";
import { setLanguage } from "../lib/i18n";

// Factors exactly as backend/monitor/trust_scoring.py stores them.
const start = { label: "Starting point", points: 100, kind: "base", detail: "Every device starts at full health; points come off only for specific, fixable problems.", action: null };
const malware = { label: "Blocked from known malware sites 2 times", points: -6, kind: "deduction", detail: "In the last 24 hours this device tried to reach known malicious sites 2 times; Home Radar stopped each attempt.", action: "Check what is running on this device and scan it for malware." };
const alerts = { label: "Open security alerts (3)", points: -30, kind: "deduction", detail: "3 unresolved alerts about this device.", action: "Open the alerts, follow the advice, then mark them resolved." };
const trust = (score, status, factors = [start]) => ({ trust_score: score, trust: { score, status, factors, status_action: status === "unreviewed" ? "Review this device and tap Trust if it is yours" : null } });

const base = { id: 1, hostname: "kitchen-speaker", display_name: "kitchen-speaker", custom_name: null, vendor: "Sonos", ip: "192.168.1.5", mac: "AA:BB:CC:00:00:01", device_type: "speaker", last_seen: new Date().toISOString() };
const row = (device) => render(<DeviceRow device={{ ...base, ...device }} onSelect={() => {}} />);

afterEach(() => setLanguage("en"));

describe("DeviceRow address", () => {
  it("leaves no dangling dot when another device took over the address", () => {
    row({ ip: null });
    expect(screen.getByText(/Sonos/).textContent).not.toMatch(/·\s*$|null/);
  });
});

describe("DeviceRow trust band", () => {
  it("does not show 100 beside a device nobody has approved", () => {
    const { container } = row({ is_authorized: 0, ...trust(100, "unreviewed") });
    const chip = screen.getByText("No problems seen");
    expect(chip.className).toContain("neutral");
    expect(container.querySelector(".trust-number")).toBeNull();
    expect(container.querySelector(".trust-band").title).toBe("No problems seen so far (100 / 100), but nobody has approved this device.");
    expect(screen.queryByText("Good")).toBeNull();
  });
  it("shows Good with the number for an approved, healthy device", () => {
    const { container } = row({ is_authorized: 1, ...trust(100, "trusted") });
    expect(screen.getByText("Good").className).toContain("good");
    expect(container.querySelector(".trust-number").textContent).toBe("100");
  });
  it("warns about a device with open alerts or a low score, approved or not", () => {
    row({ is_authorized: 1, ...trust(90, "needs_attention") });
    expect(screen.getByText("Needs attention").className).toContain("warn");
    row({ id: 2, is_authorized: 0, ...trust(40, "unreviewed") });
    expect(screen.getAllByText("Needs attention")[1].className).toContain("danger");
    row({ id: 3, is_authorized: 1, ...trust(70, "trusted") });
    expect(screen.getByText("Fair").className).toContain("warn");
  });
  it("still works for a payload with only the bare score", () => {
    const { container } = row({ is_authorized: 1, trust_score: 88 });
    expect(container.querySelector(".trust-number").textContent).toBe("88");
    expect(screen.getByText("Good")).toBeTruthy();
  });
  it("translates the band to Spanish", () => {
    setLanguage("es");
    row({ is_authorized: 1, ...trust(70, "trusted") });
    expect(screen.getByText("Aceptable")).toBeTruthy();
  });
  it("names a device that hides its address without the placeholder maker", () => {
    row({ hostname: null, display_name: "Unknown device", vendor: "Private / randomized MAC", device_type: "phone", uses_private_address: true, is_authorized: 0, ...trust(100, "unreviewed") });
    expect(screen.getByText("Phone (private address)")).toBeTruthy();
    expect(screen.getByText(/Uses a private Wi-Fi address/)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/randomized/i);
  });
});

describe("TrustBreakdown", () => {
  const lines = (container) => [...container.querySelectorAll(".trust-line")].map((line) => line.textContent);
  const number = (text) => Number(text.replace("−", "-").match(/-?\d+(?= \/ 100$|$)/)[0]);

  it("lists the stored factors and a total that adds up", () => {
    const device = { ...base, is_authorized: 1, ...trust(64, "needs_attention", [start, alerts, malware]) };
    const { container } = render(<TrustBreakdown device={device} />);
    expect(lines(container)).toEqual(["Starting point100", "Open security alerts (3)−30", "Blocked from known malware sites 2 times−6", "Trust score64 / 100"]);
    const values = lines(container).map(number);
    expect(values.slice(0, -1).reduce((sum, value) => sum + value, 0)).toBe(values.at(-1));
    expect(container.textContent).toContain("3 unresolved alerts about this device.");
    expect(container.textContent).toContain("What to do: Open the alerts, follow the advice, then mark them resolved.");
    expect(container.textContent).not.toContain("Scores stay between 0 and 100");
  });
  it("says nothing was taken off for a clean device, and that an unapproved one still needs a decision", () => {
    const { container } = render(<TrustBreakdown device={{ ...base, is_authorized: 0, ...trust(100, "unreviewed") }} />);
    expect(lines(container)).toEqual(["Starting point100", "No problems seen, so nothing was taken off0", "Trust score100 / 100"]);
    expect(container.textContent).toContain("It can't tell whose device this is. Review this device and tap Trust if it is yours.");
    const trusted = render(<TrustBreakdown device={{ ...base, is_authorized: 1, ...trust(100, "trusted") }} />);
    expect(trusted.container.textContent).not.toContain("whose device");
  });
  it("notes the 0-100 limit when the deductions overshoot", () => {
    const heavy = [start, ...[1, 2, 3, 4].map((i) => ({ ...alerts, label: `Open security alerts (${i})` }))];
    const { container } = render(<TrustBreakdown device={{ ...base, ...trust(0, "needs_attention", heavy) }} />);
    expect(container.textContent).toContain("Scores stay between 0 and 100");
    expect(lines(container).at(-1)).toBe("Trust score0 / 100");
  });
  it("falls back to plain reasons, or a loading note, when there is no breakdown", () => {
    const { container, unmount } = render(<TrustBreakdown device={{ ...base, trust_score: 65 }} reasons={["Known maker", "Approved by you"]} />);
    expect([...container.querySelectorAll("li")].map((li) => li.textContent)).toEqual(["Known maker", "Approved by you"]);
    unmount();
    expect(render(<TrustBreakdown device={base} loading />).container.textContent).toBe("Calculating…");
  });
  it("shows the backend's factors in Spanish", () => {
    setLanguage("es");
    const { container } = render(<TrustBreakdown device={{ ...base, is_authorized: 0, ...trust(94, "unreviewed", [start, malware]) }} />);
    expect(lines(container).slice(0, 2)).toEqual(["Punto de partida100", "Bloqueado al intentar entrar en sitios de malware conocidos 2 veces−6"]);
    expect(lines(container)[2]).toMatch(/confianza94 \/ 100$/);
    expect(container.textContent).toContain("Qué hacer: Revisa qué se está ejecutando en este dispositivo y pásale un antivirus.");
    expect(container.textContent).toContain("Revisa este dispositivo y pulsa Confiar si es tuyo.");
    expect(container.textContent).not.toMatch(/Starting point|Blocked from|Review this device/);
  });
});
