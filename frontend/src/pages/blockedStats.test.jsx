import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

vi.mock("../api", () => ({
  api: vi.fn((path) => (path === "/settings" ? Promise.resolve({ household_name: "" }) : Promise.reject(new Error("offline")))),
}));

import { blockStats, coverage } from "../lib/blockStats";
import { setLanguage } from "../lib/i18n";
import { Overview } from "./Overview";
import { ReportCard } from "./ReportCard";

const base = {
  status: { security_score: 92, device_count: 2, open_alert_count: 0 },
  devices: [{ id: 1, ip: "192.168.1.5", hostname: "Laptop", device_type: "laptop", is_authorized: 1 }],
  alerts: [],
};
const legacy = { ...base, traffic: { queries: 40, blocked: 12, timeline: [] } };
const split = { ...base, traffic: { queries: 40, blocked: 12, threats_blocked: 2, trackers_blocked: 10, timeline: [] } };
const home = (data) => render(<Overview data={data} onNavigate={() => {}} onSelect={() => {}} onOpenReport={() => {}} />);

describe("blockStats", () => {
  it("only splits when the backend sends a breakdown", () => {
    expect(blockStats({ blocked: 12 })).toEqual({ split: false, total: 12, threats: 0, trackers: 0, other: 0 });
    expect(blockStats({ blocked: 12, threats_blocked: 0, trackers_blocked: 12 })).toEqual({ split: true, total: 12, threats: 0, trackers: 12, other: 0 });
    expect(blockStats({ blocked: 5, threats_blocked: 1 })).toMatchObject({ split: true, threats: 1, trackers: 0 });
    expect(blockStats({ threats_blocked: null, trackers_blocked: null })).toMatchObject({ split: false, total: 0 });
    expect(blockStats()).toMatchObject({ split: false, total: 0 });
  });

  it("reads the real dashboard shape, including blocks that are neither threats nor trackers", () => {
    expect(blockStats({ queries: 740, blocked: 170, threats_blocked: 2, trackers_blocked: 163, other_blocked: 5, hours: 24 }))
      .toEqual({ split: true, total: 170, threats: 2, trackers: 163, other: 5 });
  });
});

describe("coverage", () => {
  const status = (extra) => ({ level: "partial", protected_devices: 2, total_devices: 4, dns_filtering_enabled: true, ...extra });

  it("claims nothing until the appliance has answered", () => {
    expect(coverage(undefined, {}, 4)).toEqual({ known: false, level: null, covered: 0, total: 4 });
    expect(coverage(null, {}, 4)).toMatchObject({ known: false });
    expect(coverage({}, {}, 4)).toMatchObject({ known: false });
  });

  it("counts only the devices that really use Home Radar", () => {
    expect(coverage(status(), {}, 4)).toEqual({ known: true, level: "partial", covered: 2, total: 4 });
    expect(coverage(status({ level: "protected", protected_devices: 4 }), {}, 4)).toMatchObject({ level: "protected", covered: 4 });
    expect(coverage(status({ level: "unprotected", protected_devices: 0 }), {}, 4)).toMatchObject({ level: "unprotected", covered: 0 });
  });

  it("never counts a device as protected while protection is off", () => {
    expect(coverage(status({ level: "off", protected_devices: 3 }), {}, 4)).toEqual({ known: true, level: "off", covered: 0, total: 4 });
    expect(coverage(status({ dns_filtering_enabled: false, protected_devices: 3 }), {}, 4)).toMatchObject({ level: "off", covered: 0 });
    // The status call failed, but the dashboard already says filtering is disabled.
    expect(coverage(null, { dns_enabled: false }, 4)).toEqual({ known: true, level: "off", covered: 0, total: 4 });
  });
});

describe("honest blocked tiles", () => {
  afterEach(() => setLanguage("en"));

  it("Home shows one 'blocked lookups' tile without a breakdown", () => {
    home(legacy);
    const strip = screen.getByLabelText(/protection summary/i);
    expect(strip).toHaveTextContent(/12\s*blocked lookups today/i);
    expect(strip).not.toHaveTextContent(/threats/i);
    expect(screen.queryByTestId("stat-threats")).toBeNull();
  });

  it("Home uses the singular for one blocked lookup", () => {
    home({ ...legacy, traffic: { blocked: 1 } });
    expect(screen.getByTestId("stat-blocked")).toHaveTextContent(/1\s*blocked lookup today/i);
  });

  it("Home shows threats and ads/trackers separately with a breakdown", () => {
    home(split);
    expect(screen.getByTestId("stat-threats")).toHaveTextContent(/2\s*threats stopped today/i);
    expect(screen.getByTestId("stat-trackers")).toHaveTextContent(/10\s*ads & trackers blocked today/i);
    expect(screen.queryByTestId("stat-blocked")).toBeNull();
    expect(screen.getByLabelText(/protection summary/i)).toHaveClass("split");
  });

  it("Home shows an honest zero threats when only trackers were blocked", () => {
    home({ ...base, traffic: { blocked: 7, threats_blocked: 0, trackers_blocked: 7 } });
    expect(screen.getByTestId("stat-threats")).toHaveTextContent(/0\s*threats stopped today/i);
    expect(screen.getByTestId("stat-trackers")).toHaveTextContent(/7\s*ads & trackers blocked today/i);
  });

  it("report card relabels the single number without a breakdown", () => {
    render(<ReportCard data={legacy} onClose={() => {}} />);
    expect(screen.getByTestId("report-stat-blocked")).toHaveTextContent(/12\s*Blocked lookups today/);
    expect(screen.queryByText("Threats blocked today")).toBeNull();
  });

  it("report card splits the tiles and only calls real threats dangerous", () => {
    render(<ReportCard data={split} onClose={() => {}} />);
    expect(screen.getByTestId("report-stat-threats")).toHaveTextContent(/2\s*Threats stopped today/);
    expect(screen.getByTestId("report-stat-trackers")).toHaveTextContent(/10\s*Ads & trackers blocked today/);
    expect(within(screen.getByTestId("report-wins")).getByText(/blocked 2\s*dangerous requests today/i)).toBeInTheDocument();
  });

  it("translates the new tiles into Spanish", () => {
    setLanguage("es");
    home(split);
    expect(screen.getByText("amenazas detenidas hoy")).toBeInTheDocument();
    expect(screen.getByText("anuncios y rastreadores bloqueados hoy")).toBeInTheDocument();
    render(<ReportCard data={legacy} onClose={() => {}} />);
    expect(screen.getByText("Consultas bloqueadas hoy")).toBeInTheDocument();
  });
});
