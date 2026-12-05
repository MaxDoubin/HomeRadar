export const mockDevices = [
  { id: "d1", device_type: "phone", is_authorized: 1, trust_score: 98, hostname: "Max's iPhone", vendor: "Apple", ip: "192.168.1.12", mac: "00:11:22:33:44:55", last_seen: new Date().toISOString(), fingerprint_confidence: 0.99 },
  { id: "d2", device_type: "computer", is_authorized: 1, trust_score: 95, hostname: "MacBook Pro", vendor: "Apple", ip: "192.168.1.15", mac: "aa:bb:cc:dd:ee:ff", last_seen: new Date().toISOString(), fingerprint_confidence: 0.95 },
  { id: "d3", device_type: "smart_tv", is_authorized: 1, trust_score: 75, hostname: "Living Room TV", vendor: "Samsung", ip: "192.168.1.20", mac: "11:22:33:44:55:66", last_seen: new Date(Date.now() - 3600000).toISOString(), fingerprint_confidence: 0.85 },
  { id: "d4", device_type: "iot_camera", is_authorized: 0, trust_score: 45, hostname: "Unknown Camera", vendor: "Generic", ip: "192.168.1.35", mac: "66:77:88:99:aa:bb", last_seen: new Date().toISOString(), fingerprint_confidence: 0.60 },
];

export const mockAlerts = [
  { id: "a1", severity: "critical", title: "Suspicious Traffic Blocked", description: "Camera attempted to contact a known malware domain.", created_at: new Date(Date.now() - 7200000).toISOString() },
  { id: "a2", severity: "warning", title: "New Device Discovered", description: "An unknown IoT Camera joined the network.", created_at: new Date(Date.now() - 86400000).toISOString() },
];

let demoAlertCounter = 0;

export const mockTraffic = {
  queries: 12453,
  blocked: 142,
  bytes_sent: 10485760,
  bytes_received: 52428800,
  timeline: [
    { queries: 400, blocked: 5 },
    { queries: 500, blocked: 10 },
    { queries: 450, blocked: 2 },
    { queries: 600, blocked: 15 },
    { queries: 550, blocked: 8 },
    { queries: 700, blocked: 12 },
    { queries: 800, blocked: 20 },
    { queries: 650, blocked: 5 },
    { queries: 900, blocked: 25 },
    { queries: 850, blocked: 18 },
    { queries: 750, blocked: 10 },
    { queries: 950, blocked: 12 },
  ],
  top_domains: [
    { domain: "google.com", count: 4500 },
    { domain: "apple.com", count: 3200 },
    { domain: "netflix.com", count: 2100 },
    { domain: "telemetry.samsung.com", count: 850 },
    { domain: "malware-c2.bad", count: 142 },
  ]
};

export const mockStatus = {
  security_score: 82,
  open_alert_count: mockAlerts.length,
  device_count: mockDevices.length,
  blocklist_domains: 154231
};

