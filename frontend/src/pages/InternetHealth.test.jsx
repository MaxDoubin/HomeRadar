import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => null, tokenReady: async () => "t" }));

import { InternetHealth, describeHistory, formatDuration, secondsCovered } from "./InternetHealth";

const now = Date.now();
const iso = (minAgo) => new Date(now - minAgo * 60000).toISOString();
const online = { status: "online", headline: "Everything looks good.", last_checked_at: iso(1), gateway: { ip: "192.168.1.1", ok: true, ms: 2 }, dns: { ok: true, ms: 18, upstreams: [{ upstream: "1.1.1.1", ok: true, ms: 18 }] }, https: { ok: true, ms: 120 }, open_outage: null };
const history = { range: "24h", bucket_seconds: 600, availability_pct: 99.4, buckets: [
  { start: iso(120), samples: 10, availability_pct: 100, gateway_ms_avg: 2, dns_ms_avg: 20, dns_ms_min: 10, dns_ms_max: 30, https_ms_avg: 110, https_ms_min: 90, https_ms_max: 150 },
  { start: iso(60), samples: 10, availability_pct: 80, gateway_ms_avg: 3, dns_ms_avg: 40, dns_ms_min: 10, dns_ms_max: 90, https_ms_avg: 200, https_ms_min: 90, https_ms_max: 400 },
] };
// A whole period of checks, ending now: what the appliance sends once it has run that long.
const watched = (range, seconds) => ({ range, bucket_seconds: seconds / 144, availability_pct: 99.4, buckets: Array.from({ length: 144 }, (_, i) => (
  { ...history.buckets[i % 2], start: new Date(now - (144 - i) * (seconds / 144) * 1000).toISOString() })) });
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
const base = () => ({ "GET /internet-health/status": online, "GET /internet-health/history?range=24h": watched("24h", 86400), "GET /internet-health/outages?limit=50": outages, "GET /router-checkup": checkup });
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
    route({ ...base(), "GET /internet-health/history?range=7d": { ...watched("7d", 604800), availability_pct: 97 } });
    render(<InternetHealth />);
    await userEvent.click(await screen.findByRole("button", { name: "Last 7 days" }));
    const chart = await screen.findByRole("img", { name: /last 7 days/ });
    expect(chart.querySelector("desc")).toHaveTextContent(/was available 97% of the last 7 days/);
  });

  it("shows no-outage text when the list is empty", async () => {
    route({ ...base(), "GET /internet-health/outages?limit=50": [] });
    render(<InternetHealth />);
    expect(await screen.findByText(/Your connection has been steady/)).toBeInTheDocument();
  });

  it("does not speak for time it never watched", async () => {
    // The very first check: one bucket, 100% good. That says nothing about the rest of the day.
    const first = { range: "24h", bucket_seconds: 600, availability_pct: 100, buckets: [{ ...history.buckets[0], start: iso(4) }] };
    route({ ...base(), "GET /internet-health/history?range=24h": first, "GET /internet-health/outages?limit=50": [] });
    render(<InternetHealth />);
    const chart = await screen.findByRole("img", { name: /last 24 hours/ });
    expect(chart.querySelector("desc")).toHaveTextContent("Home Radar has only just started checking. Come back tomorrow for a full day.");
    expect(await screen.findByText("No outages or slowdowns recorded so far.")).toBeInTheDocument();
    expect(screen.queryByText(/steady|100%/)).toBeNull();
  });

  it("does not send people to a router that is plainly working", async () => {
    const quiet = { ...online, gateway: { ip: "192.168.1.1", ok: false, ms: null } };
    route({ ...base(), "GET /internet-health/status": quiet });
    const { unmount } = render(<InternetHealth />);
    expect(await screen.findByText(/Your router doesn't answer this kind of check/)).toBeInTheDocument();
    expect(screen.getByText("No reply")).toHaveClass("muted");
    expect(screen.queryByText("Problem")).toBeNull();
    unmount();
    // Nothing gets through any more: now the router is the first thing to look at.
    route({ ...base(), "GET /internet-health/status": { ...quiet, status: "offline", dns: { ok: false, ms: null, upstreams: [] }, https: { ok: false, ms: null } } });
    render(<InternetHealth />);
    expect(await screen.findByText(/Your router isn't answering\. Check that it's powered on/)).toBeInTheDocument();
    expect(screen.getAllByText("Problem")).toHaveLength(3);
  });

  it("never calls the connection steady when nothing could be loaded, and one Try again loads it all", async () => {
    route({});
    render(<InternetHealth />);
    expect(await screen.findByText("Couldn't load the list of outages.")).toBeInTheDocument();
    expect(screen.getByText("Couldn't load the history.")).toBeInTheDocument();
    expect(screen.queryByText(/Your connection has been steady/)).not.toBeInTheDocument();
    route(base());
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("img", { name: /last 24 hours/ })).toBeInTheDocument();
    expect(await screen.findByText("2 events")).toBeInTheDocument();
    expect(screen.queryByText(/Couldn't load the (history|list of outages)/)).not.toBeInTheDocument();
  });

  it("does not call a connection steady that has never worked, and shows a manual check in the history", async () => {
    const offline = { ...online, status: "offline", never_online: true, headline: "This computer hasn't reached the internet yet. Check that your router is on and that this computer is connected to it." };
    route({ ...base(), "GET /internet-health/status": offline, "POST /internet-health/check": offline, "GET /internet-health/outages?limit=50": [] });
    render(<InternetHealth />);
    expect(await screen.findByText("No outages or slowdowns recorded so far.")).toBeInTheDocument();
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
  it("says how much of the period was checked when it isn't all of it", () => {
    const hour = 3600;
    const at = (hoursAgo) => ({ ...history.buckets[0], start: new Date(now - hoursAgo * hour * 1000).toISOString() });
    const tenMinutes = (from, to) => Array.from({ length: (from - to) * 6 }, (_, i) => at(from - i / 6));
    const day = (buckets) => ({ bucket_seconds: 600, availability_pct: 100, buckets });
    expect(describeHistory(day(tenMinutes(5, 0)), "24 hours")).toMatch(/^Home Radar has checks for about 5 hours of the last 24 hours\. Your internet was available 100% of that time\./);
    // Switched off overnight: the gap is not counted, though the first check is a day old.
    const gap = day([...tenMinutes(24, 18), ...tenMinutes(6, 0)]);
    expect(Math.round(secondsCovered(gap) / hour)).toBe(12);
    expect(describeHistory(gap, "24 hours")).toMatch(/about 12 hours of the last 24 hours/);
    // An appliance told to check only every half hour has fewer buckets, not gaps.
    expect(describeHistory(day(Array.from({ length: 48 }, (_, i) => at(24 - i / 2))), "24 hours")).toMatch(/^Your internet was available 100% of the last 24 hours\./);
    expect(describeHistory({ ...watched("24h", 86400) }, "7 days")).toMatch(/about 24 hours of the last 7 days/);
    expect(describeHistory({ bucket_seconds: 4200, availability_pct: 99, buckets: Array.from({ length: 70 }, (_, i) => at((70 - i) * 7 / 6)) }, "7 days")).toMatch(/about 3 days of the last 7 days\. Your internet was available 99% of that time\./);
  });
  it("claims a share of the day only when the checks cover the day", () => {
    const filled = (count, pct) => ({ bucket_seconds: 600, availability_pct: pct, buckets: Array.from({ length: count }, (_, i) => ({ start: iso((count - i) * 10), samples: 10, dns_ms_avg: null, https_ms_max: null })) });
    expect(describeHistory(filled(1, 0), "24 hours")).toBe("Home Radar has only just started checking. Come back tomorrow for a full day.");
    expect(describeHistory(filled(6, 100), "24 hours")).toBe("Home Radar has checks for about 1 hour of the last 24 hours. Your internet was available 100% of that time.");
    expect(describeHistory(filled(130, 99.44), "24 hours")).toBe("Your internet was available 99.4% of the last 24 hours.");
  });
  it("describes empty history", () => {
    expect(describeHistory({ buckets: [] }, "24 hours")).toMatch(/No internet checks/);
  });
});
