import { readFileSync } from "node:fs";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api", () => ({ api: vi.fn() }));
import { api } from "../api";
import { atTime } from "../lib/bedtime";
import { clockTime } from "../lib/clock";
import { setLanguage, t } from "../lib/i18n";
import { DecisionSteps, FEATURES } from "./DecisionSteps";
import { WebsiteCheck } from "./WebsiteCheck";

const step = (stage, outcome = "passed", code = null, vars = {}) => ({ stage, outcome, code, vars });
const EVENING = step("bedtime", "passed", "bedtime_later", { start: "20:30", end: "07:00", soon: true });
const before = (...names) => names.map((name) => step(name));
const ads = {
  domain: "doubleclick.net", device_id: 3, blocked: true, category: "ads_trackers", overridable: true, needs_confirm: false,
  allowed_by: null, blocked_on: [], open_on: [], protection_on: true, explanation: null,
  steps: [...before("wifi_calling", "blocked", "waiting", "help", "paused", "allowed", "own_blocks"), EVENING,
    ...before("private_dns", "danger_list"), step("lists", "decided", "list", { category: "ads_trackers" })],
};
const atTen = { ...ads, at: "22:00", steps: [...before("wifi_calling", "blocked", "waiting", "help", "paused", "allowed", "own_blocks"), step("bedtime", "decided", "bedtime", { start: "20:30", end: "07:00" })] };
const said = (steps, over = {}) => ({ ...ads, blocked: false, steps, ...over });
const plain = (node) => node.textContent.replace(/\u00a0/g, " ");
const lines = () => screen.getAllByRole("listitem").map(plain);
const open = () => userEvent.click(screen.getByText(/^(Show how this was decided|Mostrar cómo se decidió)$/));

beforeEach(() => { api.mockReset(); });
afterEach(() => setLanguage("en"));