export async function handleDemoApi(path, options = {}) {
  const method = options.method || "GET";

  await new Promise(r => setTimeout(r, 400)); // simulate network delay

  if (path === "/dashboard") {
    return { status: mockStatus, devices: mockDevices, alerts: mockAlerts, traffic: mockTraffic };
  }

  if (path === "/setup") {
    if (method === "GET") return { complete: true };
    if (method === "POST") return {};
  }

  if (path.startsWith("/devices/")) {
    const id = path.split("/")[2];
    const device = mockDevices.find(d => d.id === id) || mockDevices[0];

    if (path.endsWith("/trust")) {
      return { reasons: ["Valid DHCP request", "Known manufacturer", "No suspicious traffic patterns"] };
    }
    if (path.endsWith("/traffic?limit=30")) {
      return [
        { id: "t1", domain: "apple.com", was_blocked: false },
        { id: "t2", domain: "icloud.com", was_blocked: false },
        { id: "t3", domain: "tracker.bad", was_blocked: true },
      ];
    }
    if (path.includes("/traffic/timeseries")) {
      const base = 20000 + (device.id.charCodeAt(0) % 5) * 15000;
      const buckets = Array.from({ length: 24 }, (_, i) => ({
        bucket: new Date(Date.now() - (23 - i) * 3600000).toISOString(),
        bytes_sent: Math.round(base * (0.4 + Math.random() * 0.8)),
        bytes_received: Math.round(base * 2 * (0.4 + Math.random() * 0.8)),
      }));
      return { hours: 24, buckets };
    }
    if (path.endsWith("/policy")) {
      if (method === "GET") return { internet_enabled: true, block_start: null, block_end: null, blocked_domains: [] };
      if (method === "PUT") return JSON.parse(options.body);
    }
    if (path.endsWith("/findings")) {
      if (device.device_type === "iot_camera") {
        return [{ id: "f1", severity: "critical", title: "Default Password", description: "Device appears to be using factory credentials.", recommendation: "Log in and change the administrator password immediately." }];
      }
      return [];
    }
    if (path.endsWith("/authorization") && method === "PATCH") {
      const { state } = JSON.parse(options.body);
      device.is_authorized = state;
      return device;
    }
  }

  if (path.startsWith("/alerts/") && method === "PATCH") {
    const id = path.split("/")[2];
    const index = mockAlerts.findIndex(a => a.id === id);
    if (index > -1) mockAlerts.splice(index, 1);
    mockStatus.open_alert_count = mockAlerts.length;
    return {};
  }

  if (path === "/scan" && method === "POST") {
    return {};
  }

  if (path === "/demo/simulate-attack" && method === "POST") {
    const { kind } = JSON.parse(options.body || "{}");
    demoAlertCounter += 1;
    const device = mockDevices[demoAlertCounter % mockDevices.length];
    const alert = kind === "malicious_dns"
      ? {
          id: `demo-${demoAlertCounter}`,
          severity: "critical",
          title: `Suspicious connection: 203.0.113.${10 + (demoAlertCounter % 240)}`,
          description: `${device.ip} contacted 203.0.113.${10 + (demoAlertCounter % 240)}; demo confidence 98%. (Simulated for demonstration.)`,
          created_at: new Date().toISOString(),
        }
      : {
          id: `demo-${demoAlertCounter}`,
          severity: "critical",
          title: "Wi-Fi Deauthentication Attack Detected",
          description: `Detected 14 deauth frames from MAC ${device.mac}. This may be a Flipper Zero or similar tool attempting to disconnect devices. (Simulated for demonstration.)`,
          created_at: new Date().toISOString(),
        };
    mockAlerts.unshift(alert);
    mockStatus.open_alert_count = mockAlerts.length;
    return { alert_id: alert.id, kind: kind || "deauth" };
  }

  if (path === "/settings") {
    if (method === "GET") return { household_name: "Demo Home", digest_email: "demo@example.com", dns_upstream: "1.1.1.1", notifications_enabled: false };
    if (method === "PATCH") return JSON.parse(options.body);
  }

  if (path === "/health") {
    return { status: "healthy", database: "Connected", disk: { free_percent: 84 }, dns: { enabled: true }, warnings: [] };
  }

  if (path === "/backups") {
    if (method === "GET") return { backups: [{ name: "backup-2023-01-01.tar.gz" }] };
    if (method === "POST") return {};
  }

  if (path === "/pair/start" && method === "POST") {
    return { code: "123456", expires_in: 300 };
  }

  if (path === "/pair/regenerate" && method === "POST") {
    return { token: "demo-token-" + Date.now() };
  }

  if (path === "/pair/local-token") {
    return { token: "demo-token" };
  }

  const overhaul = handleOverhaulDemoApi(path, method, options);
  if (overhaul !== undefined) return overhaul;

  throw new Error(`Demo API not implemented for ${method} ${path}`);
}

// ---------------------------------------------------------------------------
// Demo responses for the post-overhaul endpoints (protection, internet health,
// router checkup, privacy, timeline, DNS tools, people). Shapes mirror the
// backend route modules in backend/api/.
// ---------------------------------------------------------------------------

const DEMO_LAN_IP = "192.168.1.2";
const DEMO_GATEWAY_IP = "192.168.1.1";
const ago = (ms) => new Date(Date.now() - ms).toISOString();
const MIN = 60000;
const HOUR = 3600000;
const DAY = 86400000;
const parseBody = (options) => {
  try { return JSON.parse(options.body || "{}") || {}; } catch { return {}; }
};

