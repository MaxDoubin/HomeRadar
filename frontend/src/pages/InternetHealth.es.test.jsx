import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => null, tokenReady: async () => "t" }));

import { InternetHealth, describeHistory, formatDuration } from "./InternetHealth";
import { setLanguage } from "../lib/i18n";

const now = Date.now();
const iso = (minAgo) => new Date(now - minAgo * 60000).toISOString();
const online = { status: "online", headline: "Everything looks good.", last_checked_at: iso(1), gateway: { ip: "192.168.1.1", ok: true, ms: 2 }, dns: { ok: true, ms: 18, upstreams: [{ upstream: "1.1.1.1", ok: true, ms: 18 }] }, https: { ok: true, ms: 120 }, open_outage: null };
const twoChecks = { range: "24h", bucket_seconds: 600, availability_pct: 99.4, buckets: [
  { start: iso(120), samples: 10, availability_pct: 100, gateway_ms_avg: 2, dns_ms_avg: 20, dns_ms_min: 10, dns_ms_max: 30, https_ms_avg: 110, https_ms_min: 90, https_ms_max: 150 },
  { start: iso(60), samples: 10, availability_pct: 80, gateway_ms_avg: 3, dns_ms_avg: 40, dns_ms_min: 10, dns_ms_max: 90, https_ms_avg: 200, https_ms_min: 90, https_ms_max: 400 },
] };
// The same two, over and over for a whole day: a share of the day needs checks from most of it.
const history = { ...twoChecks, buckets: Array.from({ length: 144 }, (_, n) => ({ ...twoChecks.buckets[n % 2], start: iso(1440 - n * 10) })) };
const outages = [
  { id: 1, kind: "outage", cause: "isp", started_at: iso(300), ended_at: iso(290), duration_seconds: 600, ongoing: false, cause_text: "Your internet provider was down.", summary: "Internet out for 10 minutes" },
  { id: 2, kind: "slowdown", cause: "slow", started_at: iso(30), ended_at: null, duration_seconds: 1800, ongoing: true, cause_text: "Lookups were slow.", summary: "Slow internet" },
];
const checkup = { checked_at: iso(5), gateway_ip: "192.168.1.1", admin_page: {}, upnp: { enabled: true, mappings: [] }, summary: "We found 1 thing to fix.", all_clear: false, findings: [
  { key: "upnp", severity: "critical", title: "A port is open to the internet", description: "A camera asked your router to open a door.", recommendation: "Turn UPnP off.", evidence: ["TCP 8080 to 192.168.1.30"] },
] };

function route(map) {
  mocks.api.mockImplementation(async (path, options = {}) => {
    const key = `${options.method || "GET"} ${path}`;
    const value = map[key];
    if (value instanceof Error) throw value;
    if (value === undefined) throw new Error(`unmocked ${key}`);
    return value;
  });
}
const base = () => ({ "GET /internet-health/status": online, "GET /internet-health/history?range=24h": history, "GET /internet-health/outages?limit=50": outages, "GET /router-checkup": checkup });
beforeEach(() => { mocks.api.mockReset(); setLanguage("es"); });
afterEach(() => setLanguage("en"));

describe("InternetHealth in Spanish", () => {
  it("shows the page, checks, chart summary and outages in Spanish", async () => {
    route(base());
    render(<InternetHealth />);
    expect(await screen.findByRole("heading", { name: "Tu internet funciona" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Salud del internet" })).toBeInTheDocument();
    const checks = screen.getByRole("list", { name: "Revisiones de la conexión" });
    expect(within(checks).getByText("Tu router")).toBeInTheDocument();
    expect(within(checks).getByText("Tu router responde (2 ms).")).toBeInTheDocument();
    expect(within(checks).getAllByText("Bien")).toHaveLength(3);
    expect(screen.getByRole("button", { name: "Últimos 7 días" })).toBeInTheDocument();
    const chart = await screen.findByRole("img", { name: /^Disponibilidad y velocidad del internet, últimas 24 horas/ });
    expect(chart.querySelector("desc")).toHaveTextContent("Tu internet estuvo disponible el 99.4% de las últimas 24 horas.");
    expect(await screen.findByText("Ocurre ahora")).toBeInTheDocument();
    expect(screen.getByText(/, duró 10 min$/)).toBeInTheDocument();
    expect(screen.getByText(/, todavía continúa$/)).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Revisión del router" })).toBeInTheDocument();
    expect(await screen.findByText("Arreglar pronto")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Repetir la revisión" })).toBeInTheDocument();
  });

  it("translates the helpers and keeps English unchanged", () => {
    expect(formatDuration(45)).toBe("45 s");
    expect(describeHistory(twoChecks, "24 hours")).toMatch(/^Tu internet funcionó en el 99\.4% de las revisiones que Home Radar hizo en las últimas 24 horas\./);
    expect(describeHistory({ buckets: [] }, "7 days")).toBe("Todavía no se registraron revisiones del internet en los últimos 7 días.");
    setLanguage("en");
    expect(formatDuration(45)).toBe("45 sec");
    expect(describeHistory({ buckets: [] }, "7 days")).toBe("No internet checks were recorded in the last 7 days yet.");
    expect(describeHistory(history, "24 hours")).toBe("Your internet was available 99.4% of the last 24 hours. A typical website lookup took 30 ms. The slowest web check took 400 ms.");
  });
});
