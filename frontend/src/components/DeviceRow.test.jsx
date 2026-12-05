import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("../api", () => ({ api: vi.fn(() => Promise.resolve({ buckets: [] })) }));
import { DeviceRow } from "./DeviceRow";
import { TrustBreakdown } from "../pages/DeviceDrawer";
import { setLanguage } from "../lib/i18n";

const base = { id: 1, hostname: "kitchen-speaker", vendor: "Sonos", ip: "192.168.1.5", mac: "AA:BB:CC:00:00:01", device_type: "speaker", last_seen: new Date().toISOString() };
const row = (device) => render(<DeviceRow device={{ ...base, ...device }} onSelect={() => {}} />);

afterEach(() => setLanguage("en"));

describe("DeviceRow trust band", () => {
  it("shows a neutral labelled chip with the number for a trusted device scoring 50", () => {
    const { container } = row({ is_authorized: 1, trust_score: 50 });
    const chip = screen.getByText("Needs attention");
    expect(chip.className).toContain("neutral");
    expect(chip.className).not.toMatch(/danger|warn/);
    expect(container.querySelector(".trust-number").textContent).toBe("50");
    expect(container.querySelector(".trust.danger")).toBeNull();
  });
  it("keeps the alarming tone for a device that still needs review", () => {
    row({ is_authorized: 0, trust_score: 40 });
    expect(screen.getByText("Needs attention").className).toContain("danger");
  });
  it("labels good and fair scores", () => {
    row({ is_authorized: 1, trust_score: 92 });
    expect(screen.getByText("Good").className).toContain("good");
    row({ id: 2, is_authorized: 1, trust_score: 70 });
    expect(screen.getByText("Fair").className).toContain("neutral");
  });
  it("uses trust.score when trust.factors is present", () => {
    const { container } = row({ is_authorized: 1, trust_score: 50, trust: { score: 88, factors: { "household authorized": 15 } } });
    expect(container.querySelector(".trust-number").textContent).toBe("88");
    expect(screen.getByText("Good")).toBeTruthy();
  });
  it("translates the band to Spanish", () => {
    setLanguage("es");
    row({ is_authorized: 1, trust_score: 70 });
    expect(screen.getByText("Aceptable")).toBeTruthy();
  });
});

describe("TrustBreakdown", () => {
  const texts = (container) => [...container.querySelectorAll("li")].map((li) => li.textContent);
  it("lists the starting point, the device's factors and a total that adds up", () => {
    const device = { ...base, is_authorized: 1, trust_score: 50, trust: { score: 80, factors: { "recognized manufacturer": 8, "recognized device type": 7, "household authorized": 15 } } };
    const { container } = render(<TrustBreakdown device={device} trust={{ reasons: ["ignored"] }} />);
    expect(texts(container)).toEqual(["Starting point50", "Recognized manufacturer+8", "Recognized device type+7", "Household authorized+15", "Trust score80 / 100"]);
  });
  it("uses the fetched factors when the device has none", () => {
    const { container } = render(<TrustBreakdown device={{ ...base, trust_score: 44 }} trust={{ score: 44, factors: { "blocked requests": -6 }, reasons: ["r"] }} />);
    expect(texts(container)).toEqual(["Starting point50", "Blocked requests−6", "Trust score44 / 100"]);
  });
  it("falls back to the existing reasons between the start and total rows", () => {
    const { container } = render(<TrustBreakdown device={{ ...base, trust_score: 65 }} trust={{ reasons: ["Known maker", "Approved by you"] }} />);
    expect(texts(container)).toEqual(["Starting point50", "Known maker", "Approved by you", "Trust score65 / 100"]);
  });
  it("notes the 0-100 limit when the factors overshoot", () => {
    const { container } = render(<TrustBreakdown device={{ ...base, trust_score: 0 }} trust={{ score: 0, factors: { "household blocked": -50, "threat-intel matches": -35 } }} />);
    expect(texts(container)).toContain("Scores stay between 0 and 100");
    expect(texts(container).at(-1)).toBe("Trust score0 / 100");
  });
  it("shows Calculating while loading and Spanish rows", () => {
    const { container, unmount } = render(<TrustBreakdown device={base} trust={null} loading />);
    expect(container.textContent).toBe("Calculating…");
    unmount();
    setLanguage("es");
    const es = render(<TrustBreakdown device={{ ...base, trust_score: 65 }} trust={{ score: 65, factors: { "household authorized": 15 } }} />);
    const rows = texts(es.container);
    expect(rows.slice(0, 2)).toEqual(["Punto de partida50", "Aprobado por el hogar+15"]);
    expect(rows[2]).toMatch(/confianza65 \/ 100$/);
  });
});
