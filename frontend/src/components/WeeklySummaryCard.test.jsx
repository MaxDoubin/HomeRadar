import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import React from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ summary: null }));
vi.mock("../lib/timelineApi", () => ({ fetchWeeklySummary: () => Promise.resolve(mocks.summary) }));
import { WeeklySummaryCard } from "./WeeklySummaryCard";

// The appliance's own sentences, read from its source with their blanks filled in: a sentence
// reworded there, which the card would no longer recognise, fails here.
const source = readFileSync(resolve(process.cwd(), "../backend/timeline.py"), "utf8");
const body = source.slice(source.indexOf("def _highlights("), source.indexOf("def render_weekly_summary_text("));
// Stopped lookups are worded by a function of their own.
const lookups = /def _dangerous_lookups\([\s\S]*?else f"([^"]+)"/.exec(source)?.[1];
const sentenceFor = (key) => {
  const line = [...body.matchAll(/(?:line = |out\.append\(|else )f"([^"]+)"/g)].map((match) => match[1]).find((text) => text.includes(`c['${key}']`));
  return line?.replace(/\{_dangerous_lookups\([^}]*\)\}/g, lookups).replace(/\{_plural\([^,]+, '([^']+)'\)\}/g, "4 $1s").replace(/\{[^}]+\}/g, "4");
};
const CHIPS = { threats_stopped: "4 threats stopped", trackers_blocked: "4 trackers blocked", new_devices: "4 new devices", alerts_raised: "4 alerts", pauses: "4 pauses" };

const show = async (summary) => {
  mocks.summary = summary;
  const { unmount } = render(<WeeklySummaryCard />);
  await screen.findByText("2 alerts handled");
  const texts = (selector) => [...document.querySelectorAll(selector)].map((el) => el.textContent);
  const found = { headline: texts(".weekly-headline"), sentences: texts(".weekly-highlights li"), chips: texts(".weekly-stats li") };
  unmount();
  return found;
};

describe("This week says nothing twice", () => {
  it.each(Object.keys(CHIPS))("a number told in a sentence is not repeated as a chip or in the headline: %s", async (key) => {
    const sentence = sentenceFor(key);
    expect(sentence, "the sentence in backend/timeline.py").toMatch(/(^|\s)4 \w/);
    const counts = { [key]: 4, alerts_resolved: 2 };
    const headline = "This week: 4 of something.";
    expect(await show({ counts, headline, highlights: [sentence] })).toEqual({ headline: [], sentences: [sentence], chips: ["2 alerts handled"] });
    // Not told in a sentence: the chip and the headline are the only place for it.
    expect(await show({ counts, headline, highlights: [] })).toEqual({ headline: [headline], sentences: [], chips: expect.arrayContaining([CHIPS[key], "2 alerts handled"]) });
  });
});