const demoRetention = { traffic_days: 30, alert_days: 180, health_days: 14 };
const demoSafesearch = { enabled: true, youtube_restricted: "moderate", devices: [{ device_id: "d3", safesearch: true, youtube_restricted: "strict" }] };
const demoBypass = { block_canaries: true, block_public_doh: false, detect_encrypted_dns: true };
const demoAllowlist = {
  household: [
    { id: 1, domain: "school-portal.example.org", scope: "household", device_id: null, expires_at: null, remaining_seconds: null, threat_confirmed: false, note: "Homework site", created_at: ago(5 * DAY) },
  ],
  devices: [
    { id: 2, domain: "ads.streaming-partner.example.com", scope: "device", device_id: "d3", expires_at: new Date(Date.now() + 2 * HOUR).toISOString(), remaining_seconds: 7200, threat_confirmed: false, note: null, created_at: ago(HOUR) },
  ],
};
let demoAllowCounter = 2;
const demoPeople = [
  { id: 1, name: "Max", emoji: "🧑", color: "#3b82f6", role: "adult", created_at: ago(30 * DAY), updated_at: ago(2 * DAY), schedule: { school_start: null, school_end: null, weekend_start: null, weekend_end: null }, paused: false, paused_until: null, paused_indefinitely: false, device_ids: ["d1", "d2"] },
  { id: 2, name: "Ava", emoji: "🦄", color: "#ec4899", role: "child", created_at: ago(30 * DAY), updated_at: ago(DAY), schedule: { school_start: "21:00", school_end: "07:00", weekend_start: "22:30", weekend_end: "08:00" }, paused: false, paused_until: null, paused_indefinitely: false, device_ids: ["d3"] },
];
const DEMO_THREAT_DOMAINS = ["malware-update.example.net", "tracker.bad"];
const DEMO_TRACKER_DOMAINS = ["doubleclick.net", "ads.example.com", "analytics.tracker.example"];

function demoProtectionStatus() {
  const devices = mockDevices.map((d) => ({
    device_id: d.id,
    name: d.hostname,
    ip: d.ip,
    coverage: d.id === "d4" ? "not_covered" : "covered",
    last_query_at: d.id === "d4" ? null : ago(2 * MIN),
  }));
  const covered = devices.filter((d) => d.coverage === "covered").length;
  return {
    protected_devices: covered,
    total_devices: devices.length,
    dns_filtering_enabled: true,
    dns: { listening: true, listen: "0.0.0.0:53", answering: true },
    lan_ip: DEMO_LAN_IP,
    headline: `${covered} of your ${devices.length} devices are protected. The rest still need to be pointed at Home Radar.`,
    level: "partial",
    devices,
  };
}

function demoProtectionSetup() {
  const ip = DEMO_LAN_IP;
  return {
    lan_ip: ip,
    recommended_dns: ip,
    dns_port: 53,
    port_note: null,
    router_steps: [
      "Open your router's settings page (often 192.168.0.1 or 192.168.1.1) and sign in.",
      "Find the DNS settings. They are usually under Internet, WAN, LAN or DHCP.",
      `Set the primary DNS server to ${ip}. Leave the second DNS box empty, because a second server lets devices skip Home Radar.`,
      "Save, then restart your devices (or turn Wi-Fi off and on) so they pick up the change.",
      "Come back to this page and run the self-test to confirm it works.",
    ],
    os_steps: {
      windows: ["Open Settings, then Network & internet, then Wi-Fi (or Ethernet) and your network.", "Next to DNS server assignment choose Edit, then Manual, and turn on IPv4.", `Enter ${ip} as the Preferred DNS and save.`],
      macos: ["Open System Settings, then Network, and choose Wi-Fi (or Ethernet), then Details.", "Choose DNS and click the plus button.", `Add ${ip}, remove other entries, and click OK.`],
      ios: ["Open Settings, then Wi-Fi, and tap the (i) next to your network.", "Tap Configure DNS, choose Manual, and remove the existing servers.", `Add ${ip} and tap Save.`],
      android: ["Open Settings, then Network & internet, then Wi-Fi, and tap the gear next to your network.", "Tap Edit, then Advanced options, and change IP settings to Static.", `Enter ${ip} as DNS 1, leave DNS 2 empty, and save. Also turn off Private DNS in Settings if it is on.`],
      chromeos: ["Open Settings, then Network, and select your Wi-Fi network.", "Open Network, then Name servers, and choose Custom name servers.", `Enter ${ip} as the first server and clear the others.`],
      game_consoles: ["Open the console's network settings and choose to set up the connection manually.", "Keep IP settings on Automatic and choose Manual for DNS.", `Enter ${ip} as the primary DNS, leave the secondary blank or repeat the same address, and test the connection.`],
    },
    isp_notes: [
      {
        title: "Cox Panoramic and other ISP gateways that lock DNS",
        note: "Gateways such as the Cox Panoramic Wifi gateway often don't let you change the DNS servers they hand out. Home Radar can't override that from here. You still have honest options:",
        alternatives: [
          "Set the DNS by hand on each device (see the steps for Windows, Mac, phones and consoles). This works with any gateway, but you have to do it per device.",
          "Put the gateway into bridge mode (sometimes called IP passthrough) and use your own router, where you can set DNS.",
          "Or plug your own router into the gateway and join your devices to the new router.",
        ],
      },
    ],
  };
}

