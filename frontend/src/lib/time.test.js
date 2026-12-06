import { describe, expect, it } from "vitest";
import { parseTimestamp, timeAgo } from "./time";

const NOW = Date.parse("2026-06-15T12:00:00Z");
const ago = (seconds) => new Date(NOW - seconds * 1000).toISOString();

describe("timeAgo", () => {
  it("handles missing values", () => {
    expect(timeAgo(null, NOW)).toBe("never");
    expect(timeAgo(undefined, NOW)).toBe("never");
    expect(timeAgo("", NOW)).toBe("never");
  });

  it("returns a safe fallback for invalid dates", () => {
    expect(timeAgo("not a date", NOW)).toBe("unknown");
    expect(timeAgo("2026-13-45", NOW)).toBe("unknown");
    expect(timeAgo({}, NOW)).toBe("unknown");
  });

  it("formats recent past times", () => {
    expect(timeAgo(ago(10), NOW)).toBe("just now");
    expect(timeAgo(ago(120), NOW)).toBe("2m ago");
    expect(timeAgo(ago(3 * 3600), NOW)).toBe("3h ago");
    expect(timeAgo(ago(2 * 86400), NOW)).toBe("2d ago");
  });

  it("shows a date after a week", () => {
    expect(timeAgo(ago(30 * 86400), NOW)).not.toMatch(/ago|NaN/);
  });

  it("treats small clock skew as just now", () => {
    expect(timeAgo(new Date(NOW + 60 * 1000).toISOString(), NOW)).toBe("just now");
  });

  it("does not pretend a far-future time just happened", () => {
    expect(timeAgo(new Date(NOW + 3 * 3600 * 1000).toISOString(), NOW)).toBe("in 3h");
    expect(timeAgo(new Date(NOW + 30 * 60 * 1000).toISOString(), NOW)).toBe("in 30m");
  });

  it("reads zone-less SQLite timestamps as UTC", () => {
    expect(timeAgo("2026-06-15 11:00:00", NOW)).toBe("1h ago");
    expect(parseTimestamp("2026-06-15 11:00:00").toISOString()).toBe("2026-06-15T11:00:00.000Z");
  });
});
