import { afterEach, describe, expect, it } from "vitest";
import { setLanguage } from "./i18n";
import { identificationLabel, signedPoints, trustBand, trustFactors, trustRank, trustScore, trustStatus } from "./status";

afterEach(() => setLanguage("en"));

// The shape the backend stores and sends with every device (backend/monitor/trust_scoring.py).
const base = { label: "Starting point", points: 100, kind: "base", detail: "Every device starts at full health; points come off only for specific, fixable problems.", action: null };
const malware = { label: "Blocked from known malware sites 2 times", points: -6, kind: "deduction", detail: "In the last 24 hours this device tried to reach known malicious sites 2 times; Home Radar stopped each attempt.", action: "Check what is running on this device and scan it for malware." };
const device = (trust, extra = {}) => ({ trust_score: trust.score, trust: { factors: [base], identification: { label: "partly identified", confidence: 0.62 }, ...trust }, ...extra });

describe("trustScore and trustStatus", () => {
  it("reads the stored trust object, then the bare column", () => {
    expect(trustScore(device({ score: 94, status: "trusted" }))).toBe(94);
    expect(trustScore({ trust_score: 72 })).toBe(72);
    expect(trustScore({ trust_score: 0 })).toBe(0);
    expect(trustScore({ trust_score: null })).toBeNull();
    expect(trustScore({})).toBeNull();
  });
  it("uses the backend's status and falls back to the family's decision", () => {
    expect(trustStatus(device({ score: 90, status: "needs_attention" }, { is_authorized: 1 }))).toBe("needs_attention");
    expect(trustStatus({ is_authorized: 1 })).toBe("trusted");
    expect(trustStatus({ is_authorized: 2 })).toBe("blocked");
    expect(trustStatus({ is_authorized: 0 })).toBe("unreviewed");
  });
});

describe("trustBand", () => {
  it("never calls an unapproved device good, however clean its score", () => {
    const band = trustBand(device({ score: 100, status: "unreviewed" }, { is_authorized: 0 }));
    expect(band).toMatchObject({ key: "unproven", tone: "neutral", label: "No problems seen", score: 100, showScore: false });
    expect(trustBand(device({ score: 100, status: "blocked" }, { is_authorized: 2 }))).toMatchObject({ key: "unproven", showScore: false });
  });
  it("labels the bands of an approved device", () => {
    expect(trustBand(device({ score: 97, status: "trusted" }))).toMatchObject({ key: "good", label: "Good", tone: "good", showScore: true });
    expect(trustBand(device({ score: 70, status: "trusted" }))).toMatchObject({ key: "fair", label: "Fair", tone: "warn" });
    expect(trustBand(device({ score: 50, status: "trusted" }))).toMatchObject({ key: "attention", label: "Needs attention", tone: "danger" });
  });
  it("flags open alerts even when the number is still high", () => {
    expect(trustBand(device({ score: 90, status: "needs_attention" }))).toMatchObject({ key: "attention", tone: "warn", showScore: true });
  });
  it("shows the number once an unapproved device has lost points", () => {
    expect(trustBand(device({ score: 75, status: "unreviewed" }))).toMatchObject({ key: "fair", showScore: true });
    expect(trustBand(device({ score: 97, status: "unreviewed" }))).toMatchObject({ key: "unproven", tone: "neutral", label: "Minor issues", showScore: true });
  });
  it("works from the bare columns of an older payload and handles a missing score", () => {
    expect(trustBand({ trust_score: 90, is_authorized: 1 })).toMatchObject({ key: "good", score: 90 });
    expect(trustBand({ trust_score: 100, is_authorized: 0 })).toMatchObject({ key: "unproven", showScore: false });
    expect(trustBand({ is_authorized: 1 })).toMatchObject({ key: "unknown", tone: "neutral", score: null, showScore: false });
  });
  it("sorts problems first, then unapproved devices, then healthy trusted ones", () => {
    const list = [
      { id: "good", ...device({ score: 100, status: "trusted" }) },
      { id: "new", ...device({ score: 100, status: "unreviewed" }) },
      { id: "alert", ...device({ score: 90, status: "needs_attention" }) },
      { id: "fair", ...device({ score: 70, status: "trusted" }) },
      { id: "bad", ...device({ score: 40, status: "trusted" }) },
    ];
    expect(list.sort((a, b) => trustRank(a) - trustRank(b)).map((d) => d.id)).toEqual(["bad", "alert", "fair", "new", "good"]);
  });
  it("is translated", () => {
    setLanguage("es");
    expect(trustBand(device({ score: 100, status: "unreviewed" })).label).toBe("Sin problemas a la vista");
    expect(trustBand(device({ score: 40, status: "trusted" })).label).toBe("Necesita atención");
  });
});

describe("trustFactors", () => {
  it("returns the stored factors, starting point first, and they add up to the score", () => {
    const factors = trustFactors(device({ score: 94, status: "trusted", factors: [base, malware] }));
    expect(factors.map((f) => [f.label, f.points, f.kind])).toEqual([["Starting point", 100, "base"], ["Blocked from known malware sites 2 times", -6, "deduction"]]);
    expect(factors.reduce((sum, f) => sum + f.points, 0)).toBe(94);
    expect(factors[1].action).toBe("Check what is running on this device and scan it for malware.");
    expect(factors[0].action).toBe("");
  });
  it("accepts the trust object itself and the /trust response", () => {
    expect(trustFactors({ score: 100, status: "trusted", factors: [base] })).toHaveLength(1);
    expect(trustFactors({ score: 94, factor_list: [base, malware] })).toHaveLength(2);
  });
  it("returns null when there is no usable breakdown", () => {
    expect(trustFactors({ reasons: ["x"] })).toBeNull();
    expect(trustFactors({ trust: { factors: [] } })).toBeNull();
    expect(trustFactors({ trust: { factors: [{ label: "", points: 3 }, { label: "x", points: "many" }] } })).toBeNull();
    expect(trustFactors(undefined)).toBeNull();
  });
  it("formats signed points", () => {
    expect(signedPoints(8)).toBe("+8");
    expect(signedPoints(-50)).toBe("−50");
    expect(signedPoints(0)).toBe("0");
  });
});

describe("identificationLabel", () => {
  it("uses the backend's label with the confidence", () => {
    expect(identificationLabel(device({ score: 100 }))).toBe("Partly identified (62% confident)");
    expect(identificationLabel({ trust: { identification: { label: "unidentified", confidence: 0 } } })).toBe("Not identified yet");
    expect(identificationLabel({ fingerprint_confidence: 0.5 })).toBe("50% confident");
    setLanguage("es");
    expect(identificationLabel(device({ score: 100 }))).toBe("Identificado en parte (62% de certeza)");
  });
});
