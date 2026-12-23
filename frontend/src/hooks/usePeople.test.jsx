import React from "react";
import { act, cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { Family } from "../pages/Family";
import { LOOK_AGAIN_MS } from "./usePeople";

// The Family page left open on a tablet: what it says about "right now" has to stay true.
const NOW = new Date("2026-12-23T20:00:00Z");
const leo = { id: 7, name: "Leo", role: "kid", device_ids: [1], schedule: {}, paused: false };
const bedtimeClock = { timezone: "America/Los_Angeles", timezone_source: "household", now: "2026-12-23T12:00:00-08:00", devices: [] };
let answers;
beforeEach(() => {
  vi.useFakeTimers({ now: NOW });
  answers = { "/people": [leo], "/devices": [{ id: 1, display_name: "Tablet" }], "/bedtime": bedtimeClock };
  api.mockReset();
  api.mockImplementation(async (path) => { if (!(path in answers) || answers[path] instanceof Error) throw answers[path] || new Error("no"); return structuredClone(answers[path]); });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

const says = (state, more) => { answers["/people"] = [{ ...leo, ...more, internet_state: { vars: {}, until: null, then: null, ...state } }]; };
const pass = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const open = async () => { const page = render(<Family onNavigate={() => {}} />); await pass(0); return page; };
// As in the app: every snapshot, a few seconds apart, draws the page again.
const passInApp = async (ms, { rerender }) => { for (let gone = 0; gone < ms; gone += 3000) { rerender(<Family onNavigate={() => {}} />); await pass(3000); } };
const card = () => screen.getByRole("listitem", { name: "Leo" });
const line = () => card().querySelector(".family-now")?.textContent.replace(/\u00a0/g, " ") ?? null;
const asked = (path) => api.mock.calls.filter(([one]) => one === path).length;
const comeBack = async () => { await act(async () => { document.dispatchEvent(new Event("visibilitychange")); await vi.advanceTimersByTimeAsync(0); }); };

describe("what a card says right now", () => {
  it("shows the end of a pause on the household's clock, however the appliance writes it", async () => {
    const pause = { paused: true, paused_until: "2026-12-23T20:00:00-08:00" };
    says({ code: "paused", until: "2026-12-24T04:00:00+00:00", then: "open" }, pause);
    await open();
    expect(line()).toBe("Internet is paused until 8:00 PM.");
    cleanup();
    says({ code: "paused", until: "2026-12-23T20:00:00-08:00", then: "open" }, pause);
    api.mockClear();
    await open();
    expect(line()).toBe("Internet is paused until 8:00 PM.");
    expect(asked("/bedtime")).toBe(0); // the stamp said it all
  });

  it("asks again the moment a state ends", async () => {
    says({ code: "open", until: "2026-12-23T20:00:30Z", then: "bedtime" });
    await open();
    expect(line()).toBe("Internet is on right now.");
    says({ code: "bedtime", until: "2026-12-24T14:00:00Z", then: "open" });
    await pass(31_000);
    expect(line()).toBe("Bedtime until 6:00 AM.");
    expect(asked("/bedtime")).toBe(1);
  });

  it("says nothing about a state that ended when the appliance doesn't answer, and keeps asking", async () => {
    says({ code: "open", until: "2026-12-23T20:00:30Z", then: "bedtime" });
    await open();
    answers["/people"] = new Error("away");
    await pass(31_000);
    expect(line()).toBeNull();
    expect(card()).toBeInTheDocument();
    expect(screen.queryByText("Couldn't load your family")).toBeNull();
    const before = asked("/people");
    says({ code: "bedtime" });
    await pass(LOOK_AGAIN_MS);
    expect(asked("/people")).toBe(before + 1); // once a minute, not every second
    expect(line()).toBe("It's bedtime right now.");
  });

  it("shows no old pause either once it has ended", async () => {
    says({ code: "paused", until: "2026-12-23T20:00:30Z", then: "open" }, { paused: true, paused_until: "2026-12-23T12:00:30-08:00" });
    await open();
    answers["/people"] = new Error("away");
    await pass(31_000);
    expect(within(card()).queryByRole("status")).toBeNull();
  });

  it("looks again when somebody comes back to the page, and once a minute meanwhile", async () => {
    says({ code: "open" });
    await open();
    says({ code: "paused" }, { paused: true, paused_indefinitely: true }); // from another phone
    await pass(LOOK_AGAIN_MS);
    expect(line()).toBe("Internet is paused until you resume it.");
    says({ code: "open" });
    await comeBack();
    expect(line()).toBe("Internet is on right now.");
  });

  it("looks once a minute in the app too, where every snapshot draws the page again", async () => {
    says({ code: "open" });
    const page = await open();
    says({ code: "paused" }, { paused: true, paused_indefinitely: true }); // from another phone
    await passInApp(LOOK_AGAIN_MS + 3000, page);
    expect(line()).toBe("Internet is paused until you resume it.");
    expect(asked("/people")).toBe(2);
    await passInApp(3 * LOOK_AGAIN_MS, page);
    expect(asked("/people")).toBe(5); // and not with every snapshot
  });

  it("recovers in the app when the one look at the end of a state fails", async () => {
    says({ code: "open", until: "2026-12-23T20:00:30Z", then: "bedtime" });
    const page = await open();
    answers["/people"] = new Error("away");
    await passInApp(33_000, page);
    expect(line()).toBeNull();
    says({ code: "bedtime" });
    await passInApp(LOOK_AGAIN_MS + 3000, page);
    expect(line()).toBe("It's bedtime right now.");
  });

  it("asks nothing while nobody can see the page", async () => {
    says({ code: "open" });
    await open();
    const hidden = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    const before = asked("/people");
    await pass(10 * LOOK_AGAIN_MS);
    expect(asked("/people")).toBe(before);
    hidden.mockReturnValue("visible");
    await comeBack();
    expect(asked("/people")).toBe(before + 1);
  });

  it("does not let an answer from before a pause undo it on the page", async () => {
    says({ code: "open" });
    await open();
    let late;
    api.mockImplementation((path, options) => {
      if (path === "/people") return new Promise((done) => { late = () => done([{ ...leo, internet_state: { code: "open" } }]); });
      if (options?.method === "POST") return Promise.resolve({ ...leo, paused: true, paused_indefinitely: true, internet_state: { code: "paused" } });
      return Promise.resolve([]);
    });
    await comeBack(); // the slow look starts
    await act(async () => { within(card()).getByRole("button", { name: "Pause internet" }).click(); });
    await act(async () => { within(card()).getByRole("button", { name: "Until I resume" }).click(); });
    expect(line()).toBe("Internet is paused until you resume it.");
    await act(async () => { late(); });
    expect(line()).toBe("Internet is paused until you resume it.");
  });

  it("leaves an older appliance in peace: no clock, and no question every minute", async () => {
    await open();
    await pass(5 * LOOK_AGAIN_MS);
    expect(asked("/people")).toBe(1);
    expect(asked("/bedtime")).toBe(0);
    expect(line()).toBeNull();
  });
});