function demoOutages() {
  const mk = (id, kind, cause, startedAgo, seconds, causeText, summary) => ({
    id, kind, cause,
    started_at: ago(startedAgo),
    ended_at: ago(startedAgo - seconds * 1000),
    detail: null,
    alert_id: null,
    duration_seconds: seconds,
    ongoing: false,
    cause_text: causeText,
    summary,
  });
  return [
    mk(3, "slowdown", "slow", 9 * HOUR, 420, "Your connection was responding much more slowly than usual.", "Your internet was slow for 7 minutes yesterday evening"),
    mk(2, "outage", "isp", 2 * DAY, 780, "The router was reachable, so the problem was likely your internet provider.", "Your internet was down for 13 minutes two days ago"),
    mk(1, "outage", "gateway", 5 * DAY, 95, "The router could not be reached, so the problem is likely the router, Wi-Fi or power.", "Your internet was down for 1 minute earlier this week"),
  ];
}

function demoHealthStatus(checkedAgo = 45000) {
  return {
    status: "online",
    headline: "Your internet is working normally.",
    last_checked_at: ago(checkedAgo),
    gateway: { ip: DEMO_GATEWAY_IP, ok: true, ms: 2.1 },
    dns: { ok: true, ms: 18.4, upstreams: [{ server: "1.1.1.1", ok: true, ms: 18.4 }, { server: "9.9.9.9", ok: true, ms: 24.9 }] },
    https: { ok: true, ms: 86.0 },
    open_outage: null,
  };
}

function demoHealthHistory(range) {
  const key = range === "7d" ? "7d" : "24h";
  const span = key === "7d" ? 7 * DAY : DAY;
  const count = 48;
  const bucketMs = span / count;
  const buckets = Array.from({ length: count }, (_, i) => {
    const dip = i === 17 || i === 31; // two visible wobbles
    const dns = 16 + ((i * 7) % 11) + (dip ? 60 : 0);
    const web = 80 + ((i * 13) % 35) + (dip ? 240 : 0);
    return {
      start: ago(span - i * bucketMs),
      samples: key === "7d" ? 210 : 30,
      availability_pct: dip ? 86.7 : 100,
      gateway_ms_avg: 2 + (i % 4) * 0.3,
      dns_ms_avg: dns, dns_ms_min: dns - 6, dns_ms_max: dns + 14,
      https_ms_avg: web, https_ms_min: web - 22, https_ms_max: web + 61,
    };
  });
  return { range: key, bucket_seconds: Math.round(bucketMs / 1000), availability_pct: 99.4, buckets };
}

function demoRouterCheckup(checkedAgo = 3 * HOUR) {
  const steps = `1. Open a browser and go to http://${DEMO_GATEWAY_IP}.\n2. Sign in with your router's admin password.\n`;
  return {
    checked_at: ago(checkedAgo),
    gateway_ip: DEMO_GATEWAY_IP,
    gateway_device_id: null,
    admin_page: { http: true, https: false, title: "Router Login" },
    upnp: {
      enabled: true,
      mappings: [{ protocol: "TCP", external_port: 8554, internal_ip: "192.168.1.35", internal_port: 554, description: "IPCam RTSP", risk: "critical", device_id: "d4" }],
    },
    findings: [
      { key: "router-upnp-mapping-tcp-8554", severity: "critical", title: "Port 8554 is open to the internet for Unknown Camera", description: "Your router forwards TCP port 8554 from the internet to Unknown Camera (port 554). Anyone on the internet can try to reach that device.", recommendation: `${steps}3. Look for 'Port Forwarding', 'Virtual Server' or 'UPnP' menus.\n4. Remove the rule for port 8554 unless you set it up on purpose.`, evidence: "TCP 8554 -> 192.168.1.35:554 (IPCam RTSP)" },
      { key: "router-admin-http-only", severity: "warning", title: "Router admin page is not encrypted", description: "Your router's settings page only works over plain HTTP, so anyone on your Wi-Fi could read the admin password when you sign in.", recommendation: `${steps}3. Look for a menu called 'Administration', 'Management' or 'Remote management'.\n4. Turn on HTTPS for the admin page if the option exists.`, evidence: `http://${DEMO_GATEWAY_IP} answered; https did not` },
      { key: "router-upnp-enabled", severity: "info", title: "UPnP is turned on", description: "UPnP is on; apps can open holes in your firewall without asking. That is convenient for games, but malware or a camera can use it to expose itself to the internet.", recommendation: `${steps}3. Look for a menu called 'UPnP', 'Advanced' or 'NAT'.\n4. Turn UPnP off unless a game console or app needs it.`, evidence: "UPnP gateway answered with 1 port mapping" },
    ],
    summary: "Your router has 3 things worth a look, including 1 port open to the internet.",
    all_clear: false,
  };
}

