import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { setLanguage } from "../lib/i18n";

vi.mock("../api", () => ({ api: vi.fn(() => Promise.resolve({ devices: [] })) }));
import { DeviceBedtime } from "./DeviceBedtime";

const own = { block_start: "22:00", block_end: "09:00" };
const school = { school_start: "20:30", school_end: "07:00" };
const weekend = { weekend_start: "21:30", weekend_end: "08:00" };
const ALLOWED = "Websites you always allow still open at bedtime.";
const sentences = (policy) => {
  const { container, unmount } = render(<DeviceBedtime device={{ id: 2 }} policy={policy} />);
  const found = [...container.querySelectorAll("li, p.subtle")].map((el) => el.textContent.replace(/\u00a0/g, " "));
  const form = Boolean(screen.queryByRole("button", { name: "Save bedtime" }));
  unmount();
  return { found, form };
};

afterEach(() => setLanguage("en"));

// The person's bedtime wins on its nights, so the device's own is only for the others.
describe("a device's own bedtime beside its person's", () => {
  it("is for every night when the person has none", () => {
    expect(sentences(own)).toEqual({ found: ["Every night, 10:00 PM to 9:00 AM.", ALLOWED], form: true });
  });

  it("is for weekends when the person's covers school nights", () => {
    expect(sentences({ ...own, ...school })).toEqual({ found: ["Set for the whole person on the Family page:", "School nights, 8:30 PM to 7:00 AM", "Weekends, 10:00 PM to 9:00 AM.", ALLOWED], form: true });
  });

  it("is for school nights when the person's covers weekends", () => {
    expect(sentences({ ...own, ...weekend })).toEqual({ found: ["Set for the whole person on the Family page:", "Weekends, 9:30 PM to 8:00 AM", "School nights, 10:00 PM to 9:00 AM.", ALLOWED], form: true });
    setLanguage("es");
    expect(sentences({ ...own, ...weekend }).found.at(-2)).toBe("Noches de escuela, de 10:00 p.m. a 9:00 a.m.");
  });

  it("is not offered or mentioned when the person's covers every night", () => {
    expect(sentences({ ...own, ...school, ...weekend })).toEqual({ found: ["Set for the whole person on the Family page:", "School nights, 8:30 PM to 7:00 AM", "Weekends, 9:30 PM to 8:00 AM", ALLOWED], form: false });
  });

  it("invites one where there is room for it", () => {
    expect(sentences({}).found).toEqual(["Stop websites and most apps on this device every night.", ALLOWED]);
    expect(sentences(school).found.at(-2)).toBe("You can add a bedtime for this device on the other nights.");
  });
});
