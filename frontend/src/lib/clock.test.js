import { afterEach, describe, expect, it, vi } from "vitest";
import { bedtimeNights, bedtimeNow, bedtimeSentence } from "./bedtime";
import { clockRange, clockTime, dateTimeLabel, endSentence, formatNumber, hourLabel, localeFor } from "./clock";
import { setLanguage } from "./i18n";

const NB = "\u00a0";
afterEach(() => { setLanguage("en"); vi.unstubAllGlobals(); });

describe("one way to write a time", () => {
  it("reads the same from a clock string, one with seconds, and a Date", () => {
    for (const value of ["20:30", "20:30:00", new Date(2026, 0, 5, 20, 30)]) expect(clockTime(value)).toBe(`8:30${NB}PM`);
    expect(clockTime("00:05")).toBe(`12:05${NB}AM`);
    for (const value of ["", null, undefined, "24:00", "9:75", "soon", new Date("nope")]) expect(clockTime(value)).toBe("");
  });

  it("follows the language of the page", () => {
    setLanguage("es");
    expect(clockTime("20:30")).toBe(`8:30${NB}p.m.`);
    expect(clockRange("20:30", "07:00")).toBe(`de 8:30${NB}p.m. a 7:00${NB}a.m.`);
    expect(hourLabel(21)).toBe(`9${NB}p.m.`);
    expect(dateTimeLabel(new Date(2026, 11, 22, 20, 30))).toMatch(/22 dic 2026, 8:30\s?p\.m\.$/);
    expect(formatNumber(12345)).toBe("12,345");
  });

  it("ends a sentence with one full stop, also after \"a.m.\"", () => {
    expect(endSentence(`Every night, ${clockRange("20:30", "07:00")}.`)).toMatch(/7:00\sAM\.$/);
    setLanguage("es");
    expect(endSentence(`Todas las noches, ${clockRange("20:30", "07:00")}.`)).toMatch(/7:00\sa\.m\.$/);
    expect(endSentence("Sin punto")).toBe("Sin punto.");
  });

  it("does not switch to a 24-hour clock or another language with the browser", () => {
    vi.stubGlobal("navigator", { language: "de-DE" });
    expect(localeFor()).toBe("en-US");
    expect(clockTime("20:30")).toBe(`8:30${NB}PM`);
    vi.stubGlobal("navigator", { language: "en-GB" });
    expect(localeFor()).toBe("en-GB");
    expect(clockTime("20:30")).toBe(`8:30${NB}PM`);
  });
});

describe("bedtimes in words", () => {
  const every = [{ when: "every", start: "20:30", end: "07:00" }];
  const weekly = [{ when: "school", start: "20:30", end: "07:00" }, { when: "weekend", start: "21:30", end: "08:00" }];
  const plain = (text) => text.replace(/\u00a0/g, " ");

  it("only says every night when it is every night", () => {
    expect(bedtimeNights({ nights: every }).map(plain)).toEqual(["Every night, 8:30 PM to 7:00 AM"]);
    expect(bedtimeNights({ nights: weekly }).map(plain)).toEqual(["School nights, 8:30 PM to 7:00 AM", "Weekends, 9:30 PM to 8:00 AM"]);
    expect(plain(bedtimeSentence({ name: "Mia's tablet", nights: weekly, schedule_valid: true })))
      .toBe("Bedtime for Mia's tablet: 8:30 PM to 7:00 AM on school nights, 9:30 PM to 8:00 AM on weekends.");
  });

  it("says what is happening now, in the reader's language", () => {
    const base = { device_id: 4, name: "Tablet", block_start: "20:30", block_end: "07:00", nights: every, schedule_valid: true, internet_enabled: true };
    expect(bedtimeNow({ ...base, active_now: false, summary: "Bedtime starts at 8:30 PM" })).toBe("");
    expect(plain(bedtimeNow({ ...base, active_now: true, next_change_at: "2026-01-06T07:00:00-05:00" }))).toBe("Bedtime until 7:00 AM");
    expect(plain(bedtimeNow({ ...base, active_now: true, summary: "Internet paused", paused_until: "2026-01-05T16:15:00-05:00" }))).toBe("Internet paused until 4:15 PM");
    // Paused with no end, on a device that also has a bedtime: not "bedtime until 7".
    expect(bedtimeNow({ ...base, active_now: true, summary: "Internet paused", next_change_at: null })).toBe("Internet paused until you resume");
    // Switched off by hand: its person's 15-minute pause runs out, but it stays off.
    const switchedOff = { ...base, internet_enabled: false, active_now: true, summary: "Internet paused", paused_until: "2026-01-05T16:15:00-05:00" };
    expect(bedtimeNow(switchedOff)).toBe("Internet paused until you resume");
    expect(plain(bedtimeSentence(switchedOff))).toBe("Tablet: Internet paused until you resume.");
    expect(bedtimeNow({ ...base, schedule_valid: false, block_end: "20:30" })).toMatch(/starts and ends at the same time/);
    expect(bedtimeNow({ ...base, schedule_valid: false, block_end: "99:99" })).toMatch(/check its times/);
    setLanguage("es");
    expect(plain(bedtimeNow({ ...base, active_now: true, next_change_at: "2026-01-06T07:00:00-05:00" }))).toBe("Hora de dormir hasta las 7:00 a.m.");
    // One o'clock is singular in Spanish.
    expect(plain(bedtimeNow({ ...base, active_now: true, next_change_at: "2026-01-06T01:30:00-05:00" }))).toBe("Hora de dormir hasta la 1:30 a.m.");
    expect(plain(bedtimeNow({ ...base, active_now: true, summary: "Internet paused", paused_until: "2026-01-05T13:15:00-05:00" }))).toBe("Internet en pausa hasta la 1:15 p.m.");
    expect(bedtimeSentence({ ...base, internet_enabled: false, active_now: true, nights: [] })).toBe("Tablet: Internet en pausa hasta que lo reanudes.");
  });
});
