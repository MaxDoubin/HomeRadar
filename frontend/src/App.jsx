import React, { useEffect, useRef, useState } from "react";
import { api, dashboardSocket } from "./api";
import { DeviceIcon, Icon } from "./icons";
import { NAV } from "./lib/nav";
import { Alerts } from "./pages/Alerts";
import { DeviceDrawer } from "./pages/DeviceDrawer";
import { Devices } from "./pages/Devices";
import LiveView, { SCENARIOS } from "./pages/LiveView";
import { Overview } from "./pages/Overview";
import { Privacy } from "./pages/Privacy";
import { ReportCard } from "./pages/ReportCard";
import { SetupWizard } from "./pages/SetupWizard";
import { Settings } from "./pages/settings/Settings";
import { Traffic } from "./pages/Traffic";

// The app shell: dashboard data + live websocket, page routing, the demo story,
// new-alert notifications, and the chrome (sidebar, top bar, drawer, report, setup).
// Screens live in ./pages, shared pieces in ./components, ./hooks and ./lib.
const DEMO_STORY = SCENARIOS.map((scenario) => scenario.kind);
const STORY_DELAYS = [800, 9000, 7000];

export default function App() {
  const [page, setPage] = useState("Overview");
  const [data, setData] = useState({ status: {}, devices: [], alerts: undefined, traffic: {} });
  const [selected, setSelected] = useState(null);
  const [busy, setBusy] = useState(false);
  const [connected, setConnected] = useState(false);
  const [setupComplete, setSetupComplete] = useState(true);
  const [freshAlertIds, setFreshAlertIds] = useState(() => new Set());
  const [scanMessage, setScanMessage] = useState("");
  const [showReport, setShowReport] = useState(false);
  const [demoStory, setDemoStory] = useState({ running: false, step: 0, message: "" });
  const [liveEvent, setLiveEvent] = useState(null);
  const [demoKnownOff, setDemoKnownOff] = useState(false);
  const eventCounter = useRef(0);
  const storyTimer = useRef(null);
  const storyCancelled = useRef(false);
  useEffect(() => {
    storyCancelled.current = false;
    return () => { storyCancelled.current = true; clearTimeout(storyTimer.current); };
  }, []);
  useEffect(() => {
    document.documentElement.scrollTop = 0;
    document.body.scrollTop = 0;
  }, [page]);
  const seenAlerts = useRef(new Set());
  const alertsInitialized = useRef(false);
  const load = () => api("/dashboard").then(setData).catch(() => setConnected(false));
  useEffect(() => {
    load();
    api("/setup").then((result) => setSetupComplete(result.complete)).catch(() => {});
    let socket;
    let retry;
    const connect = () => {
      socket = dashboardSocket((snapshot) => { setData((current) => ({ ...current, ...snapshot, status: { ...current.status, ...snapshot.status } })); setConnected(true); });
      socket.onclose = () => { setConnected(false); retry = setTimeout(connect, 2500); };
      socket.onerror = () => socket.close();
    };
    connect();
    return () => { clearTimeout(retry); socket?.close(); };
  }, []);
  useEffect(() => {
    if (!data.alerts) return; // still the pre-fetch placeholder, not real data yet
    const fresh = [];
    for (const alert of data.alerts) {
      if (alertsInitialized.current && !seenAlerts.current.has(alert.id)) {
        fresh.push(alert.id);
        if ("Notification" in window && Notification.permission === "granted") {
          new Notification(`Home Radar: ${alert.title}`, { body: alert.description || "Open the dashboard for details." });
        }
      }
      seenAlerts.current.add(alert.id);
    }
    alertsInitialized.current = true;
    if (!fresh.length) return;
    // Kept fresh for a fixed window (not "until the next snapshot arrives"):
    // the live websocket re-sends a full snapshot every ~3s even when nothing
    // changed, which would otherwise clear the highlight almost immediately.
    setFreshAlertIds((current) => new Set([...current, ...fresh]));
    const timer = setTimeout(() => {
      setFreshAlertIds((current) => {
        const next = new Set(current);
        fresh.forEach((id) => next.delete(id));
        return next;
      });
    }, 8000);
    return () => clearTimeout(timer);
  }, [data.alerts]);
  const scan = async () => {
    setBusy(true);
    setScanMessage("");
    try {
      const result = await api("/scan", { method: "POST" });
      const count = result?.devices_found ?? 0;
      setScanMessage(count > 0 ? `Scan complete. Found ${count} device${count === 1 ? "" : "s"}.` : "Scan complete. No devices responded. Check that this computer is on your home Wi-Fi or network cable.");
      await load();
    } catch (err) {
      setScanMessage(`Scan failed: ${err.message}`);
    } finally {
      setBusy(false);
    }
  };
  const resolve = async (id) => { await api(`/alerts/${id}`, { method: "PATCH", body: JSON.stringify({ resolved: true }) }); await load(); };
  const actOnAlertDevice = async (alert, state) => {
    try {
      await api(`/devices/${alert.device_id}/authorization`, { method: "PATCH", body: JSON.stringify({ state }) });
      await api(`/alerts/${alert.id}`, { method: "PATCH", body: JSON.stringify({ resolved: true }) });
    } finally {
      await load();
    }
  };
  // Throws on failure so the demo story can stop; single scenario clicks show the error inline.
  const runScenario = async (kind) => {
    eventCounter.current += 1;
    const id = eventCounter.current;
    setLiveEvent({ id, kind, pending: true });
    try {
      const result = await api("/demo/simulate-attack", { method: "POST", body: JSON.stringify({ kind }) });
      setLiveEvent({ id, kind, alert: result?.alert || null, device: result?.device || null, habits: result?.habits || null });
      await load();
    } catch (err) {
      if (err.status === 404) setDemoKnownOff(true);
      setLiveEvent({ id, kind, error: err.status === 404 ? "Demo mode isn't enabled on this appliance." : `That didn't work: ${err.message}` });
      throw err;
    }
  };
  const playDemoStory = async () => {
    if (demoStory.running) return;
    setPage("Live");
    setDemoStory({ running: true, step: 0, message: "" });
    try {
      for (let index = 0; index < DEMO_STORY.length; index += 1) {
        await new Promise((done) => { storyTimer.current = setTimeout(done, STORY_DELAYS[index]); });
        if (storyCancelled.current) return;
        setDemoStory({ running: true, step: index + 1, message: "" });
        await runScenario(DEMO_STORY[index]);
      }
      setDemoStory({ running: false, step: 0, message: "" });
    } catch (err) {
      setDemoStory({
        running: false,
        step: 0,
        message: err.status === 404
          ? "Demo story stopped: demo mode isn't enabled on this appliance."
          : `Demo story stopped: ${err.message}`,
      });
    }
  };
  const demoAvailable = typeof data.status?.demo_mode === "boolean" ? data.status.demo_mode : !demoKnownOff;
  const topbarMessage = demoStory.message || scanMessage;
  const blocklistCount = data.status?.blocklist_domains || 0;
  const alertCount = data.alerts?.length || 0;
  const navigate = (next) => { setPage(next); if (next !== "Live") setLiveEvent(null); };
  return <><div className="shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark"><DeviceIcon name="radar" /></span><strong>Home Radar</strong></div>
      <nav>{NAV.map((item) => <button className={[page === item.id ? "active" : "", item.secondary ? "nav-secondary" : ""].filter(Boolean).join(" ") || undefined} aria-current={page === item.id ? "page" : undefined} onClick={() => navigate(item.id)} key={item.id}><Icon name={item.icon} /><span>{item.label}</span>{item.id === "Alerts" && alertCount > 0 && <b aria-label={`${alertCount} open`}>{alertCount}</b>}</button>)}</nav>
      <div className="appliance-status"><span><i className={connected ? "online" : ""} />{connected ? "Connected" : "Reconnecting…"}</span><small>{blocklistCount ? `Blocking ${blocklistCount.toLocaleString()} known bad domains` : ({ updating: "Updating blocklists…", failed: "Blocklist update failed", never_downloaded: "Blocklists not downloaded yet" }[data.status?.blocklist_status] || "Blocklists not downloaded yet")}</small></div>
    </aside>
    <main><header className="topbar">
      <span className="topbar-brand"><span className="brand-mark"><DeviceIcon name="radar" /></span>Home Radar</span>
      <div className="topbar-actions">
        {demoStory.running && <span className="story-chip">Demo story · {demoStory.step}/{DEMO_STORY.length} · simulated</span>}
        {topbarMessage && <span className={`scan-result${topbarMessage.startsWith("Scan failed") || topbarMessage.startsWith("Demo story stopped") ? " danger-text" : ""}`} role="status">{topbarMessage}</span>}
        <button className="report-button" onClick={() => setShowReport(true)}>Report card</button>
        <button className="scan-mini" onClick={scan} disabled={busy}><Icon name="scan" />{busy ? "Scanning…" : "Run scan"}</button>
      </div>
    </header>
      <div className="content">
        {page === "Overview" && <Overview data={data} onNavigate={navigate} onSelect={setSelected} onOpenReport={() => setShowReport(true)} freshAlertIds={freshAlertIds} />}
        {page === "Live" && <LiveView data={data} event={liveEvent} story={demoStory} demoAvailable={demoAvailable} onRunScenario={(kind) => runScenario(kind).catch(() => {})} onPlayStory={playDemoStory} onAct={actOnAlertDevice} onSelect={setSelected} />}
        {page === "Devices" && <Devices devices={data.devices || []} onSelect={setSelected} onScan={scan} busy={busy} />}
        {page === "Privacy" && <Privacy onNavigate={navigate} onOpenDevice={(id) => { const match = (data.devices || []).find((device) => device.id === id); if (match) setSelected(match); }} />}
        {page === "Traffic" && <Traffic traffic={data.traffic || {}} />}
        {page === "Alerts" && <Alerts alerts={data.alerts || []} onResolve={resolve} onAlertAction={actOnAlertDevice} freshAlertIds={freshAlertIds} />}
        {page === "Settings" && <Settings onRefreshDashboard={load} onPlayDemoStory={playDemoStory} demoStory={demoStory} />}
      </div>
    </main>
    <DeviceDrawer device={selected} onClose={() => setSelected(null)} onUpdate={(updated) => { setSelected(updated); load(); }} />
    {!setupComplete && <SetupWizard onComplete={() => setSetupComplete(true)} />}
  </div>
  {showReport && <ReportCard data={{ ...data, alerts: data.alerts || [] }} onClose={() => setShowReport(false)} />}
  </>;
}
