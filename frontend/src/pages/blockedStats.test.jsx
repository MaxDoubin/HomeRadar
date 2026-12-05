import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

vi.mock("../api", () => ({
  api: vi.fn((path) => (path === "/settings" ? Promise.resolve({ household_name: "" }) : Promise.reject(new Error("offline")))),
}));

import { blockStats } from "../lib/blockStats";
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
    expect(blockStats({ blocked: 12 })).toEqual({ split: false, total: 12, threats: 0, trackers: 0 });
    expect(blockStats({ blocked: 12, threats_blocked: 0, trackers_blocked: 12 })).toEqual({ split: true, total: 12, threats: 0, trackers: 12 });
    expect(blockStats({ blocked: 5, threats_blocked: 1 })).toMatchObject({ split: true, threats: 1, trackers: 0 });
    expect(blockStats({ threats_blocked: null, trackers_blocked: null })).toMatchObject({ split: false, total: 0 });
    expect(blockStats()).toMatchObject({ split: false, total: 0 });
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
    expect(screen.getByTestId("stat-trackers")).toHaveTextContent(/10\s*ads & trackers blocked/i);
    expect(screen.queryByTestId("stat-blocked")).toBeNull();
    expect(screen.getByLabelText(/protection summary/i)).toHaveClass("split");
  });

  it("Home shows an honest zero threats when only trackers were blocked", () => {
    home({ ...base, traffic: { blocked: 7, threats_blocked: 0, trackers_blocked: 7 } });
    expect(screen.getByTestId("stat-threats")).toHaveTextContent(/0\s*threats stopped today/i);
    expect(screen.getByTestId("stat-trackers")).toHaveTextContent(/7\s*ads & trackers blocked/i);
  });

  it("report card relabels the single number without a breakdown", () => {
    render(<ReportCard data={legacy} onClose={() => {}} />);
    expect(screen.getByTestId("report-stat-blocked")).toHaveTextContent(/12\s*Blocked lookups today/);
    expect(screen.queryByText("Threats blocked today")).toBeNull();
  });

  it("report card splits the tiles and only calls real threats dangerous", () => {
    render(<ReportCard data={split} onClose={() => {}} />);
    expect(screen.getByTestId("report-stat-threats")).toHaveTextContent(/2\s*Threats stopped today/);
    expect(screen.getByTestId("report-stat-trackers")).toHaveTextContent(/10\s*Ads & trackers blocked/);
    expect(within(screen.getByTestId("report-wins")).getByText(/blocked 2\s*dangerous requests today/i)).toBeInTheDocument();
  });

  it("translates the new tiles into Spanish", () => {
    setLanguage("es");
    home(split);
    expect(screen.getByText("amenazas detenidas hoy")).toBeInTheDocument();
    expect(screen.getByText("anuncios y rastreadores bloqueados")).toBeInTheDocument();
    render(<ReportCard data={legacy} onClose={() => {}} />);
    expect(screen.getByText("Consultas bloqueadas hoy")).toBeInTheDocument();
  });
});
