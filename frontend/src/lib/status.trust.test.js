import { describe, expect, it } from "vitest";
import { signedPoints, trustBand, trustFactors, trustScore } from "./status";

describe("trustScore", () => {
  it("uses trust.score when the payload carries trust.factors", () => {
    expect(trustScore({ trust_score: 50, trust: { score: 88, factors: { "household authorized": 15 } } })).toBe(88);
  });
  it("falls back to trust_score without factors", () => {
    expect(trustScore({ trust_score: 50, trust: { score: 88 } })).toBe(50);
    expect(trustScore({ trust_score: 72 })).toBe(72);
    expect(trustScore({})).toBeNull();
  });
});

describe("trustBand", () => {
  it("labels the bands", () => {
    expect(trustBand({ trust_score: 90, is_authorized: 0 })).toMatchObject({ key: "good", label: "Good", tone: "good", score: 90 });
    expect(trustBand({ trust_score: 70, is_authorized: 0 })).toMatchObject({ key: "fair", label: "Fair", tone: "warn" });
    expect(trustBand({ trust_score: 50, is_authorized: 0 })).toMatchObject({ key: "attention", label: "Needs attention", tone: "danger" });
  });
  it("is never red or amber for a trusted device", () => {
    for (const score of [0, 10, 50, 64, 65, 84]) {
      expect(trustBand({ trust_score: score, is_authorized: 1 }).tone).toBe("neutral");
    }
    expect(trustBand({ trust_score: 95, is_authorized: 1 }).tone).toBe("good");
  });
  it("handles a missing score", () => {
    expect(trustBand({ is_authorized: 1 })).toMatchObject({ key: "unknown", tone: "neutral", score: null });
  });
});

describe("trustFactors", () => {
  it("normalises the backend's name-to-points map", () => {
    expect(trustFactors({ factors: { "household authorized": 15, "blocked requests": -6 } })).toEqual([
      { label: "Household authorized", points: 15 },
      { label: "Blocked requests", points: -6 },
    ]);
  });
  it("accepts a list and returns null when absent", () => {
    expect(trustFactors({ factors: [{ label: "strong fingerprint", points: 5 }] })).toEqual([{ label: "Strong fingerprint", points: 5 }]);
    expect(trustFactors({ reasons: ["x"] })).toBeNull();
    expect(trustFactors(undefined)).toBeNull();
  });
  it("formats signed points", () => {
    expect(signedPoints(8)).toBe("+8");
    expect(signedPoints(-50)).toBe("−50");
    expect(signedPoints(0)).toBe("0");
  });
});
