import React from "react";
import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api }));

import { setLanguage } from "../lib/i18n";
import { ReportCard } from "./ReportCard";

const week = {
  period: { start: "2026-11-28T00:00:00+00:00", end: "2026-12-05T00:00:00+00:00" },
  counts: { threats_stopped: 4, trackers_blocked: 1250, new_devices: 1, alerts_raised: 0, alerts_resolved: 2, pauses: 0 },
  highlights: ["A new device joined: kids-tablet", "Bedtime was set for kids-tablet", "", null],
  headline: "A busy week",
};
const impact = {
  threats_stopped: { value: 37, label: "37 lookups of dangerous websites stopped before anything was loaded" },
  trackers_blocked: { value: 18204, label: "18204 ad and tracking requests blocked" },
  devices_protected: { value: 12, label: "12 devices watched over" },
  days_protected: { value: 90, label: "Protecting your home for 90 days" },
  since: "2026-09-06T12:00:00+00:00",
};

function routes(overrides = {}) {
  return (path) => {
    if (path in overrides) return typeof overrides[path] === "function" ? overrides[path]() : Promise.resolve(overrides[path]);
    if (path === "/settings") return Promise.resolve({ household_name: "Test Home" });
    return Promise.resolve({});
  };
}
const open = () => render(<ReportCard data={{ status: { security_score: 90 }, devices: [], alerts: [], traffic: {} }} onClose={() => {}} />);
const tile = (section, label) => within(within(section).getByText(label).closest("div")).getByRole("definition");

beforeEach(() => { mocks.api.mockReset(); setLanguage("en"); });
afterEach(() => { setLanguage("en"); vi.restoreAllMocks(); });

describe("Report card: this week and since you started", () => {
  it("fetches both endpoints when the card opens", async () => {
    mocks.api.mockImplementation(routes({ "/timeline/weekly-summary": week, "/impact": impact }));
    open();
    await screen.findByTestId("report-week");
    const paths = mocks.api.mock.calls.map(([path]) => path);
    expect(paths).toContain("/timeline/weekly-summary");
    expect(paths).toContain("/impact");
  });

  it("shows this week's non-zero counts and highlights", async () => {
    mocks.api.mockImplementation(routes({ "/timeline/weekly-summary": week, "/impact": impact }));
    open();
    const section = await screen.findByTestId("report-week");
    expect(within(section).getByRole("heading", { name: "This week" })).toBeInTheDocument();
    expect(tile(section, "Threats stopped")).toHaveTextContent("4");
    expect(tile(section, "Trackers blocked")).toHaveTextContent("1,250");
    expect(tile(section, "New devices")).toHaveTextContent("1");
    expect(tile(section, "Alerts handled")).toHaveTextContent("2");
    expect(within(section).queryByText("Alerts raised")).not.toBeInTheDocument();
    expect(within(section).queryByText("Internet pauses")).not.toBeInTheDocument();
    expect(within(section).getByText("A new device joined: kids-tablet")).toBeInTheDocument();
    expect(within(section).getAllByRole("listitem")).toHaveLength(2);
  });

  it("shows lifetime numbers under Since you started", async () => {
    mocks.api.mockImplementation(routes({ "/timeline/weekly-summary": week, "/impact": impact }));
    open();
    const section = await screen.findByTestId("report-impact");
    expect(within(section).getByRole("heading", { name: "Since you started" })).toBeInTheDocument();
    expect(tile(section, "Threats stopped")).toHaveTextContent("37");
    expect(tile(section, "Trackers blocked")).toHaveTextContent("18,204");
    expect(tile(section, "Devices watched over")).toHaveTextContent("12");
    expect(tile(section, "Days with Home Radar")).toHaveTextContent("90");
    expect(within(section).getByText(/since September \d+, 2026/)).toBeInTheDocument();
  });

  it("says the week was quiet when every count is zero", async () => {
    mocks.api.mockImplementation(routes({ "/timeline/weekly-summary": { counts: { threats_stopped: 0 }, highlights: [] }, "/impact": impact }));
    open();
    const section = await screen.findByTestId("report-week");
    expect(within(section).getByText(/a quiet week/i)).toBeInTheDocument();
    expect(within(section).queryByText("Highlights")).not.toBeInTheDocument();
  });

  it("hides both sections when the endpoints fail, and keeps the rest of the card", async () => {
    mocks.api.mockImplementation(routes({ "/timeline/weekly-summary": () => Promise.reject(new Error("500")), "/impact": () => Promise.reject(new Error("offline")) }));
    open();
    expect(await screen.findByRole("heading", { name: "Test Home" })).toBeInTheDocument();
    expect(screen.queryByTestId("report-week")).not.toBeInTheDocument();
    expect(screen.queryByTestId("report-impact")).not.toBeInTheDocument();
    expect(screen.queryByText("This week")).not.toBeInTheDocument();
    expect(screen.queryByText("Since you started")).not.toBeInTheDocument();
    expect(screen.getByText("Your next 3 steps")).toBeInTheDocument();
  });

  it("hides a section whose endpoint returns nothing useful, and shows the other", async () => {
    mocks.api.mockImplementation(routes({ "/timeline/weekly-summary": {}, "/impact": impact }));
    open();
    expect(await screen.findByTestId("report-impact")).toBeInTheDocument();
    expect(screen.queryByTestId("report-week")).not.toBeInTheDocument();
  });

  it("is translated to Spanish", async () => {
    setLanguage("es");
    mocks.api.mockImplementation(routes({ "/timeline/weekly-summary": week, "/impact": impact }));
    open();
    const weekSection = await screen.findByTestId("report-week");
    expect(within(weekSection).getByRole("heading", { name: "Esta semana" })).toBeInTheDocument();
    expect(within(weekSection).getByText("Amenazas detenidas")).toBeInTheDocument();
    expect(within(weekSection).getByText("Lo más destacado")).toBeInTheDocument();
    const impactSection = screen.getByTestId("report-impact");
    expect(within(impactSection).getByRole("heading", { name: "Desde que empezaste" })).toBeInTheDocument();
    expect(within(impactSection).getByText("Días con Home Radar")).toBeInTheDocument();
    expect(within(impactSection).getByText(/desde el \d+ de septiembre de 2026/)).toBeInTheDocument();
  });
});
