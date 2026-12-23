import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => null, tokenReady: async () => "t" }));

import { InternetHealth, describeHistory, formatDuration } from "./InternetHealth";

const now = Date.now();
const iso = (minAgo) => new Date(now - minAgo * 60000).toISOString();
const online = { status: "online", headline: "Everything looks good.", last_checked_at: iso(1), gateway: { ip: "192.168.1.1", ok: true, ms: 2 }, dns: { ok: true, ms: 18, upstreams: [{ upstream: "1.1.1.1", ok: true, ms: 18 }] }, https: { ok: true, ms: 120 }, open_outage: null };
const history = { range: "24h", bucket_seconds: 600, availability_pct: 99.4, buckets: [
  { start: iso(120), samples: 10, availability_pct: 100, gateway_ms_avg: 2, dns_ms_avg: 20, dns_ms_min: 10, dns_ms_max: 30, https_ms_avg: 110, https_ms_min: 90, https_ms_max: 150 },
  { start: iso(60), samples: 10, availability_pct: 80, gateway_ms_avg: 3, dns_ms_avg: 40, dns_ms_min: 10, dns_ms_max: 90, https_ms_avg: 200, https_ms_min: 90, https_ms_max: 400 },
] };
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
beforeEach(() => { mocks.api.mockReset(); });

