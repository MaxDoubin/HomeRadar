import { afterEach, describe, expect, it, vi } from "vitest";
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