describe("Show how this was decided", () => {
  it("is one closed line that opens the questions in the order they were asked", async () => {
    render(<DecisionSteps result={ads} />);
    expect(screen.getByRole("group")).not.toHaveAttribute("open");
    await open();
    expect(screen.getByRole("group")).toHaveAttribute("open");
    expect(lines()).toEqual([
      "Is this device blocked? No",
      "Is this device waiting for your approval? No",
      "Is it help that always opens, such as a crisis line? No",
      "Is its internet paused? No",
      "Did you allow this website? No",
      "Is it on the blocked websites list of this device? No",
      "Is it bedtime? No, bedtime starts at 8:30 PM",
      "Is it a way to get around Home Radar? No",
      "Is it on the list of dangerous websites? No",
      "Is it on the list of ads and trackers? Yes, so it stops hereThis settled it",
    ]);
    expect(screen.getByText("The answer: doubleclick.net would be blocked.")).toBeInTheDocument();
    expect(screen.getByText("What Home Radar can never see: the page itself, what you type, or anyone's messages.")).toBeInTheDocument();
    expect(screen.queryByText(/simulated household/)).toBeNull();
  });

  it("asks the same question for another time of the day, and goes back", async () => {
    let answer;
    api.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
    render(<DecisionSteps result={ads} />);
    await open();
    expect(screen.getByRole("button", { name: "Check this time" })).toBeDisabled();
    const box = screen.getByLabelText("What about at another time?");
    await userEvent.type(box, "22:00");
    await userEvent.click(screen.getByRole("button", { name: "Check this time" }));
    expect(screen.getByRole("button", { name: "Checking…" })).toBeDisabled();
    expect(api).toHaveBeenCalledWith("/dns/check?domain=doubleclick.net&device_id=3&trace=1&at=22%3A00");
    answer(atTen);
    await waitFor(() => expect(plain(screen.getByRole("status"))).toBe("At 10:00 PM, doubleclick.net would be blocked."));
    expect(lines().at(-1)).toBe("Is it bedtime? Yes, until 7:00 AM, so it stops hereThis settled it");
    await userEvent.click(screen.getByRole("button", { name: "Back to right now" }));
    expect(lines()).toHaveLength(10);
    expect(box).toHaveFocus();
  });

  it("says so when there is no answer for that time, and keeps the steps", async () => {
    api.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<DecisionSteps result={ads} />);
    await open();
    await userEvent.type(screen.getByLabelText("What about at another time?"), "22:00{Enter}");
    expect(await screen.findByText(/^Can't reach Home Radar/)).toBeInTheDocument();
    expect(lines()).toHaveLength(10);
    expect(screen.getByRole("button", { name: "Check this time" })).toBeEnabled();
  });

  it("drops the other time when the page has a new answer", async () => {
    api.mockResolvedValue(atTen);
    const { rerender } = render(<DecisionSteps result={ads} />);
    await open();
    await userEvent.type(screen.getByLabelText("What about at another time?"), "22:00{Enter}");
    await screen.findByRole("button", { name: "Back to right now" });
    rerender(<DecisionSteps result={{ ...ads, domain: "other.example" }} />);
    expect(screen.getByText("The answer: other.example would be blocked.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Back to right now" })).toBeNull();
  });

  it("is not there with an older Home Radar, which sends no steps", async () => {
    const { steps: _steps, ...old } = ads;
    api.mockResolvedValue(old);
    render(<WebsiteCheck deviceId={3} initialDomain="doubleclick.net" autoCheck />);
    await screen.findByText("would be blocked");
    expect(screen.queryByText("Show how this was decided")).toBeNull();
  });

  it("leaves out what only one device can have when the answer is for any device", async () => {
    render(<DecisionSteps result={said(before("wifi_calling", "blocked", "waiting", "help", "paused", "allowed", "own_blocks", "bedtime", "private_dns", "danger_list", "lists", "safe_search"), { device_id: null })} />);
    await open();
    expect(lines()).toEqual([
      "Is it help that always opens, such as a crisis line? No",
      "Did you allow this website? No",
      "Is it a way to get around Home Radar? No",
      "Is it on the list of dangerous websites? No",
      "Is it on another block list you use? No",
    ]);
    expect(plain(screen.getByRole("status"))).toBe("The answer: doubleclick.net would open. None of the rules stops it.");
    expect(screen.queryByLabelText("What about at another time?")).toBeNull();
    expect(screen.getByText(/^One device can also have a pause, a bedtime/)).toBeInTheDocument();
  });

  it("says in a demo whose rules these are", async () => {
    render(<DecisionSteps result={ads} simulated />);
    await open();
    expect(screen.getByText(/The rules are those of the simulated household/)).toBeInTheDocument();
  });

  it.each([
    [step("wifi_calling", "decided", "always_open"), false, "Is it needed for calls over Wi-Fi? Yes, so it always opens"],
    [step("blocked", "decided", "blocked"), true, "Is this device blocked? Yes, so it stops here"],
    [step("help", "decided", "always_open"), false, "Is it help that always opens, such as a crisis line? Yes, so it always opens"],
    [step("help", "passed", "always_open"), true, "Is it help that always opens, such as a crisis line? Yes"],
    [step("paused", "decided", "paused", { until: "2026-03-11T19:30:00-07:00" }), true, "Is its internet paused? Yes, until 7:30 PM, so it stops here"],
    [step("paused", "decided", "paused", { until: null }), true, "Is its internet paused? Yes, so it stops here"],
    [step("paused", "passed", "paused", { until: null }), false, "Is its internet paused? Yes"],
    [step("allowed", "decided", "allowed", { for: "device", until: "2026-03-11T19:30:00-07:00" }), false, "Did you allow this website? Yes, for this device, so it opens", "Allowed until Mar 11, 2026, 7:30 PM"],
    [step("allowed", "decided", "allowed", { for: "home", until: null }), false, "Did you allow this website? Yes, for the whole home, so it opens"],
    [step("allowed", "passed", "allowed", { for: "home", until: null }), true, "Did you allow this website? Yes, for the whole home"],
    [step("bedtime", "skipped"), false, "Is it bedtime? Doesn't matter, because you allowed it"],
    [step("bedtime", "passed", "no_bedtime"), false, "Is it bedtime? No, this device has no bedtime"],
    [step("bedtime", "passed", "bedtime_later", { start: "20:30", end: "07:00", soon: false }), false, "Is it bedtime? No, and none starts in the next 24 hours"],
    [step("bedtime", "passed", "bedtime", { start: "20:30", end: "07:00" }), false, "Is it bedtime? Yes"],
    [step("private_dns", "decided", "private_dns"), true, "Is it a way to get around Home Radar? Yes, so it stops here"],
    [step("danger_list", "decided", "list", { category: "threat" }), true, "Is it on the list of dangerous websites? Yes, so it stops here"],
    [step("danger_list", "skipped"), false, "Is it on the list of dangerous websites? Yes, but you allowed it after a warning"],
    [step("lists", "skipped", "list", { category: "social" }), false, "Is it on the list of social media? Yes, but you allowed it"],
    [step("lists", "decided", "list", { category: "someday" }), true, "Is it on another block list you use? Yes, so it stops here"],
    [step("safe_search", "decided", "safe_search", { provider: "youtube" }), false, "Does Home Radar make it safer? Yes, it opens in YouTube Restricted Mode"],
    [step("safe_search", "decided", "safe_search", { provider: "google" }), false, "Does Home Radar make it safer? Yes, it opens with safe search on"],
    [step("redirect", "decided", "list", { category: "threat", domain: "bad.example" }), true, "Does it send visitors on to a blocked address? Yes, to bad.example, so it stops here"],
    [step("wifi_test", "decided", "wifi_test"), false, "Does a phone use it to test your Wi-Fi? Yes, so it opens"],
    [step("a_later_feature", "decided", "dinner"), true, "Does another rule of your household decide it? Yes, so it stops here"],
    [step("a_later_feature"), false, "Does another rule of your household decide it? No"],
  ])("has words for %j", async (one, blocked, line, note = "") => {
    const { unmount } = render(<DecisionSteps result={said([one], { blocked })} />);
    await open();
    expect(lines()).toEqual([`${line}${one.outcome === "decided" ? "This settled it" : ""}${note}`]);
    unmount();
    setLanguage("es");
    render(<DecisionSteps result={said([one], { blocked })} />);
    await open();
    expect(lines()[0]).toMatch(/^¿.*\? (Sí|No)/);
  });

  it("takes the words of a feature, as docs/ADDING_A_FEATURE.md shows it", async () => {
    const page = readFileSync("../docs/ADDING_A_FEATURE.md", "utf8");
    const code = page.match(/^```js\n([^]*?)^```$/m)[1].replace(/^import .*$/gm, "").replace("export default", "return");
    FEATURES.dinner = new Function("t", "atTime", "clockTime", code)(t, atTime, clockTime);
    try {
      render(<DecisionSteps result={said([step("dinner"), step("dinner", "decided", "dinner", { ends: "19:00" })], { blocked: true })} />);
      await open();
      expect(lines()).toEqual(["Is it dinner time? No", "Is it dinner time? Yes, until 7:00 PM, so it stops hereThis settled it"]);
    } finally {
      delete FEATURES.dinner;
    }
  });

  it("reads well in Spanish", async () => {
    setLanguage("es");
    render(<DecisionSteps result={ads} />);
    await open();
    expect(lines()[6]).toBe("¿Es la hora de dormir? No, la hora de dormir empieza a las 8:30 p.m.");
    expect(lines()[9]).toBe("¿Está en la lista de anuncios y rastreadores? Sí, así que se detiene aquíEsto lo resolvió");
    expect(screen.getByLabelText("¿Y a otra hora?")).toBeInTheDocument();
  });
});