function demoConnections() {
  const connections = [
    { id: "blocklist-1", name: "Ad and tracker blocklist (raw.githubusercontent.com)", kind: "blocklist_download", destination: "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts", purpose: "Downloads a public list of known ad, tracker and malware websites so Home Radar can block them.", enabled: true, last_used_at: ago(6 * HOUR), data_sent: "Nothing about you or your devices. It is a plain download of a public file.", how_to_disable: "Turn off automatic blocklist updates in Settings." },
    { id: "cisa-kev", name: "CISA known-exploited vulnerabilities catalog", kind: "vulnerability_catalog", destination: "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json", purpose: "Downloads the US government list of security flaws that criminals are actively using, to flag risky devices.", enabled: true, last_used_at: ago(3 * DAY), data_sent: "Nothing about you or your devices. It is a plain download, and only when you ask for an update.", how_to_disable: "Don't press 'update' on the vulnerability catalog, or set HOMERADAR_CISA_KEV_URL to an empty value." },
    { id: "abuseipdb", name: "AbuseIPDB reputation check", kind: "threat_lookup", destination: "api.abuseipdb.com", purpose: "Asks a reputation service whether an internet address your devices talked to is known to be malicious.", enabled: false, last_used_at: null, data_sent: "Only the outside internet address being checked. Never your devices, names or traffic history.", how_to_disable: "Remove HOMERADAR_ABUSEIPDB_API_KEY. Without a key this lookup never happens." },
    { id: "smtp-digest", name: "Weekly email digest", kind: "email", destination: "not configured", purpose: "Sends your weekly security summary to the email address you chose, through your own mail provider.", enabled: false, last_used_at: null, data_sent: "The digest email: counts of devices and alerts. It goes to your mail provider and the recipient only.", how_to_disable: "Clear HOMERADAR_SMTP_HOST. No digest email is sent without it." },
    { id: "health-https-probe", name: "Internet connection test", kind: "health_probe", destination: "https://www.gstatic.com/generate_204", purpose: "Quickly loads a tiny web page to check that your internet is working.", enabled: true, last_used_at: ago(45000), data_sent: "A normal empty web request. Nothing about your devices.", how_to_disable: "Set HOMERADAR_HEALTH_PROBE_ENABLED=false (or turn off the whole health check)." },
    { id: "dns-upstream-1", name: "Upstream DNS server (1.1.1.1)", kind: "dns_upstream", destination: "1.1.1.1:53", purpose: "Looks up the address of websites your devices visit, when Home Radar doesn't already know the answer.", enabled: true, last_used_at: ago(20000), data_sent: "The website name being looked up (for example example.com). Not which device asked.", how_to_disable: "Change the DNS server in Settings. DNS lookups need some upstream server to work." },
  ];
  const enabled = connections.filter((c) => c.enabled).length;
  return {
    connections,
    summary: {
      total: connections.length,
      enabled,
      disabled: connections.length - enabled,
      text: `Home Radar can make ${connections.length} kinds of outside connection; ${enabled} are switched on right now.`,
    },
  };
}

function demoRetentionPayload() {
  return {
    ...demoRetention,
    bounds: { traffic_days: { min: 1, max: 365 }, alert_days: { min: 7, max: 730 }, health_days: { min: 1, max: 90 } },
    defaults: { traffic_days: 30, alert_days: 180, health_days: 14 },
  };
}

const DEMO_KIND_GROUPS = {
  devices: ["new_device"], access: ["approval", "block", "pending"], alerts: ["alert_raised", "alert_resolved"],
  protection: ["protection_change"], pauses: ["pause"], threats: ["threat_blocked"], scores: ["score_change"], other: ["activity"],
};

