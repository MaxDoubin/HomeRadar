import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api }));

import { overviewHeadline } from "../insights";
import { setLanguage } from "../lib/i18n";
import { Overview } from "./Overview";
import { ReportCard } from "./ReportCard";
import { openLine } from "../test/openLine";

// The demo household with protection off: 4 devices, 163 ad/tracker lookups, no threats.
const devices = [1, 2, 3, 4].map((id) => ({ id, ip: `192.168.1.${id}`, hostname: `Device ${id}`, device_type: "laptop", is_authorized: 1 }));
const data = {
  status: { security_score: 80, security_grade: { state: "graded", letter: "B", score: 80 }, device_count: 4, open_alert_count: 0, dns_enabled: false },
  devices,
  alerts: [],
  traffic: { queries: 740, blocked: 163, threats_blocked: 0, trackers_blocked: 163, other_blocked: 0, timeline: [] },
};
const protection = (extra = {}) => ({ level: "off", protected_devices: 0, total_devices: 4, dns_filtering_enabled: false, ...extra });
const impact = { threats_stopped: { value: 0 }, trackers_blocked: { value: 163 }, devices_protected: { value: 4 }, days_protected: { value: 1 }, since: null };
const week = { counts: { threats_stopped: 0, trackers_blocked: 163, new_devices: 4 }, highlights: [], headline: "" };

function serve(overrides = {}) {
  const answers = { "/protection/status": protection(), "/impact": impact, "/timeline/weekly-summary": week, "/settings": { household_name: "" }, ...overrides };
  mocks.api.mockImplementation((path) => (path in answers && !(answers[path] instanceof Error) ? Promise.resolve(answers[path]) : Promise.reject(new Error("offline"))));
}
const home = (extra = {}) => render(<Overview data={{ ...data, ...extra }} onNavigate={() => {}} onSelect={() => {}} onOpenReport={() => {}} />);

beforeEach(() => { mocks.api.mockReset(); setLanguage("en"); });
afterEach(() => setLanguage("en"));

