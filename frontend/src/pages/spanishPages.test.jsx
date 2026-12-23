// Renders whole pages in Spanish, fed with the exact English sentences the backend
// writes, and checks that no everyday English words are left on screen. Device names,
// website names and technical values (addresses, setting names) are allowed through.
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("../api", () => ({ api: mocks.api, getStoredToken: () => "tok", tokenReady: async () => "tok" }));

import { setLanguage } from "../lib/i18n";
import { InternetHealth } from "./InternetHealth";
import { Privacy } from "./Privacy";
import { Timeline } from "./Timeline";

// Whole words only; \b would stop at an accent and find "not" inside "notó".
const ENGLISH = /(?<!\p{L})(the|your|you|and|is|are|was|were|this|that|with|not|yet|of|for|it|its|has been|have|can|from|to|on|at|new|check|checked|loading|settings|device|devices|alert|alerts|internet is|blocked|approved|open|turned|off)(?!\p{L})/iu;

// Every piece of text on the page, plus the labels screen readers announce.
function visibleText(container) {
  const labels = [...container.querySelectorAll("[aria-label], [title], [placeholder]")]
    .flatMap((node) => ["aria-label", "title", "placeholder"].map((name) => node.getAttribute(name)))
    .filter(Boolean);
  const texts = [];
  const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) if (walker.currentNode.textContent.trim()) texts.push(walker.currentNode.textContent.trim());
  return [...texts, ...labels];
}
// Names people or makers chose, and technical values, are not ours to translate.
const ALLOWED = [/Living room TV|Kids' tablet|Home Radar|Google/g, /HOMERADAR_[A-Z_]+(=false)?/g, /https?:\/\/\S+/g, /\b[\w.-]+\.(com|nl|gov)\b/g, /^TCP 8080 -> 192\.168\.1\.30:80 \(camera\)$/, /“(Administration|Management|Remote management|System|Password|UPnP|Advanced|NAT|Port Forwarding|Virtual Server)”/g, /\b(UPnP|HTTPS?|DNS|CISA|AbuseIPDB|JSON|ZIP|Wi-Fi|router|firewall|token|internet|apps?|ms|[AP]M)\b/g];
const strip = (text) => ALLOWED.reduce((out, pattern) => out.replace(pattern, ""), text);
const hasWords = (text) => /\p{L}{3,}/u.test(strip(text));

// Two checks: no everyday English word is on screen, and nothing with words in it
// reads exactly the same as it does on the English page (which would mean it was
// never translated). `englishTexts` comes from rendering the same page in English.
function leftoverEnglish(container, englishTexts = []) {
  const same = new Set(englishTexts);
  return visibleText(container).filter((text) => ENGLISH.test(strip(text)) || (same.has(text) && hasWords(text)));
}

async function renderBoth(element, ready) {
  setLanguage("en");
  const english = render(element);
  await ready();
  const englishTexts = visibleText(english.container);
  english.unmount();
  setLanguage("es");
  return { englishTexts, ...render(element) };
}

const now = Date.now();
const iso = (minAgo) => new Date(now - minAgo * 60000).toISOString();
const STEPS = "1. Open your router's admin page in a browser (often the address printed on the router's label).\n2. Sign in with your admin account.\n";

const health = {
  "/internet-health/status": { status: "offline", headline: "Your internet is down. Your router is fine, so your internet provider may have a problem.", last_checked_at: iso(1), gateway: { ip: "192.168.1.1", ok: true, ms: 2 }, dns: { ok: false, ms: null, upstreams: [{ upstream: "1.1.1.1", ok: false, ms: null }] }, https: { ok: false, ms: null }, open_outage: null },
  "/internet-health/history?range=24h": { range: "24h", bucket_seconds: 600, availability_pct: 91.2, buckets: [{ start: iso(60), samples: 10, availability_pct: 80, gateway_ms_avg: 3, dns_ms_avg: 40, dns_ms_min: 10, dns_ms_max: 90, https_ms_avg: 200, https_ms_min: 90, https_ms_max: 400 }] },
  "/internet-health/outages?limit=50": [
    { id: 1, kind: "outage", cause: "isp", started_at: iso(300), ended_at: iso(290), duration_seconds: 600, ongoing: false, cause_text: "The router was reachable, so the problem was likely your internet provider.", summary: "Your internet was down for 10 minutes at 3:05 PM" },
    { id: 2, kind: "outage", cause: "gateway", started_at: iso(30), ended_at: null, duration_seconds: 1800, ongoing: true, cause_text: "The router could not be reached, so the problem is likely the router, Wi-Fi or power.", summary: "Your internet has been down for 30 minutes, since 9:00 AM" },
    { id: 3, kind: "slowdown", cause: "slow", started_at: iso(900), ended_at: iso(830), duration_seconds: 4200, ongoing: false, cause_text: "Your connection was responding much more slowly than usual.", summary: "Your internet was slow for 1 hour 10 minutes starting at 6:00 PM" },
    { id: 4, kind: "outage", cause: "dns", started_at: iso(2000), ended_at: iso(1999), duration_seconds: 20, ongoing: false, cause_text: "Websites loaded but name lookups failed, so the DNS server you use was the problem. Switching to a different upstream DNS server in Settings may help.", summary: "Your internet was down for less than a minute at 1:00 AM" },
  ],
  "/router-checkup": { checked_at: iso(5), gateway_ip: "192.168.1.1", admin_page: {}, upnp: { enabled: true, mappings: [{}] }, all_clear: false,
    summary: "Needs attention soon: Found 4 thing(s) to look at on your router, including 1 port(s) open to the internet.",
    findings: [
      { key: "router-admin-http-only", severity: "warning", title: "Router admin page is not encrypted", description: "Your router's settings page only works over plain HTTP, so anyone on your Wi-Fi could read the admin password when you sign in.", recommendation: `${STEPS}3. Look for a menu called 'Administration', 'Management' or 'Remote management'.\n4. Turn on HTTPS for the admin page if the option exists.\n5. If there is no HTTPS option, check for a router firmware update, and only sign in from a trusted device.`, evidence: ["http://192.168.1.1/ answered; https://192.168.1.1/ did not"] },
      { key: "router-admin-default-login-page", severity: "info", title: "Router admin page looks like a standard login page", description: "Your router shows its standard vendor sign-in page. Home Radar never tries to sign in, but many routers ship with a well-known default admin password that attackers try first.", recommendation: `${STEPS}3. Find 'Administration', 'System' or 'Password' settings.\n4. Change the admin password to a long, unique one (not the one printed on the router).\n5. Save it in your password manager.`, evidence: [] },
      { key: "router-upnp-enabled", severity: "info", title: "UPnP is turned on", description: "UPnP is on; apps can open holes in your firewall without asking. That is convenient for games, but malware or a camera can use it to expose itself to the internet.", recommendation: `${STEPS}3. Look for a menu called 'UPnP', 'Advanced' or 'NAT'.\n4. Turn UPnP off unless a game console or app needs it.\n5. Save, then check that your games and apps still work.`, evidence: ["192.168.1.1 advertises an Internet Gateway Device"] },
      { key: "router-upnp-mapping-tcp-8080", severity: "critical", title: "Port 8080 is open to the internet for Living room TV", description: "Your router forwards TCP port 8080 from the internet to Living room TV (port 80). Anyone on the internet can try to reach that device.", recommendation: `${STEPS}3. Look for 'Port Forwarding', 'Virtual Server' or 'UPnP' menus.\n4. Delete the entry for port 8080 if you do not recognize it.\n5. Turn UPnP off so it does not come back, then restart the device.`, evidence: ["TCP 8080 -> 192.168.1.30:80 (camera)"] },
    ] },
};

const connection = (id, name, destination, purpose, data_sent, how_to_disable, enabled = true) => ({ id, name, destination, purpose, data_sent, how_to_disable, enabled, last_used_at: enabled ? iso(12) : null });
const privacy = {
  "/privacy/report": { totals: { dns_queries: 200, tracker_requests: 40, companies: 1, blocked_requests: 12 },
    top_companies: [{ company: "Google", category: "Advertising", devices: 2, requests: 40, blocked: 12 }],
    devices: [{ device_id: 1, name: "Living room TV", device_type: "tv", tracker_requests: 40, dns_queries: 200, companies: [{ company: "Google" }] }] },
  "/privacy/connections": { summary: { text: "Home Radar can make 7 kinds of outside connection; 3 are switched on right now." },
    connections: [
      connection("blocklist-1", "Ad and tracker blocklist (big.oisd.nl)", "https://big.oisd.nl/domainswild2", "Downloads a public list of known ad, tracker and malware websites so Home Radar can block them. Updated by itself regularly.", "Nothing about you or your devices. It is a plain download of a public file.", "Set HOMERADAR_LIST_DOWNLOADS=false. Home Radar then never downloads a list by itself; the update buttons still work.", false),
      connection("category-threat-1", "Malware & phishing list", "https://lists.example/tif.txt", "Downloads a public list of websites of this kind so Home Radar can block them. Downloaded once when missing. After that, only when you update by hand, or by the daily update timer of a Linux install.", "Nothing about you or your devices. It is a plain download of a public file.", "Set HOMERADAR_LIST_DOWNLOADS=false. Home Radar then never downloads a list by itself; the update buttons still work."),
      connection("cisa-kev", "CISA known-exploited vulnerabilities catalog", "https://www.cisa.gov/feeds/kev.json", "Downloads the US government list of security flaws that criminals are actively using, to flag risky devices.", "Nothing about you or your devices. It is a plain download, checked by itself about once a week.", "Set HOMERADAR_LIST_DOWNLOADS=false, or set HOMERADAR_CISA_KEV_URL to an empty value."),
      connection("abuseipdb", "AbuseIPDB reputation check", "api.abuseipdb.com", "Asks a reputation service whether an internet address your devices talked to is known to be malicious.", "Only the outside internet address being checked. Never your devices, names or traffic history.", "Remove HOMERADAR_ABUSEIPDB_API_KEY. Without a key this lookup never happens.", false),
      connection("smtp-digest", "Weekly email digest", "not configured", "Sends your weekly security summary to the email address you chose, through your own mail provider.", "The summary email: your security score, how many lookups were blocked, the names of new devices and the titles of recent alerts. It goes to your mail provider and the recipient only.", "In Settings, switch off the weekly email or clear the mail server.", false),
      connection("health-https-probe", "Internet connection test", "https://www.gstatic.com/generate_204", "Quickly loads a tiny web page to check that your internet is working.", "A normal empty web request. Nothing about your devices.", "Set HOMERADAR_HEALTH_PROBE_ENABLED=false (or turn off the whole health check)."),
      connection("dns-upstream-1", "Upstream DNS server (1.1.1.1)", "1.1.1.1:53", "Looks up the address of websites your devices visit, when Home Radar doesn't already know the answer.", "The website name being looked up (for example example.com). Not which device asked.", "Change the DNS server in Settings. DNS lookups need some upstream server to work."),
    ],
    never_sent: ["Your list of devices (the weekly email, if you turn it on, names the new ones)", "Your traffic history or which websites each device visited", "Your alerts, events or health history (the weekly email, if you turn it on, has the titles of recent alerts)", "Your pairing code or access token"] },
  "/privacy/retention": { traffic_days: 30, alert_days: 180, health_days: 14, bounds: { traffic_days: { min: 1, max: 365 }, alert_days: { min: 7, max: 730 }, health_days: { min: 1, max: 90 } }, defaults: { traffic_days: 30, alert_days: 180, health_days: 14 } },
};

const entry = (id, kind, title, detail, over = {}) => ({ id, ts: iso(id * 3), kind, severity: "info", title, detail, device_id: null, device_name: null, meta: {}, ...over });
const tv = { device_id: 4, device_name: "Living room TV" };
const timeline = { has_more: true, next_cursor: "c1", items: [
  entry(1, "new_device", "Living room TV joined your network", "A new device showed up. Check that you recognize it.", tv),
  entry(2, "approval", "Living room TV was approved", "You said this device is allowed on your network.", tv),
  entry(3, "block", "Living room TV was blocked", "This device can no longer use your internet connection.", tv),
  entry(4, "pending", "A device is waiting for approval", "It has not been approved yet.", { device_id: 9 }),
  entry(5, "alert_resolved", "An alert was marked as handled", "\"New device connected\" was resolved."),
  entry(6, "protection_change", "A protection setting changed", "Protection rules for this device were changed", tv),
  entry(7, "protection_change", "A protection setting changed", "Security notifications were turned off"),
  entry(8, "alert_raised", "New alert: New device connected", "Device (private address) joined the network at 192.0.2.1 (02:FC:00:00:00:05) and could not be identified yet.", { device: { custom_name: null, device_type: "unknown", vendor: "Private / randomized MAC", uses_private_address: true, display_name: "Device (private address)" } }),
  entry(9, "alert_raised", "New alert: Many Wi-Fi disconnect frames seen", "Simulated: 40 deauth frames in 10 seconds."),
  entry(10, "score_change", "Living room TV's safety score dropped to 60", "It dropped from 90 to 60.", tv),
  entry(11, "threat_blocked", "Stopped 3 dangerous connections from Living room TV", "Living room TV tried to reach a known-bad website 3 times this hour. Example: bad.example.com. It was blocked before it could cause harm.", tv),
  entry(12, "threat_blocked", "Stopped 1 dangerous connection", "A device tried to reach a known-bad website 1 time this hour. It was blocked before it could cause harm."),
] };

function serve(map) {
  mocks.api.mockImplementation(async (path) => {
    const key = Object.keys(map).find((prefix) => path === prefix || path.startsWith(`${prefix}?`));
    if (!key) throw new Error(`unmocked ${path}`);
    return map[key];
  });
}

beforeEach(() => { mocks.api.mockReset(); setLanguage("es"); });
afterEach(() => setLanguage("en"));

describe("pages in Spanish leave no English behind", () => {
  it("Internet health, with an outage and router findings", async () => {
    serve(health);
    const { container, englishTexts } = await renderBoth(<InternetHealth />, () => screen.findByRole("heading", { name: "UPnP is turned on" }));
    expect(await screen.findByRole("heading", { name: "Tu internet está caído" })).toBeInTheDocument();
    expect(await screen.findByText("Tu internet está caído. Tu router está bien, así que puede que tu proveedor de internet tenga un problema.")).toBeInTheDocument();
    expect(await screen.findByText("Tu internet estuvo caído durante 10 minutos, desde las 3:05 p.m.")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "El puerto 8080 está abierto hacia internet para Living room TV" })).toBeInTheDocument();
    expect(screen.getByText("Requiere atención pronto. Cosas por revisar en tu router: 4. Puertos abiertos hacia internet: 1.")).toBeInTheDocument();
    expect(leftoverEnglish(container, englishTexts)).toEqual([]);
  });

  it("Privacy and Your data, with the outside connections list", async () => {
    serve(privacy);
    const { container, englishTexts } = await renderBoth(<Privacy onNavigate={vi.fn()} />, async () => { await screen.findByText("Weekly email digest"); await screen.findByLabelText("Website lookups"); });
    expect(await screen.findByText(/Publicidad · 2\s+dispositivos/)).toBeInTheDocument();
    expect(await screen.findByText("Servidor DNS externo (1.1.1.1)")).toBeInTheDocument();
    expect(screen.getByText("Home Radar puede hacer 7 tipos de conexión externa. Activas en este momento: 3.")).toBeInTheDocument();
    expect(screen.getByText("sin configurar")).toBeInTheDocument();
    expect(screen.getByText("Tu código de vinculación ni tu token de acceso")).toBeInTheDocument();
    expect(await screen.findByLabelText("Consultas de sitios web")).toBeInTheDocument();
    expect(leftoverEnglish(container, englishTexts)).toEqual([]);
  });

  it("What happened, with every kind of entry", async () => {
    serve({ "/timeline": timeline });
    const { container, englishTexts } = await renderBoth(<Timeline onOpenDevice={vi.fn()} />, () => screen.findByText("Living room TV was approved"));
    expect(await screen.findByText("Living room TV se conectó a tu red")).toBeInTheDocument();
    expect(screen.getByText("Se bloqueó: Living room TV")).toBeInTheDocument();
    expect(screen.getByText("Alerta nueva: Se conectó un dispositivo nuevo")).toBeInTheDocument();
    expect(screen.getByText("Se detuvieron 3 conexiones peligrosas de Living room TV")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cargar más" })).toBeInTheDocument();
    expect(leftoverEnglish(container, englishTexts)).toEqual([]);
  });

  it("the same pages still read in English when the language is English", async () => {
    setLanguage("en");
    serve({ "/timeline": timeline });
    render(<Timeline onOpenDevice={vi.fn()} />);
    expect(await screen.findByText("Living room TV joined your network")).toBeInTheDocument();
    expect(screen.getByText("Device (private address) joined the network at 192.0.2.1 (02:FC:00:00:00:05) and could not be identified yet.")).toBeInTheDocument();
  });
});