function demoTimelineItems() {
  const item = (id, msAgo, kind, severity, title, detail, deviceId, meta = {}) => {
    const device = mockDevices.find((d) => d.id === deviceId);
    return { id, ts: ago(msAgo), kind, severity, title, detail, device_id: deviceId || null, device_name: device ? device.hostname : null, meta };
  };
  return [
    item("threat:412", 2 * HOUR, "threat_blocked", "critical", "Unknown Camera was stopped from reaching a dangerous website", "malware-update.example.net is on a list of known malware sites.", "d4", { domain: "malware-update.example.net", count: 6 }),
    item("alert:a1", 2 * HOUR + 5 * MIN, "alert_raised", "critical", "Suspicious Traffic Blocked", "Camera attempted to contact a known malware domain.", "d4", { alert_id: "a1" }),
    item("event:88", 7 * HOUR, "pause", "info", "Ava's internet was paused", "Paused for 30 minutes at dinner time.", "d3", { person_id: 2, minutes: 30 }),
    item("event:85", 14 * HOUR, "protection_change", "info", "SafeSearch was turned on", "Search engines now hide explicit results for the whole household.", null, { setting: "safesearch_enabled" }),
    item("event:80", DAY - 2 * MIN, "pending", "notice", "Unknown Camera is waiting for your approval", "It has limited access until you approve or block it.", "d4"),
    item("event:81", DAY, "new_device", "notice", "Unknown Camera joined your network", "A new device showed up. Check that you recognise it.", "d4"),
    item("score:57", 2 * DAY, "score_change", "notice", "Living Room TV's trust score dropped from 88 to 75", "It contacted more advertising services than usual.", "d3", { from: 88, to: 75 }),
    item("event:64", 3 * DAY, "approval", "info", "MacBook Pro was approved", "You marked this device as trusted.", "d2"),
    item("alert:r9", 4 * DAY, "alert_resolved", "info", "Alert resolved: Router admin page is not encrypted", "You marked this as handled.", null, { alert_id: "r9" }),
    item("event:52", 6 * DAY, "activity", "info", "Blocklists were updated", "154,231 known bad websites are now blocked.", null),
  ];
}

function demoTimeline(params) {
  let items = demoTimelineItems();
  const kind = params.get("kind");
  if (kind) {
    const wanted = new Set(kind.split(",").flatMap((k) => DEMO_KIND_GROUPS[k.trim()] || [k.trim()]));
    items = items.filter((i) => wanted.has(i.kind));
  }
  const deviceId = params.get("device_id");
  if (deviceId) items = items.filter((i) => String(i.device_id) === deviceId);
  const personId = params.get("person_id");
  if (personId) {
    const person = demoPeople.find((p) => String(p.id) === personId);
    items = items.filter((i) => person && person.device_ids.includes(i.device_id));
  }
  const limit = Math.max(1, Number(params.get("limit")) || 50);
  return { items: items.slice(0, limit), limit, next_cursor: null, prev_cursor: null, has_more: false };
}

function demoWeeklySummary(format) {
  const summary = {
    period: { start: ago(7 * DAY), end: ago(0) },
    counts: { new_devices: 1, approvals: 1, blocks: 0, alerts_raised: 2, alerts_resolved: 1, threats_stopped: 6, trackers_blocked: 1284, protection_changes: 1, pauses: 3, score_changes: 1 },
    highlights: [
      "Home Radar stopped 6 dangerous connections. Most came from Unknown Camera.",
      "1 new device joined your network: Unknown Camera.",
      "1,284 ad and tracking requests were blocked.",
    ],
    headline: "6 dangerous connections stopped this week, and 1 new device joined.",
  };
  if (format === "text") {
    summary.text = [`Your week with Home Radar`, "", summary.headline, "", ...summary.highlights.map((h) => `- ${h}`)].join("\n");
  }
  return summary;
}

function demoImpact() {
  return {
    threats_stopped: { value: 37, label: "37 dangerous connections stopped before they could reach your devices" },
    trackers_blocked: { value: 18452, label: "18452 ad and tracking requests blocked to protect your privacy" },
    devices_protected: { value: mockDevices.length, label: `${mockDevices.length} devices watched over on your network` },
    days_protected: { value: 42, label: "Protecting your home for 42 days" },
    since: ago(42 * DAY),
  };
}