describe("InternetHealth", () => {
  it("shows status hero, three plain rows, chart with accessible summary, and outages", async () => {
    route(base());
    render(<InternetHealth />);
    expect(await screen.findByRole("heading", { name: "Your internet is working" })).toBeInTheDocument();
    const checks = screen.getByRole("list", { name: "Connection checks" });
    expect(within(checks).getByText("Your router")).toBeInTheDocument();
    expect(within(checks).getByText("Website lookups")).toBeInTheDocument();
    expect(within(checks).getByText("The wider web")).toBeInTheDocument();
    const chart = await screen.findByRole("img", { name: /Internet availability and speed/ });
    expect(chart.querySelector("desc")).toHaveTextContent(/99\.4%/);
    expect(await screen.findByText("Internet out for 10 minutes")).toBeInTheDocument();
    expect(screen.getByText("Your internet provider was down.")).toBeInTheDocument();
    expect(screen.getByText("Happening now")).toBeInTheDocument();
  });

  it("does not call a router it never asked broken", async () => {
    const skipped = { ...online, gateway: { ip: null, ok: null, ms: null } };
    route({ ...base(), "GET /internet-health/status": { ...skipped, simulated_home: true } });
    const { unmount } = render(<InternetHealth />);
    expect(await screen.findByText("Not checked in this demo. Your real router is left alone.")).toBeInTheDocument();
    unmount();
    route({ ...base(), "GET /internet-health/status": skipped });
    render(<InternetHealth />);
    expect(await screen.findByText(/couldn't tell which device is your router/)).toBeInTheDocument();
    expect(screen.queryByText(/isn't answering/)).toBeNull();
  });
  it("flags a failed gateway and a disabled web check", async () => {
    route({ ...base(), "GET /internet-health/status": { ...online, status: "offline", gateway: { ip: "192.168.1.1", ok: false, ms: null }, https: { ok: null, ms: null } } });
    render(<InternetHealth />);
    expect(await screen.findByRole("heading", { name: "Your internet is down" })).toBeInTheDocument();
    expect(screen.getByText(/router isn't answering/)).toBeInTheDocument();
    expect(screen.getByText("This check is turned off.")).toBeInTheDocument();
  });

  it("Check now posts and updates the status", async () => {
    route({ ...base(), "POST /internet-health/check": { ...online, status: "degraded", headline: "Slow." } });
    render(<InternetHealth />);
    await userEvent.click(await screen.findByRole("button", { name: "Check now" }));
    expect(await screen.findByRole("heading", { name: "Your internet is slow or unreliable" })).toBeInTheDocument();
    expect(screen.getByText("Checked just now.")).toBeInTheDocument();
  });

  it("switches to 7 days", async () => {
    route({ ...base(), "GET /internet-health/history?range=7d": { ...history, range: "7d", availability_pct: 97 } });
    render(<InternetHealth />);
    await userEvent.click(await screen.findByRole("button", { name: "Last 7 days" }));
    const chart = await screen.findByRole("img", { name: /last 7 days/ });
    expect(chart.querySelector("desc")).toHaveTextContent(/97% of the checks Home Radar made in the last 7 days/);
  });

  it("shows no-outage text when the list is empty", async () => {
    route({ ...base(), "GET /internet-health/outages?limit=50": [] });
    render(<InternetHealth />);
    expect(await screen.findByText(/Your connection has been steady/)).toBeInTheDocument();
  });

  it("does not call a connection steady that has never worked, and shows a manual check in the history", async () => {
    const offline = { ...online, status: "offline", never_online: true, headline: "This computer hasn't reached the internet yet. Check that your router is on and that this computer is connected to it." };
    route({ ...base(), "GET /internet-health/status": offline, "POST /internet-health/check": offline, "GET /internet-health/outages?limit=50": [] });
    render(<InternetHealth />);
    expect(await screen.findByText("No outages or slowdowns recorded yet.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Not connected to the internet yet" })).toBeInTheDocument();
    expect(screen.queryByText("Your internet is down")).not.toBeInTheDocument();
    expect(screen.queryByText(/has been steady/)).not.toBeInTheDocument();
    const loads = () => mocks.api.mock.calls.filter(([path]) => path.startsWith("/internet-health/history")).length;
    await waitFor(() => expect(loads()).toBe(1));
    await userEvent.click(screen.getByRole("button", { name: "Check now" }));
    await waitFor(() => expect(loads()).toBe(2));
  });

  it("neither calls a hiccup steady nor forgets the months before it", async () => {
    let answer;
    route({ ...base(), "GET /internet-health/outages?limit=50": [] });
    const others = mocks.api.getMockImplementation();
    mocks.api.mockImplementation((path, options) => path === "/internet-health/status" ? new Promise((resolve) => { answer = resolve; }) : others(path, options));
    render(<InternetHealth />);
    await screen.findByRole("img", { name: /Internet availability/ });
    expect(screen.queryByText(/No outages or slowdowns/)).not.toBeInTheDocument(); // not before the status is known
    answer({ ...online, status: "degraded", headline: "Your internet had a brief hiccup. We're keeping an eye on it." });
    expect(await screen.findByText("No outages or slowdowns recorded.")).toBeInTheDocument();
  });

  it("shows router checkup findings with how to fix, and runs it again", async () => {
    route({ ...base(), "POST /router-checkup": { ...checkup, all_clear: true, findings: [], summary: "Your router looks good." } });
    render(<InternetHealth />);
    expect(await screen.findByText("A port is open to the internet")).toBeInTheDocument();
    expect(screen.getByText("Fix soon")).toBeInTheDocument();
    expect(screen.getByText(/Turn UPnP off\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Run checkup again" }));
    expect(await screen.findByText("All clear. We didn't find anything to fix.")).toBeInTheDocument();
  });

  it("invites a first checkup when none has run", async () => {
    route({ ...base(), "GET /router-checkup": { checked_at: null, summary: "No router checkup has been run yet.", findings: [], all_clear: false } });
    render(<InternetHealth />);
    expect(await screen.findByRole("button", { name: "Run checkup" })).toBeInTheDocument();
    expect(screen.getByText("No router checkup has been run yet.")).toBeInTheDocument();
  });
});

describe("helpers", () => {
  it("formats durations", () => {
    expect(formatDuration(30)).toBe("30 sec");
    expect(formatDuration(600)).toBe("10 min");
    expect(formatDuration(3900)).toBe("1 h 5 min");
  });
  it("claims a share of the day only when the checks cover the day", () => {
    const filled = (count, samples, pct) => ({ bucket_seconds: 600, availability_pct: pct, buckets: Array.from({ length: count }, () => ({ samples, dns_ms_avg: null, https_ms_max: null })) });
    expect(describeHistory(filled(1, 1, 0), "24 hours")).toBe("Not enough checks yet to say how steady your internet is.");
    expect(describeHistory(filled(3, 10, 100), "24 hours")).toBe("Your internet worked in 100% of the checks Home Radar made in the last 24 hours.");
    expect(describeHistory(filled(130, 10, 99.44), "24 hours")).toBe("Your internet was available 99.4% of the last 24 hours.");
  });
  it("describes empty history", () => {
    expect(describeHistory({ buckets: [] }, "24 hours")).toMatch(/No internet checks/);
  });
});
