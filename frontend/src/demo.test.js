import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { handleDemoApi } from "./demo.js";

// handleDemoApi simulates network latency with a timer; skip it.
async function call(path, options) {
  const pending = handleDemoApi(path, options);
  pending.catch(() => {});
  await vi.advanceTimersByTimeAsync(500);
  return pending;
}
const send = (method, body) => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });
const isIso = (value) => typeof value === "string" && !Number.isNaN(Date.parse(value));

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("demo responses for overhaul endpoints", () => {
  it("GET /protection/status", async () => {
    const r = await call("/protection/status");
    expect(r).toEqual(expect.objectContaining({
      protected_devices: expect.any(Number), total_devices: expect.any(Number),
      dns_filtering_enabled: true, lan_ip: expect.any(String), headline: expect.any(String),
      dns: { listening: true, listen: expect.any(String), answering: true },
    }));
    expect(["protected", "partial", "unprotected", "off"]).toContain(r.level);
    expect(r.devices).toHaveLength(r.total_devices);
    expect(r.devices.filter((d) => d.coverage === "covered")).toHaveLength(r.protected_devices);
    for (const d of r.devices) {
      expect(Object.keys(d).sort()).toEqual(["coverage", "device_id", "ip", "last_query_at", "name"]);
    }
  });

  it("GET /protection/setup", async () => {
    const r = await call("/protection/setup");
    expect(r.recommended_dns).toBe(r.lan_ip);
    expect(r.dns_port).toBe(53);
    expect(r.port_note).toBeNull();
    expect(r.router_steps.length).toBeGreaterThan(2);
    expect(Object.keys(r.os_steps).sort()).toEqual(["android", "chromeos", "game_consoles", "ios", "macos", "windows"]);
    for (const steps of Object.values(r.os_steps)) expect(steps.every((s) => typeof s === "string")).toBe(true);
    expect(r.isp_notes[0]).toEqual({ title: expect.any(String), note: expect.any(String), alternatives: expect.any(Array) });
  });

  it("POST /protection/self-test", async () => {
    const r = await call("/protection/self-test", send("POST"));
    const test = { name: expect.any(String), passed: true, detail: expect.any(String) };
    expect(r).toEqual({ ok: true, allowed_test: test, blocked_test: test, summary: expect.any(String), filtering_enabled: true });
  });

  it("GET /internet-health/status and POST /internet-health/check", async () => {
    for (const r of [await call("/internet-health/status"), await call("/internet-health/check", send("POST"))]) {
      expect(["online", "degraded", "offline", "unknown"]).toContain(r.status);
      expect(r.headline).toEqual(expect.any(String));
      expect(isIso(r.last_checked_at)).toBe(true);
      expect(r.gateway).toEqual({ ip: expect.any(String), ok: true, ms: expect.any(Number) });
      expect(r.dns).toEqual({ ok: true, ms: expect.any(Number), upstreams: expect.any(Array) });
      expect(r.https).toEqual({ ok: true, ms: expect.any(Number) });
      expect(r).toHaveProperty("open_outage", null);
    }
  });

  it("GET /internet-health/history", async () => {
    for (const range of ["24h", "7d"]) {
      const r = await call(`/internet-health/history?range=${range}`);
      expect(r.range).toBe(range);
      expect(r.bucket_seconds).toBeGreaterThan(0);
      expect(r.availability_pct).toEqual(expect.any(Number));
      expect(r.buckets.length).toBeGreaterThan(10);
      for (const b of r.buckets) {
        expect(isIso(b.start)).toBe(true);
        for (const key of ["samples", "availability_pct", "gateway_ms_avg", "dns_ms_avg", "dns_ms_min", "dns_ms_max", "https_ms_avg", "https_ms_min", "https_ms_max"]) {
          expect(b[key]).toEqual(expect.any(Number));
        }
      }
    }
    expect((await call("/internet-health/history")).range).toBe("24h");
  });

  it("GET /internet-health/outages", async () => {
    const r = await call("/internet-health/outages?limit=50");
    expect(r.length).toBeGreaterThan(0);
    for (const o of r) {
      expect(["outage", "slowdown"]).toContain(o.kind);
      expect(["gateway", "isp", "dns", "slow"]).toContain(o.cause);
      expect(isIso(o.started_at) && isIso(o.ended_at)).toBe(true);
      expect(o).toEqual(expect.objectContaining({
        id: expect.any(Number), duration_seconds: expect.any(Number), ongoing: false,
        cause_text: expect.any(String), summary: expect.any(String),
      }));
    }
    expect(await call("/internet-health/outages?limit=1")).toHaveLength(1);
  });

  it("GET and POST /router-checkup", async () => {
    for (const r of [await call("/router-checkup"), await call("/router-checkup", send("POST"))]) {
      expect(isIso(r.checked_at)).toBe(true);
      expect(r).toEqual(expect.objectContaining({
        gateway_ip: expect.any(String), summary: expect.any(String), all_clear: expect.any(Boolean),
        admin_page: { http: expect.any(Boolean), https: expect.any(Boolean), title: expect.any(String) },
      }));
      expect(r).toHaveProperty("gateway_device_id");
      expect(r.upnp.enabled).toEqual(expect.any(Boolean));
      for (const m of r.upnp.mappings) {
        expect(m).toEqual(expect.objectContaining({
          protocol: expect.any(String), external_port: expect.any(Number),
          internal_ip: expect.any(String), internal_port: expect.any(Number), description: expect.any(String),
        }));
      }
      expect(r.findings.length).toBeGreaterThan(0);
      for (const f of r.findings) {
        expect(Object.keys(f).sort()).toEqual(["description", "evidence", "key", "recommendation", "severity", "title"]);
        expect(["critical", "warning", "info"]).toContain(f.severity);
      }
    }
  });

  it("GET /privacy/connections", async () => {
    const r = await call("/privacy/connections");
    expect(r.connections.length).toBeGreaterThan(0);
    for (const c of r.connections) {
      expect(Object.keys(c).sort()).toEqual(["data_sent", "destination", "enabled", "how_to_disable", "id", "kind", "last_used_at", "name", "purpose"]);
      expect(c.enabled).toEqual(expect.any(Boolean));
    }
    const enabled = r.connections.filter((c) => c.enabled).length;
    expect(r.summary).toEqual({ total: r.connections.length, enabled, disabled: r.connections.length - enabled, text: expect.any(String) });
  });

  it("GET and PUT /privacy/retention", async () => {
    const r = await call("/privacy/retention");
    const days = { traffic_days: expect.any(Number), alert_days: expect.any(Number), health_days: expect.any(Number) };
    const range = { min: expect.any(Number), max: expect.any(Number) };
    expect(r).toEqual({ ...days, defaults: days, bounds: { traffic_days: range, alert_days: range, health_days: range } });
    const updated = await call("/privacy/retention", send("PUT", { traffic_days: 7, health_days: 9999 }));
    expect(updated.traffic_days).toBe(7);
    expect(updated.health_days).toBe(updated.bounds.health_days.max);
    expect(updated.alert_days).toBe(r.alert_days);
    expect((await call("/privacy/retention")).traffic_days).toBe(7);
  });

  it("GET /timeline", async () => {
    const r = await call("/timeline?limit=50");
    expect(r).toEqual(expect.objectContaining({ limit: 50, next_cursor: null, prev_cursor: null, has_more: false }));
    expect(r.items.length).toBeGreaterThan(3);
    for (const i of r.items) {
      expect(Object.keys(i).sort()).toEqual(["detail", "device_id", "device_name", "id", "kind", "meta", "severity", "title", "ts"]);
      expect(isIso(i.ts)).toBe(true);
      expect(i.meta).toEqual(expect.any(Object));
    }
    const stamps = r.items.map((i) => Date.parse(i.ts));
    expect(stamps).toEqual([...stamps].sort((a, b) => b - a)); // newest first
    const threats = await call("/timeline?kind=threats");
    expect(threats.items.length).toBeGreaterThan(0);
    expect(threats.items.every((i) => i.kind === "threat_blocked")).toBe(true);
    const camera = await call("/timeline?device_id=d4&limit=2");
    expect(camera.items).toHaveLength(2);
    expect(camera.items.every((i) => i.device_id === "d4")).toBe(true);
  });

  it("GET /timeline/weekly-summary", async () => {
    const r = await call("/timeline/weekly-summary");
    expect(isIso(r.period.start) && isIso(r.period.end)).toBe(true);
    expect(Object.keys(r.counts).sort()).toEqual([
      "alerts_raised", "alerts_resolved", "approvals", "blocks", "new_devices",
      "pauses", "protection_changes", "score_changes", "threats_stopped", "trackers_blocked",
    ]);
    expect(Object.values(r.counts).every((n) => Number.isInteger(n))).toBe(true);
    expect(r.highlights.every((h) => typeof h === "string")).toBe(true);
    expect(r.headline).toEqual(expect.any(String));
    expect(r).not.toHaveProperty("text");
    expect((await call("/timeline/weekly-summary?format=text")).text).toEqual(expect.any(String));
  });

  it("GET /impact", async () => {
    const r = await call("/impact");
    const stat = { value: expect.any(Number), label: expect.any(String) };
    expect(r).toEqual({ threats_stopped: stat, trackers_blocked: stat, devices_protected: stat, days_protected: stat, since: expect.any(String) });
    expect(isIso(r.since)).toBe(true);
  });

  it("GET /dns/check", async () => {
    const keys = ["allowed_by", "blocked", "category", "device_id", "domain", "matched_rule", "needs_confirm", "overridable", "reason", "source_list"];
    const ok = await call("/dns/check?domain=Wikipedia.org");
    expect(Object.keys(ok).sort()).toEqual(keys);
    expect(ok).toEqual(expect.objectContaining({ domain: "wikipedia.org", blocked: false, category: null, overridable: false }));
    const tracker = await call("/dns/check?domain=stats.doubleclick.net&device_id=d1");
    expect(Object.keys(tracker).sort()).toEqual(keys);
    expect(tracker).toEqual(expect.objectContaining({ blocked: true, device_id: "d1", matched_rule: "doubleclick.net", overridable: true, needs_confirm: false }));
    const threat = await call("/dns/check?domain=tracker.bad");
    expect(threat).toEqual(expect.objectContaining({ blocked: true, category: "threat", needs_confirm: true }));
    await expect(call("/dns/check?domain=")).rejects.toThrow();
  });

  it("GET and PUT /dns/safesearch", async () => {
    const r = await call("/dns/safesearch");
    expect(r).toEqual({ enabled: expect.any(Boolean), youtube_restricted: expect.any(String), devices: expect.any(Array) });
    for (const d of r.devices) expect(Object.keys(d).sort()).toEqual(["device_id", "safesearch", "youtube_restricted"]);
    const updated = await call("/dns/safesearch", send("PUT", { enabled: !r.enabled }));
    expect(updated.enabled).toBe(!r.enabled);
    expect((await call("/dns/safesearch")).enabled).toBe(!r.enabled);
  });

  it("GET and PUT /dns/bypass", async () => {
    const r = await call("/dns/bypass");
    expect(r).toEqual({
      block_canaries: expect.any(Boolean), block_public_doh: expect.any(Boolean), detect_encrypted_dns: expect.any(Boolean),
      canary_default_reason: expect.any(String), canaries: expect.any(Array),
      resolvers: { count: expect.any(Number), list: expect.any(Array) }, devices_detected: expect.any(Array),
    });
    expect(r.resolvers.count).toBe(r.resolvers.list.length);
    for (const d of r.devices_detected) expect(Object.keys(d).sort()).toEqual(["device_id", "domain", "last_seen", "name"]);
    const updated = await call("/dns/bypass", send("PUT", { block_public_doh: !r.block_public_doh }));
    expect(updated.block_public_doh).toBe(!r.block_public_doh);
    expect(updated.block_canaries).toBe(r.block_canaries);
  });

  it("GET, POST and DELETE /dns/allow", async () => {
    const keys = ["created_at", "device_id", "domain", "expires_at", "id", "note", "remaining_seconds", "scope", "threat_confirmed"];
    const list = await call("/dns/allow");
    expect(Object.keys(list).sort()).toEqual(["devices", "household"]);
    for (const e of [...list.household, ...list.devices]) expect(Object.keys(e).sort()).toEqual(keys);
    expect(list.household.every((e) => e.scope === "household" && e.device_id === null)).toBe(true);
    expect(list.devices.every((e) => e.scope === "device" && e.device_id !== null)).toBe(true);

    const entry = await call("/dns/allow", send("POST", { domain: "ads.example.com", minutes: 30 }));
    expect(Object.keys(entry).sort()).toEqual(keys);
    expect(entry).toEqual(expect.objectContaining({ domain: "ads.example.com", scope: "household", remaining_seconds: 1800, threat_confirmed: false }));
    expect(isIso(entry.expires_at)).toBe(true);
    expect((await call("/dns/allow")).household.map((e) => e.domain)).toContain("ads.example.com");
    expect(await call("/dns/check?domain=ads.example.com")).toEqual(expect.objectContaining({ blocked: false, allowed_by: expect.any(String) }));

    await expect(call("/dns/allow", send("POST", { domain: "tracker.bad" }))).rejects.toThrow(/malware/);
    await expect(call("/dns/allow", send("POST", { domain: "x.example.com", scope: "device" }))).rejects.toThrow();

    expect(await call("/dns/allow/ads.example.com", send("DELETE"))).toEqual({ removed: true, domain: "ads.example.com", scope: "household", device_id: null });
    expect((await call("/dns/allow")).household.map((e) => e.domain)).not.toContain("ads.example.com");
  });

  it("GET /people", async () => {
    const r = await call("/people");
    expect(r.length).toBeGreaterThan(0);
    for (const p of r) {
      expect(Object.keys(p).sort()).toEqual([
        "color", "created_at", "device_ids", "emoji", "id", "name", "paused",
        "paused_indefinitely", "paused_until", "role", "schedule", "updated_at",
      ]);
      expect(Object.keys(p.schedule).sort()).toEqual(["school_end", "school_start", "weekend_end", "weekend_start"]);
      expect(p.device_ids).toEqual(expect.any(Array));
    }
  });

  it("still rejects unknown routes", async () => {
    await expect(call("/definitely-not-a-route")).rejects.toThrow(/not implemented/);
  });
});