const demoCleanDomain = (raw) => String(raw || "").trim().toLowerCase().replace(/^[a-z]+:\/\//, "").split("/")[0].replace(/\.$/, "");
const demoMatches = (domain, list) => list.find((d) => domain === d || domain.endsWith(`.${d}`));

function demoDnsCheck(params) {
  const domain = demoCleanDomain(params.get("domain"));
  if (!domain || !domain.includes(".")) throw new Error("That doesn't look like a website address. Try something like example.com.");
  const deviceId = params.get("device_id") || null;
  const base = { domain, device_id: deviceId, blocked: false, category: null, reason: null, source_list: null, matched_rule: null, overridable: false, needs_confirm: false, allowed_by: null };
  const allowed = [...demoAllowlist.household, ...demoAllowlist.devices.filter((e) => e.device_id === deviceId)].find((e) => demoMatches(domain, [e.domain]));
  if (allowed) return { ...base, allowed_by: allowed.scope === "device" ? "device allowlist" : "household allowlist", matched_rule: allowed.domain };
  const threat = demoMatches(domain, DEMO_THREAT_DOMAINS);
  if (threat) return { ...base, blocked: true, category: "threat", reason: "on a list of known malware, phishing or scam sites", source_list: "URLhaus malware list", matched_rule: threat, overridable: true, needs_confirm: true };
  const tracker = demoMatches(domain, DEMO_TRACKER_DOMAINS);
  if (tracker) return { ...base, blocked: true, category: "ads_trackers", reason: "on an ad and tracker blocklist", source_list: "StevenBlack hosts", matched_rule: tracker, overridable: true };
  return base;
}

function demoDnsAllow(body) {
  const domain = demoCleanDomain(body.domain);
  if (!domain || !domain.includes(".")) throw new Error("That doesn't look like a website address. Try something like example.com.");
  const scope = body.scope || "household";
  if (scope !== "household" && scope !== "device") throw new Error("Choose whether to allow this for the whole household or one device.");
  if (scope === "device" && body.device_id == null) throw new Error("Pick which device this should be allowed for.");
  const threat = Boolean(demoMatches(domain, DEMO_THREAT_DOMAINS));
  if (threat && !body.confirm_threat) {
    throw new Error(`${domain} is on a list of known malware, phishing or scam sites. Only allow it if you are sure it is safe, by confirming that you understand the risk.`);
  }
  const minutes = body.minutes == null ? null : Number(body.minutes);
  demoAllowCounter += 1;
  const entry = {
    id: demoAllowCounter, domain, scope,
    device_id: scope === "device" ? body.device_id : null,
    expires_at: minutes ? new Date(Date.now() + minutes * MIN).toISOString() : null,
    remaining_seconds: minutes ? minutes * 60 : null,
    threat_confirmed: threat && Boolean(body.confirm_threat),
    note: body.note ?? null,
    created_at: ago(0),
  };
  const bucket = scope === "device" ? demoAllowlist.devices : demoAllowlist.household;
  const existing = bucket.findIndex((e) => e.domain === domain && e.device_id === entry.device_id);
  if (existing > -1) bucket.splice(existing, 1);
  bucket.push(entry);
  return entry;
}

function demoBypassState() {
  return {
    ...demoBypass,
    canary_default_reason: "You chose this setting.",
    canaries: ["use-application-dns.net", "mask.icloud.com", "mask-h2.icloud.com"],
    resolvers: { count: 6, list: ["dns.google", "cloudflare-dns.com", "mozilla.cloudflare-dns.com", "one.one.one.one", "dns.quad9.net", "doh.opendns.com"] },
    devices_detected: [{ device_id: "d2", name: "MacBook Pro", last_seen: ago(5 * HOUR), domain: "mozilla.cloudflare-dns.com" }],
  };
}

// Returns undefined when the path is not one of the overhaul endpoints.
function handleOverhaulDemoApi(fullPath, method, options) {
  const [path, query = ""] = fullPath.split("?");
  const params = new URLSearchParams(query);

  if (path === "/protection/status" && method === "GET") return demoProtectionStatus();
  if (path === "/protection/setup" && method === "GET") return demoProtectionSetup();
  if (path === "/protection/self-test" && method === "POST") {
    return {
      ok: true,
      allowed_test: { name: "example.com", passed: true, detail: "A normal website looked up fine." },
      blocked_test: { name: "doubleclick.net", passed: true, detail: "A known bad website was blocked." },
      summary: "Filtering works: normal sites load and known bad sites are blocked.",
      filtering_enabled: true,
    };
  }

  if (path === "/internet-health/status" && method === "GET") return demoHealthStatus();
  if (path === "/internet-health/history" && method === "GET") return demoHealthHistory(params.get("range"));
  if (path === "/internet-health/outages" && method === "GET") {
    return demoOutages().slice(0, Math.max(1, Number(params.get("limit")) || 50));
  }
  if (path === "/internet-health/check" && method === "POST") return demoHealthStatus(0);

  if (path === "/router-checkup") {
    if (method === "GET") return demoRouterCheckup();
    if (method === "POST") return demoRouterCheckup(0);
  }

  if (path === "/privacy/connections" && method === "GET") return demoConnections();
  if (path === "/privacy/retention") {
    if (method === "PUT" || method === "PATCH") {
      const body = parseBody(options);
      const bounds = demoRetentionPayload().bounds;
      for (const key of Object.keys(demoRetention)) {
        if (Number.isFinite(Number(body[key])) && body[key] !== null) {
          demoRetention[key] = Math.min(bounds[key].max, Math.max(bounds[key].min, Math.round(Number(body[key]))));
        }
      }
    }
    if (["GET", "PUT", "PATCH"].includes(method)) return demoRetentionPayload();
  }

  if (path === "/timeline" && method === "GET") return demoTimeline(params);
  if (path === "/timeline/weekly-summary" && method === "GET") return demoWeeklySummary(params.get("format"));
  if (path === "/impact" && method === "GET") return demoImpact();

  if (path === "/dns/check" && method === "GET") return demoDnsCheck(params);
  if (path === "/dns/safesearch") {
    if (method === "PUT") {
      const body = parseBody(options);
      if (typeof body.enabled === "boolean") demoSafesearch.enabled = body.enabled;
      if (body.youtube_restricted != null) demoSafesearch.youtube_restricted = body.youtube_restricted;
    }
    if (method === "GET" || method === "PUT") return { ...demoSafesearch, devices: demoSafesearch.devices.map((d) => ({ ...d })) };
  }
  if (path === "/dns/bypass") {
    if (method === "PUT") {
      const body = parseBody(options);
      for (const key of Object.keys(demoBypass)) {
        if (typeof body[key] === "boolean") demoBypass[key] = body[key];
      }
    }
    if (method === "GET" || method === "PUT") return demoBypassState();
  }
  if (path === "/dns/allow") {
    if (method === "GET") return { household: demoAllowlist.household.map((e) => ({ ...e })), devices: demoAllowlist.devices.map((e) => ({ ...e })) };
    if (method === "POST") return demoDnsAllow(parseBody(options));
  }
  if (path.startsWith("/dns/allow/") && method === "DELETE") {
    const domain = demoCleanDomain(decodeURIComponent(path.slice("/dns/allow/".length)));
    const scope = params.get("scope") || "household";
    const deviceId = params.get("device_id") || null;
    const bucket = scope === "device" ? demoAllowlist.devices : demoAllowlist.household;
    const index = bucket.findIndex((e) => e.domain === domain && (scope !== "device" || String(e.device_id) === deviceId));
    if (index === -1) throw new Error(`${domain} isn't on the allowed list.`);
    bucket.splice(index, 1);
    return { removed: true, domain, scope, device_id: deviceId };
  }

  if (path === "/people" && method === "GET") {
    return demoPeople.map((p) => ({ ...p, schedule: { ...p.schedule }, device_ids: [...p.device_ids] }));
  }

  return undefined;
}

export function demoDashboardSocket(onSnapshot) {
  let interval;
  const socket = {
    close: () => clearInterval(interval),
    onmessage: null,
    onclose: null,
    onerror: null,
  };

  // Simulate connected by calling onmessage with a heartbeat/snapshot
  setTimeout(() => {
    interval = setInterval(() => {
      const payload = {
        type: "snapshot",
        traffic: { ...mockTraffic, queries: mockTraffic.queries + Math.floor(Math.random() * 5) }
      };

      if (socket.onmessage) {
        socket.onmessage({ data: JSON.stringify(payload) });
      }

      // Some original socket callers pass an onSnapshot callback directly.
      // Call it so live updates work.
      if (typeof onSnapshot === 'function') {
        onSnapshot(payload);
      }
    }, 5000);
  }, 100);

  return socket;
}
