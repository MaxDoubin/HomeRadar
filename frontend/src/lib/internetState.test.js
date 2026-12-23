import { afterEach, describe, expect, it } from "vitest";
import { internetOff, internetStateText, stateNeedsClock, stateOver } from "./internetState";
import { setLanguage } from "./i18n";

const NB = "\u00a0";
const NOW = Date.parse("2026-12-23T18:00:00Z");
// Written with the household's own offset, as a clock in the kitchen shows it.
const at = (clock, day = "2026-12-23") => `${day}T${clock}:00-08:00`;
const text = (state) => internetStateText(state, NOW);
afterEach(() => setLanguage("en"));

const STATES = [
  [{ code: "open" }, "Internet is on right now.", "El internet está activo ahora."],
  [{ code: "paused", until: at("16:30"), then: "open" }, `Internet is paused until 4:30${NB}PM.`, `El internet está en pausa hasta las 4:30${NB}p.m.`],
  [{ code: "paused", until: at("20:00"), then: "bedtime" }, `Internet is paused until 8:00${NB}PM, then it's bedtime.`, `El internet está en pausa hasta las 8:00${NB}p.m. y luego es hora de dormir.`],
  [{ code: "paused", until: null }, "Internet is paused until you resume it.", "El internet está en pausa hasta que lo reanudes."],
  [{ code: "bedtime", vars: { start: "20:30", end: "07:00" }, until: at("23:00") }, `Bedtime until 11:00${NB}PM.`, `Hora de dormir hasta las 11:00${NB}p.m.`],
  [{ code: "bedtime" }, "It's bedtime right now.", "Ahora es hora de dormir."],
  [{ code: "dinner", until: at("18:45") }, `Dinner time until 6:45${NB}PM.`, `Hora de cenar hasta las 6:45${NB}p.m.`],
  [{ code: "dinner", until: at("20:30"), then: "bedtime" }, `Dinner time until 8:30${NB}PM, then it's bedtime.`, `Hora de cenar hasta las 8:30${NB}p.m. y luego es hora de dormir.`],
  [{ code: "waiting" }, "Waiting for your approval, so websites don't open yet.", "Espera tu aprobación, así que los sitios web aún no se abren."],
  [{ code: "blocked" }, "Blocked, so websites don't open.", "El internet está bloqueado, así que los sitios web no se abren."],
  [{ code: "mixed", vars: { on: 1, off: 2 } }, "Internet is on for 1 of 3 devices right now.", "El internet está activo ahora en 1 de 3 dispositivos."],
  [{ code: "no_devices" }, "No devices yet, so there is nothing to turn on or off.", "Aún no hay dispositivos, así que no hay nada que encender ni apagar."],
  [{ code: "filter_off" }, "Protection is off, so pauses and bedtimes don't work right now.", "La protección está apagada, así que las pausas y las horas de dormir no funcionan ahora."],
];

describe("what this person's internet is doing right now", () => {
  it.each(STATES)("%j", (state, english, spanish) => {
    expect(text(state)).toBe(english);
    setLanguage("es");
    expect(text(state)).toBe(spanish);
  });

  it("names the day when it is not today", () => {
    expect(text({ code: "bedtime", until: at("07:00", "2026-12-25") })).toBe(`Bedtime until Friday, 7:00${NB}AM.`);
    setLanguage("es");
    expect(text({ code: "bedtime", until: at("07:00", "2026-12-25") })).toBe(`Hora de dormir hasta el viernes, 7:00${NB}a.m.`);
  });

  it("says \"hasta la 1:00\" in Spanish", () => {
    setLanguage("es");
    expect(text({ code: "bedtime", until: at("13:00") })).toBe(`Hora de dormir hasta la 1:00${NB}p.m.`);
  });

  // The appliance may write the end in UTC. The kitchen clock still decides, not this browser's.
  it.each([
    ["America/Los_Angeles", "2026-12-24T04:00:00+00:00", `8:00${NB}PM`],
    ["Asia/Kolkata", "2026-12-23T19:15:00Z", `12:45${NB}AM`],
    ["Europe/London", "2026-12-23T19:15:00+00:00", `7:15${NB}PM`],
  ])("shows a moment in UTC on the household's clock: %s", (zone, until, time) => {
    expect(text({ code: "paused", until, clock: { zone, offset: null } })).toBe(`Internet is paused until ${time}.`);
  });

  it("names the household's day, not this browser's", () => {
    // 1:00 AM on Saturday in Tokyo is still Friday in most of the world.
    expect(text({ code: "bedtime", until: "2026-12-25T16:00:00Z", clock: { zone: "Asia/Tokyo" } })).toBe(`Bedtime until Saturday, 1:00${NB}AM.`);
  });

  it("asks for the household's clock only when the stamp does not carry it", () => {
    expect(["2026-12-23T19:15:00Z", "2026-12-23T19:15:00+00:00"].every((until) => stateNeedsClock({ code: "paused", until }))).toBe(true);
    expect([at("20:00"), null, undefined, "soon"].some((until) => stateNeedsClock({ code: "paused", until }))).toBe(false);
    expect(stateNeedsClock({ code: "dinner", vars: { until: "2026-12-23T19:15:00Z" } })).toBe(true);
    expect(stateNeedsClock(undefined)).toBe(false);
  });

  it("says nothing about a state that has ended since the page was told", () => {
    const state = { code: "open", until: at("10:30"), then: "bedtime", readAt: NOW };
    expect(internetStateText(state, NOW)).toBe("Internet is on right now.");
    expect(internetStateText(state, NOW + 31 * 60_000)).toBe("");
    // An end that had passed on arrival only means that two clocks differ: then it is news.
    expect(stateOver({ ...state, readAt: NOW + 40 * 60_000 }, NOW + 41 * 60_000)).toBe(false);
    expect(stateOver({ code: "paused", until: null, readAt: NOW }, NOW + 1e9)).toBe(false);
  });

  it("shows a moment in UTC as this browser's time while the household's clock is not known", () => {
    const stamp = "2026-12-23T19:15:00Z";
    const here = new Date(stamp);
    const hour = here.getHours();
    expect(text({ code: "paused", until: stamp })).toBe(`Internet is paused until ${hour % 12 || 12}:${String(here.getMinutes()).padStart(2, "0")}${NB}${hour < 12 ? "AM" : "PM"}.`);
  });

  it("says nothing when the appliance sends no state, or one this page doesn't know", () => {
    for (const state of [undefined, null, {}, { code: "holiday" }, { code: "", vars: null }]) expect(text(state)).toBe("");
    expect(text({ code: "paused", until: "soon" })).toBe("Internet is paused until you resume it.");
    expect(text({ code: "mixed", vars: null })).toBe("");
  });

  it("knows which states mean the internet is off", () => {
    expect(["paused", "bedtime", "dinner", "waiting", "blocked"].every((code) => internetOff({ code }))).toBe(true);
    expect(["open", "mixed", "no_devices", "filter_off"].some((code) => internetOff({ code }))).toBe(false);
    expect(internetOff(undefined)).toBe(false);
  });
});