describe("Home is honest when protection is off", () => {
  it("never calls devices protected, and every number agrees", async () => {
    serve();
    home();
    expect(await screen.findByTestId("protection-banner")).toHaveTextContent("Protection is turned off, so Home Radar isn't blocking anything.");
    const strip = screen.getByLabelText("Protection summary");
    expect(within(strip).getByTestId("stat-devices")).toHaveTextContent(/^0 of 4\s*devices protected$/);
    expect(within(strip).getByTestId("stat-threats")).toHaveTextContent(/^0\s*threats stopped today$/);
    expect(within(strip).getByTestId("stat-trackers")).toHaveTextContent(/^163\s*ads & trackers blocked today$/);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Home Radar is watching your network. Protection is turned off.");
    // The banner has said it; the line under the headline doesn't repeat it, and never claims more.
    expect(screen.getByText("Home Radar is watching 4 devices.")).toBeInTheDocument();
    expect(screen.queryByText(/Your home is protected/)).not.toBeInTheDocument();
    expect(screen.queryByText(/checking the websites?/)).not.toBeInTheDocument();

    // The impact card (lifetime) uses the same split and doesn't say "protected" either.
    await openLine("This week and in total");
    const card = (await screen.findByText("Your impact so far")).closest("section");
    expect(within(card).getByText("threats stopped").closest("div")).toHaveTextContent("0");
    expect(within(card).getByText("trackers blocked").closest("div")).toHaveTextContent("163");
    expect(within(card).getByText("devices watched over").closest("div")).toHaveTextContent("4");
    expect(card).not.toHaveTextContent(/protected/i);
    // One protection answer feeds the banner, the headline and the tile.
    expect(mocks.api.mock.calls.filter(([path]) => path === "/protection/status")).toHaveLength(1);
  });

  it("claims nothing before the appliance answers, and falls back to the dashboard's own flag", async () => {
    serve({ "/protection/status": new Error("x") });
    home({ status: { ...data.status, dns_enabled: undefined } });
    expect(screen.getByTestId("stat-devices")).toHaveTextContent(/^4\s*devices on your network$/);
    expect(screen.getByText("Home Radar is watching 4 devices.")).toBeInTheDocument();
    await openLine("This week and in total");
    await screen.findByText("Your impact so far");
    expect(screen.getByTestId("stat-devices")).toHaveTextContent(/^4\s*devices on your network$/);
  });

  it("says how many devices are covered when only some are, and all of them when all are", async () => {
    serve({ "/protection/status": protection({ level: "partial", protected_devices: 3, dns_filtering_enabled: true }) });
    const first = home({ status: { ...data.status, dns_enabled: true } });
    expect(await screen.findByTestId("protection-banner")).toHaveTextContent(/3 of 4\sdevices are protected\. 1 device isn't protected yet\./);
    expect(screen.queryByText(/checking every website/)).not.toBeInTheDocument();
    expect(screen.getByTestId("stat-devices")).toHaveTextContent(/^3 of 4\s*devices protected$/);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Some devices aren't protected yet.");
    first.unmount();
    serve({ "/protection/status": protection({ level: "protected", protected_devices: 4, dns_filtering_enabled: true }) });
    home({ status: { ...data.status, dns_enabled: true } });
    expect(await screen.findByText(/checking the websites they look up/)).toBeInTheDocument();
    expect(screen.getByTestId("stat-devices")).toHaveTextContent(/^4\s*devices protected$/);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Your home is protected. Nothing needs you right now.");
    expect(screen.queryByTestId("protection-banner")).not.toBeInTheDocument();
  });

  it("the report card prints the same numbers as Home", async () => {
    serve();
    render(<ReportCard data={data} onClose={() => {}} />);
    expect(await screen.findByTestId("report-impact")).toBeInTheDocument();
    expect(screen.getByTestId("report-stat-devices")).toHaveTextContent(/^0 of 4\s*Devices protected$/);
    expect(screen.getByTestId("report-stat-threats")).toHaveTextContent(/^0\s*Threats stopped today$/);
    expect(screen.getByTestId("report-stat-trackers")).toHaveTextContent(/^163\s*Ads & trackers blocked today$/);
    expect(within(screen.getByTestId("report-week")).getByText("Trackers blocked").closest("div")).toHaveTextContent("163");
    expect(within(screen.getByTestId("report-impact")).getByText("Trackers blocked").closest("div")).toHaveTextContent("163");
    expect(screen.queryByText(/dangerous request/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Solid, with a few things worth reviewing.");
  });

  it("shows no letter, and no F, for a home that is just getting started", async () => {
    serve();
    const status = { ...data.status, security_score: 54, security_grade: { state: "getting_started", letter: null, score: 54 } };
    const first = home({ status });
    expect(screen.getByTestId("household-grade")).toHaveTextContent("–");
    expect(screen.getByTestId("household-grade")).toHaveAccessibleName("No grade yet");
    expect(screen.getByText("No grade yet. Review your devices to get your first grade.")).toBeInTheDocument();
    expect(screen.queryByText(/Score 54 of 100/)).not.toBeInTheDocument();
    first.unmount();
    render(<ReportCard data={{ ...data, status }} onClose={() => {}} />);
    expect(await screen.findByText("No grade yet. Review your devices to get your first grade.")).toBeInTheDocument();
    expect(screen.queryByText("F")).not.toBeInTheDocument();
  });

  it("is honest in Spanish too", async () => {
    setLanguage("es");
    serve();
    home();
    expect(await screen.findByTestId("protection-banner")).toHaveTextContent("La protección está desactivada, así que Home Radar no está bloqueando nada.");
    expect(screen.getByRole("button", { name: "Revisar la protección" })).toBeInTheDocument();
    expect(screen.getByTestId("stat-devices")).toHaveTextContent(/^0 de 4\s*dispositivos protegidos$/);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Home Radar vigila tu red. La protección está desactivada.");
    await openLine("Esta semana y en total");
    expect(await screen.findByText("dispositivos vigilados")).toBeInTheDocument();
  });
});

describe("overviewHeadline", () => {
  it("only says the home is protected when it is", () => {
    const quiet = { alerts: [], devices: [], score: 95 };
    expect(overviewHeadline(quiet).text).toBe("Your home is protected. Nothing needs you right now.");
    expect(overviewHeadline({ ...quiet, protection: "protected" }).tone).toBe("good");
    for (const level of ["off", "unprotected", "partial"]) {
      const result = overviewHeadline({ ...quiet, protection: level });
      expect(result.tone).toBe("warn");
      expect(result.text).not.toMatch(/is protected/);
    }
    expect(overviewHeadline({ ...quiet, protection: "off", devices: [{ is_authorized: 0 }] }).text).toBe("Home Radar is watching your network. 1\u00a0device needs your review.");
  });
});
