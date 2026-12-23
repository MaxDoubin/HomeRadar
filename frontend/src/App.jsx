import React, { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { ToastProvider, useToast } from "./components/Toast";
import { useAlertTracking } from "./hooks/useAlertTracking";
import { useDashboardSocket } from "./hooks/useDashboardSocket";
import { useShortcuts } from "./hooks/useShortcuts";
import { DeviceIcon, Icon } from "./icons";
import { MoreMenu } from "./components/MoreMenu";
import { BlocklistStatus } from "./components/BlocklistStatus";
import { Slot } from "./components/Slot";
import { ShortcutsHelp } from "./components/ShortcutsHelp";
import { ThemeToggle } from "./components/ThemeToggle";
import { LanguagePicker } from "./components/LanguagePicker";
import { scanHeldBackText } from "./components/MacHoldsBack";
import { WhatsNew, markWhatsNewSeen, whatsNewPending } from "./components/WhatsNew";
import { t, useLanguage } from "./lib/i18n";
import { blockedText } from "./lib/dnsApi";
import { deviceName } from "./insights";
import { friendlyError } from "./lib/format";
import { openAt } from "./lib/openAt";
import { NAV, placeLabel, resolvePlace } from "./lib/nav";
import { Alerts } from "./pages/Alerts";
import { DeviceDrawer } from "./pages/DeviceDrawer";
import { DevicesPage } from "./pages/DevicesPage";
import { Family } from "./pages/Family";
import { SCENARIOS } from "./pages/LiveView";
import { Overview } from "./pages/Overview";
import { ProtectionPage } from "./pages/ProtectionPage";
import { InternetHealth } from "./pages/InternetHealth";
import { ReportCard } from "./pages/ReportCard";
import { SetupWizard } from "./pages/SetupWizard";
import { Settings } from "./pages/settings/Settings";
import { WhatHappened } from "./pages/WhatHappened";

// The app shell: dashboard data + live websocket, page routing, the demo story,
// new-alert notifications, and the chrome (sidebar, top bar, drawer, report, setup).
// Screens live in ./pages, shared pieces in ./components, ./hooks and ./lib.
const DEMO_STORY = SCENARIOS.map((scenario) => scenario.kind);
const STORY_DELAYS = [800, 9000, 7000];
// A short drop (a phone waking up, a restart) is not worth a word; a longer one is.
export const OFFLINE_NOTE_MS = 5000;
// Without the live connection: how often to ask for the data, and how long to wait for it.
export const ASK_EVERY_MS = 10_000;
const ASK_LIMIT_MS = 6000;

export default function App() {
  return <ToastProvider><AppShell /></ToastProvider>;
}

function AppShell() {
  const [language] = useLanguage(); // re-render the whole dashboard when the interface language changes
  const toast = useToast();
  // The page, which of its tabs, and the part of it a link asked for (lib/nav.js).
  const [place, setPlace] = useState(() => resolvePlace("Overview"));
  const { page, tab, section: openSection } = place;
  const [data, setData] = useState({ status: {}, devices: [], alerts: undefined, traffic: {} });
  const [selected, setSelected] = useState(null);
  const [busy, setBusy] = useState(false);
  // "loading" until the first dashboard data arrives; "unreachable" if that never happens.
  const [loadState, setLoadState] = useState("loading");
  const [notificationsEnabled, setNotificationsEnabled] = useState(false);
  const [setupComplete, setSetupComplete] = useState(true);
  const [macAsks, setMacAsks] = useState(false); // Home Radar runs on a Mac that asks before it may look for devices
  // True only once the appliance has confirmed setup is finished, so "What's new" can
  // never flash up ahead of the first-run wizard.
  const [setupConfirmed, setSetupConfirmed] = useState(false);
  const [showWhatsNew, setShowWhatsNew] = useState(() => { whatsNewPending(); return false; }); // decide before anything else touches storage
  const [scanMessage, setScanMessage] = useState("");
  const [scanFailed, setScanFailed] = useState(false);
  const [scanHeldBack, setScanHeldBack] = useState(false); // the Mac kept the last scan from seeing the home
  const [showReport, setShowReport] = useState(false);
  const [showShortcuts, setShowShortcuts] = useState(false);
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
  const mainRef = useRef(null);
  const firstPage = useRef(true);
  useEffect(() => {
    document.documentElement.scrollTop = 0;
    document.body.scrollTop = 0;
    if (firstPage.current) { firstPage.current = false; return undefined; }
    // Move focus to the heading of the new page or tab so keyboard and screen-reader users land on it.
    // A link can also open one section of a page, such as "always reachable" in Settings.
    const section = openSection
      && (document.getElementById(`settings-${openSection}-title`) || document.getElementById(`${openSection}-title`));
    if (section) return openAt(section, section.parentElement);
    const target = mainRef.current?.querySelector(".content h1") || mainRef.current;
    if (!target) return undefined;
    if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
    target.focus({ preventScroll: true });
    return undefined;
  }, [place]);
  // The one place that names the browser tab: whatever covers the page comes first.
  const reportOpen = showReport && loadState === "ready";
  useEffect(() => {
    const label = !setupComplete ? "Setup" : reportOpen ? "Report card" : placeLabel(place);
    document.title = `${t(label)} · Home Radar`;
  }, [place, language, setupComplete, reportOpen]);
  const markLoaded = () => setLoadState("ready");
  const load = () => api("/dashboard").then((result) => { setData(result); markLoaded(); }).catch(() => {
    setLoadState((state) => (state === "ready" ? state : "unreachable"));
  });
  const refreshSettings = () => api("/settings").then((result) => setNotificationsEnabled(!!result?.notifications_enabled)).catch(() => {});
  const connected = useDashboardSocket((snapshot) => {
    setData((current) => ({ ...current, ...snapshot, status: { ...current.status, ...snapshot.status } }));
    markLoaded();
  });
  // Without the live connection the page asks for its data the ordinary way, so it stays
  // current behind a proxy that only blocks live connections. Only when that fails too is
  // Home Radar really away.
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    if (connected) { setOffline(false); return undefined; }
    let stopped = false;
    let timer = null;
    const ask = async () => {
      const giveUp = new AbortController();
      const limit = setTimeout(() => giveUp.abort(), ASK_LIMIT_MS);
      let result = null;
      try { result = await api("/dashboard", { signal: giveUp.signal }); } catch { /* away */ }
      clearTimeout(limit);
      if (stopped) return;
      if (result) { setData(result); markLoaded(); }
      setOffline(!result);
      timer = setTimeout(ask, ASK_EVERY_MS);
    };
    timer = setTimeout(ask, OFFLINE_NOTE_MS);
    return () => { stopped = true; clearTimeout(timer); };
  }, [connected]);
  useEffect(() => {
    load();
    refreshSettings();
    api("/setup").then((result) => { setSetupComplete(result.complete); setSetupConfirmed(result.complete === true); setMacAsks(result.requirements?.mac_asks_about_network === true); }).catch(() => {});
  }, []);
  // One-time "What's new" for browsers that used Home Radar before this version.
  useEffect(() => {
    if (loadState === "ready" && setupConfirmed && setupComplete && whatsNewPending()) setShowWhatsNew(true);
  }, [loadState, setupConfirmed, setupComplete]);
  const closeWhatsNew = () => { markWhatsNewSeen(); setShowWhatsNew(false); };
  const { freshAlertIds, announcement } = useAlertTracking(data.alerts, notificationsEnabled);
  const retryLoad = () => { setLoadState("loading"); load(); };
  const scan = async () => {
    setBusy(true);
    setScanMessage("");
    setScanFailed(false);
    setScanHeldBack(false);
    try {
      const result = await api("/scan", { method: "POST" });
      if (result?.simulated) {
        setScanMessage(t("This demo doesn't scan. The network around it is left alone."));
        toast.info(t("This demo doesn't scan. The network around it is left alone."));
        return;
      }
      if (result?.lan_access === "held_back") {
        // The number would say that this is the whole home, or blame the Wi-Fi.
        toast.info(scanHeldBackText(), tab === "protection" ? undefined : { label: t("See how to fix it"), onClick: () => navigate("Protection") });
        await load();
        setScanHeldBack(true);
        return;
      }
      const count = result?.devices_found ?? 0;
      setScanMessage(count === 0
        ? t("Scan complete. No devices responded. Check that this computer is on your home Wi-Fi or network cable.")
        : count === 1 ? t("Scan complete. Found {count} device.", { count }) : t("Scan complete. Found {count} devices.", { count }));
      // The top-bar message is hidden on phones, so confirm with a toast as well.
      if (count > 0) toast.success(count === 1 ? t("Scan finished: {count} device found.", { count }) : t("Scan finished: {count} devices found.", { count }));
      else toast.info(t("Scan finished, but no devices answered. Check that this computer is on your home network."));
      await load();
    } catch (err) {
      setScanMessage(t("Scan failed: {error}", { error: t(err.message) }));
      setScanFailed(true);
      toast.error(t("Couldn't finish the scan. {error}", { error: friendlyError(err) }));
    } finally {
      setBusy(false);
    }
  };
  const resolve = async (id) => {
    try {
      await api(`/alerts/${id}`, { method: "PATCH", body: JSON.stringify({ resolved: true }) });
      toast.success(t("Alert marked as resolved."));
      await load();
    } catch (err) {
      toast.error(t("Couldn't resolve that alert. {error}", { error: friendlyError(err) }));
    }
  };
  // Rethrows so the calling card/panel can show its own inline error as well.
  const actOnAlertDevice = async (alert, state) => {
    try {
      const updated = await api(`/devices/${alert.device_id}/authorization`, { method: "PATCH", body: JSON.stringify({ state }) });
      await api(`/alerts/${alert.id}`, { method: "PATCH", body: JSON.stringify({ resolved: true }) });
      if (state === 2 && updated?.protection_on === false) toast.info(blockedText(updated), { label: t("See Protection"), onClick: () => navigate("Protection") });
      else toast.success(state === 2 ? t("Device blocked and alert resolved.") : t("Device trusted and alert resolved."));
    } catch (err) {
      toast.error(t("That didn't work. {error}", { error: friendlyError(err) }));
      throw err;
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
      setLiveEvent({ id, kind, error: err.status === 404 ? t("Demo mode isn't enabled on this appliance.") : t("That didn't work: {error}", { error: friendlyError(err) }) });
      toast.error(err.status === 404 ? t("Demo mode is off on this appliance.") : t("The demo step didn't work. {error}", { error: friendlyError(err) }));
      throw err;
    }
  };
  const playDemoStory = async () => {
    if (demoStory.running) return;
    navigate("Live");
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
          ? t("Demo story stopped: demo mode isn't enabled on this appliance.")
          : t("Demo story stopped: {error}", { error: friendlyError(err) }),
      });
    }
  };
  const demoAvailable = typeof data.status?.demo_mode === "boolean" ? data.status.demo_mode : !demoKnownOff;
  const simulated = Boolean(data.status?.simulated_household); // the household is a made-up one
  const macHeld = data.status?.lan_access === "held_back";
  // Gone as soon as the Mac lets Home Radar through: the next scan is under way then.
  const topbarMessage = demoStory.message || (scanHeldBack && macHeld ? t("Your Mac is holding Home Radar back") : scanMessage);
  const alertCount = data.alerts?.length || 0;
  // `section` is a tab of the next page or the part to open it at, such as "email" in
  // Settings. Names of the longer menu, such as "Live", still lead to the right place.
  const navigate = (next, section = "") => {
    const to = resolvePlace(next, section);
    if (page === "Settings" && to.page !== "Settings") refreshSettings(); // picks up a changed notifications toggle
    setPlace(to);
    if (to.tab !== "map") setLiveEvent(null);
  };
  const openDevice = (id) => { const match = (data.devices || []).find((device) => device.id === id); if (match) setSelected(match); };
  useShortcuts({ page, onNavigate: navigate, onScan: () => { if (!busy) scan(); }, onHelp: () => setShowShortcuts(true) });
  return <>
  <a className="skip-link" href="#main-content" onClick={(event) => { event.preventDefault(); mainRef.current?.focus(); }}>{t("Skip to content")}</a>
  <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">{announcement}</div>
  <div className="shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark"><DeviceIcon name="radar" /></span><strong>{t("Home Radar")}</strong></div>
      <nav aria-label={t("Primary")}>{NAV.map((item) => <button className={[page === item.id ? "active" : "", item.more ? "nav-more-item" : ""].filter(Boolean).join(" ") || undefined} aria-current={page === item.id ? "page" : undefined} onClick={() => navigate(item.id)} key={item.id}><Icon name={item.icon} /><span>{t(item.label)}</span>{item.id === "Alerts" && alertCount > 0 && <b>{alertCount}<span className="sr-only"> {t("open")}</span></b>}</button>)}<MoreMenu page={page} onNavigate={navigate} onOpenReport={() => loadState === "ready" && setShowReport(true)} /></nav>
      <div className="appliance-status"><ThemeToggle /><LanguagePicker id="sidebar-language" /><span className="connection-state"><i aria-hidden="true" className={connected ? "online" : ""} />{connected ? t("Connected") : t("Reconnecting…")}</span><BlocklistStatus data={data} loaded={loadState === "ready"} onOpenSettings={() => navigate("Settings")} onOpenProtection={() => navigate("Protection")} /><button type="button" className="link-button shortcuts-link" onClick={() => setShowShortcuts(true)}>{t("Keyboard shortcuts (press ?)")}</button></div>
    </aside>
    <main id="main-content" ref={mainRef} tabIndex={-1}>{simulated && <p className="demo-band">{t("Demo household · simulated data")}</p>}<header className="topbar">
      <span className="topbar-brand"><span className="brand-mark"><DeviceIcon name="radar" /></span>{t("Home Radar")}</span>
      <div className="topbar-actions">
        {demoStory.running && <span className="story-chip">{t("Demo story · {step}/{total} · simulated", { step: demoStory.step, total: DEMO_STORY.length })}</span>}
        {topbarMessage && <span className={`scan-result${demoStory.message || scanFailed ? " danger-text" : ""}`} role="status">{topbarMessage}</span>}
        <button className="report-button" onClick={() => setShowReport(true)} disabled={loadState !== "ready"} title={loadState === "ready" ? undefined : t("Available once Home Radar has loaded your network")}>{t("Report card")}</button>
        <button className="scan-mini" onClick={scan} disabled={busy}><Icon name="scan" />{busy ? t("Scanning…") : t("Run scan")}</button>
      </div>
    </header>
      <div className="offline-note" role="status">{offline && loadState === "ready" && <p><Icon name="alerts" />{t("Home Radar isn't answering right now, so this page may be out of date. It reconnects by itself.")}</p>}</div>
      <Slot name="shell" features={data.features} onNavigate={navigate} />
      <div className="content">
        {page === "Overview" && <Overview data={data} asked={openSection ? place : null} onNavigate={navigate} onSelect={setSelected} onOpenReport={() => loadState === "ready" && setShowReport(true)} freshAlertIds={freshAlertIds} loadState={loadState} onRetry={retryLoad} offline={offline} onReload={load} />}
        {page === "Devices" && <DevicesPage tab={tab} onTab={(next) => navigate(page, next)}
          list={{ devices: data.devices || [], onSelect: setSelected, onScan: scan, busy, heldBack: macHeld, onNavigate: navigate }}
          map={{ data, event: liveEvent, story: demoStory, demoAvailable, onRunScenario: (kind) => runScenario(kind).catch(() => {}), onPlayStory: playDemoStory, onAct: actOnAlertDevice, onSelect: setSelected }} />}
        {page === "Family" && <Family onNavigate={navigate} />}
        {page === "Protection" && <ProtectionPage tab={tab} onTab={(next) => navigate(page, next)}
          protection={{ openAlerts: data.status?.open_alert_count ?? alertCount, lanAccess: data.status?.lan_access, section: openSection, devices: data.devices || [], onNavigate: navigate, simulated }}
          privacy={{ onNavigate: navigate, onOpenDevice: openDevice }} />}
        {page === "Health" && <InternetHealth onNavigate={navigate} />}
        {page === "Timeline" && <WhatHappened tab={tab} onTab={(next) => navigate(page, next)}
          events={{ onOpenDevice: openDevice, onNavigate: navigate }}
          lookups={{ traffic: data.traffic || {}, devices: data.devices || [], onNavigate: navigate, simulated }} />}
        {page === "Alerts" && <Alerts alerts={data.alerts || []} onResolve={resolve} onAlertAction={actOnAlertDevice} onNavigate={navigate} onReload={load} freshAlertIds={freshAlertIds} />}
        {page === "Settings" && <Settings section={openSection} onNavigate={navigate} onRefreshDashboard={load} onPlayDemoStory={playDemoStory} demoStory={demoStory} />}
      </div>
    </main>
    <DeviceDrawer device={selected ? (data.devices || []).find((device) => device.id === selected.id) || selected : null} devices={data.devices} onClose={() => setSelected(null)} onNavigate={navigate} onUpdate={(updated) => { setSelected(updated); load(); }} onForget={(gone) => { setSelected(null); toast.success(t("{name} was forgotten.", { name: deviceName(gone) })); load(); }} />
    {!setupComplete && <SetupWizard macAsks={macAsks} onComplete={() => { markWhatsNewSeen(); setSetupComplete(true); }} />}
  </div>
  {reportOpen && <ReportCard data={{ ...data, alerts: data.alerts || [] }} onClose={() => setShowReport(false)} />}
  {showShortcuts && <ShortcutsHelp onClose={() => setShowShortcuts(false)} />}
  {showWhatsNew && loadState === "ready" && setupComplete && !showReport && !showShortcuts && <WhatsNew onClose={closeWhatsNew} onNavigate={navigate} />}
  </>;
}
