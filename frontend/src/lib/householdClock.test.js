import { afterEach, describe, expect, it, vi } from "vitest";
import { readClock, wallTime, weekdayOf } from "./householdClock";

const UTC = "2026-12-24T04:00:00+00:00";
afterEach(() => vi.restoreAllMocks());
const browserOffset = (minutes) => vi.spyOn(Date.prototype, "getTimezoneOffset").mockReturnValue(-minutes);

describe("the household's clock", () => {
  it("is the named time zone, summer time included", () => {
    const clock = readClock({ timezone: "America/Los_Angeles", timezone_source: "household", now: "2026-12-23T10:00:00-08:00" });
    expect(clock).toEqual({ zone: "America/Los_Angeles", offset: -480 });
    expect(wallTime(UTC, clock)).toBe("2026-12-23T20:00");
    expect(wallTime("2026-07-24T04:00:00Z", clock)).toBe("2026-07-23T21:00");
    expect(wallTime("2026-12-24T08:00:00Z", clock)).toBe("2026-12-24T00:00"); // midnight is 00, never 24
  });

  it("is an offset when only the short name of a system clock is known", () => {
    const clock = readClock({ timezone: "CST", timezone_source: "system", now: "2026-12-23T12:00:00-06:00" });
    expect(clock).toEqual({ zone: "", offset: -360 });
    browserOffset(60);
    expect(wallTime(UTC, clock)).toBe("2026-12-23T22:00");
  });

  it("leaves summer time to this browser when both have the same clock", () => {
    const date = new Date(UTC);
    const here = [date.getFullYear(), date.getMonth() + 1, date.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
    expect(wallTime(UTC, { zone: "", offset: -new Date().getTimezoneOffset() })).toBe(`${here}T${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`);
  });

  it("reads a stamp with the household's own offset as written", () => {
    expect(wallTime("2026-12-23T20:00:00-08:00", { zone: "Asia/Tokyo" })).toBe("2026-12-23T20:00");
  });

  it("is not known when the answer makes no sense", () => {
    for (const answer of [null, undefined, {}, { timezone: "Not/AZone", now: "soon" }]) expect(readClock(answer)).toBeNull();
    expect(wallTime("soon", null)).toBe("");
    expect(wallTime(null, null)).toBe("");
  });

  it("names the day of the date it is given, whatever zone this browser is in", () => {
    expect(weekdayOf("2026-12-25T00:10", "en-US")).toBe("Friday");
    expect(weekdayOf("2026-12-25T23:50", "es-US")).toBe("viernes");
  });
});
