import React, { Suspense, lazy, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { ToastProvider, useToast } from "./components/Toast";
import { useAlertTracking } from "./hooks/useAlertTracking";
import { useDashboardSocket } from "./hooks/useDashboardSocket";
import { DeviceIcon, Icon } from "./icons";
import { MoreMenu } from "./components/MoreMenu";
import { ThemeToggle } from "./components/ThemeToggle";
import { LanguagePicker } from "./components/LanguagePicker";
import { t, useLanguage } from "./lib/i18n";
import { friendlyError } from "./lib/format";
import { NAV } from "./lib/nav";
import { SCENARIOS } from "./lib/demoScenarios";
import { Alerts } from "./pages/Alerts";
import { DeviceDrawer } from "./pages/DeviceDrawer";
import { Devices } from "./pages/Devices";
import { Overview } from "./pages/Overview";
import { SetupWizard } from "./pages/SetupWizard";

// Home, Devices and Alerts ship in the main bundle. The less-visited screens are
// split into their own chunks and fetched the first time they are opened, so old
// laptops parse far less JavaScript up front. The service worker precaches every
// chunk, so they still open offline.
const LiveView = lazy(() => import("./pages/LiveView"));
const Privacy = lazy(() => import("./pages/Privacy").then((module) => ({ default: module.Privacy })));
const Traffic = lazy(() => import("./pages/Traffic").then((module) => ({ default: module.Traffic })));
const Protection = lazy(() => import("./pages/Protection").then((module) => ({ default: module.Protection })));
const InternetHealth = lazy(() => import("./pages/InternetHealth").then((module) => ({ default: module.InternetHealth })));
const Timeline = lazy(() => import("./pages/Timeline").then((module) => ({ default: module.Timeline })));
const Settings = lazy(() => import("./pages/settings/Settings").then((module) => ({ default: module.Settings })));
const ReportCard = lazy(() => import("./pages/ReportCard").then((module) => ({ default: module.ReportCard })));

// Shown (and announced to screen readers) while a lazy page's chunk downloads.
function PageLoading({ hidden = false }) {
  return <div className={hidden ? "sr-only" : "page-loading"} role="status" aria-live="polite" aria-busy="true">{t("Loading…")}</div>;
}

// Moves focus to the new page's heading so keyboard and screen-reader users land
// on it. Rendered inside the page <Suspense> and keyed by page, so for a lazy
// page it only mounts (and focuses) once the page itself is on screen.
function PageFocus({ mainRef, skip }) {
  useEffect(() => {
    if (skip) return;
    const heading = mainRef.current?.querySelector(".content h1");
    const target = heading || mainRef.current;
    if (!target) return;
    if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
    target.focus({ preventScroll: true });
  }, []);
  return null;
}

// The app shell: dashboard data + live websocket, page routing, the demo story,
// new-alert notifications, and the chrome (sidebar, top bar, drawer, report, setup).
// Screens live in ./pages, shared pieces in ./components, ./hooks and ./lib.
const DEMO_STORY = SCENARIOS.map((scenario) => scenario.kind);
const STORY_DELAYS = [800, 9000, 7000];

export default function App() {
  return <ToastProvider><AppShell /></ToastProvider>;
}

function AppShell() {
  const [language] = useLanguage(); // re-render the whole dashboard when the interface language changes
  const toast = useToast();
  const [page, setPage] = useState("Overview");
  const [data, setData] = useState({ status: {}, devices: [], alerts: undefined, traffic: {} });
  const [selected, setSelected] = useState(null);
  const [busy, setBusy] = useState(false);
  // "loading" until the first dashboard data arrives; "unreachable" if that never happens.
  const [loadState, setLoadState] = useState("loading");
  const [notificationsEnabled, setNotificationsEnabled] = useState(false);
  const [setupComplete, setSetupComplete] = useState(true);
  const [scanMessage, setScanMessage] = useState("");
  const [scanFailed, setScanFailed] = useState(false);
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
  const mainRef = useRef(null);
  const firstPage = useRef(true);
  useEffect(() => {
    document.documentElement.scrollTop = 0;
    document.body.scrollTop = 0;
  }, [page]);
  const skipFocus = firstPage.current; // no focus move on the very first render
  useEffect(() => { firstPage.current = false; }, []);
  useEffect(() => {
    const label = NAV.find((item) => item.id === page)?.label || page;
    document.title = `${t(label)} · Home Radar`;
  }, [page, language]);
  const markLoaded = () => setLoadState("ready");
  const load = () => api("/dashboard").then((result) => { setData(result); markLoaded(); }).catch(() => {
    setLoadState((state) => (state === "ready" ? state : "unreachable"));
  });
  const refreshSettings = () => api("/settings").then((result) => setNotificationsEnabled(!!result?.notifications_enabled)).catch(() => {});
  const connected = useDashboardSocket((snapshot) => {
    setData((current) => ({ ...current, ...snapshot, status: { ...current.status, ...snapshot.status } }));
    markLoaded();
  });
  useEffect(() => {
    load();
    refreshSettings();
    api("/setup").then((result) => setSetupComplete(result.complete)).catch(() => {});
  }, []);
  const { freshAlertIds, announcement } = useAlertTracking(data.alerts, notificationsEnabled);
  const retryLoad = () => { setLoadState("loading"); load(); };
  const scan = async () => {
    setBusy(true);
    setScanMessage("");
    setScanFailed(false);
    try {
      const result = await api("/scan", { method: "POST" });
      const count = result?.devices_found ?? 0;
      setScanMessage(count === 0
        ? t("Scan complete. No devices responded. Check that this computer is on your home Wi-Fi or network cable.")
        : count === 1 ? t("Scan complete. Found {count} device.", { count }) : t("Scan complete. Found {count} devices.", { count }));
      // The top-bar message is hidden on phones, so confirm with a toast as well.
      if (count > 0) toast.success(count === 1 ? t("Scan finished: {count} device found.", { count }) : t("Scan finished: {count} devices found.", { count }));
      else toast.info(t("Scan finished, but no devices answered. Check that this computer is on your home network."));
      await load();
    } catch (err) {
      setScanMessage(t("Scan failed: {error}", { error: err.message }));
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
      await api(`/devices/${alert.device_id}/authorization`, { method: "PATCH", body: JSON.stringify({ state }) });
      await api(`/alerts/${alert.id}`, { method: "PATCH", body: JSON.stringify({ resolved: true }) });
      toast.success(state === 2 ? t("Device blocked and alert resolved.") : t("Device trusted and alert resolved."));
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
          ? t("Demo story stopped: demo mode isn't enabled on this appliance.")
          : t("Demo story stopped: {error}", { error: friendlyError(err) }),
      });
    }
  };
  const demoAvailable = typeof data.status?.demo_mode === "boolean" ? data.status.demo_mode : !demoKnownOff;
  const topbarMessage = demoStory.message || scanMessage;
  const blocklistCount = data.status?.blocklist_domains || 0;
  const alertCount = data.alerts?.length || 0;
  const navigate = (next) => {
    if (page === "Settings" && next !== "Settings") refreshSettings(); // picks up a changed notifications toggle
    setPage(next);
    if (next !== "Live") setLiveEvent(null);
  };
  return <>
  <a className="skip-link" href="#main-content" onClick={(event) => { event.preventDefault(); mainRef.current?.focus(); }}>{t("Skip to content")}</a>
  <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">{announcement}</div>
  <div className="shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark"><DeviceIcon name="radar" /></span><strong>{t("Home Radar")}</strong></div>
      <nav aria-label={t("Primary")}>{NAV.map((item) => <button className={[page === item.id ? "active" : "", item.more ? "nav-more-item" : ""].filter(Boolean).join(" ") || undefined} aria-current={page === item.id ? "page" : undefined} onClick={() => navigate(item.id)} key={item.id}><Icon name={item.icon} /><span>{t(item.label)}</span>{item.id === "Alerts" && alertCount > 0 && <b>{alertCount}<span className="sr-only"> {t("open")}</span></b>}</button>)}<MoreMenu page={page} onNavigate={navigate} onOpenReport={() => loadState === "ready" && setShowReport(true)} /></nav>
      <div className="appliance-status"><ThemeToggle /><LanguagePicker id="sidebar-language" /><span><i className={connected ? "online" : ""} />{connected ? t("Connected") : t("Reconnecting…")}</span><small>{blocklistCount ? t("Blocking {count} known bad domains", { count: blocklistCount.toLocaleString() }) : t("Loading blocklists…")}</small></div>
    </aside>
    <main id="main-content" ref={mainRef} tabIndex={-1}><header className="topbar">
      <span className="topbar-brand"><span className="brand-mark"><DeviceIcon name="radar" /></span>{t("Home Radar")}</span>
      <div className="topbar-actions">
        {demoStory.running && <span className="story-chip">{t("Demo story · {step}/{total} · simulated", { step: demoStory.step, total: DEMO_STORY.length })}</span>}
        {topbarMessage && <span className={`scan-result${demoStory.message || scanFailed ? " danger-text" : ""}`} role="status">{topbarMessage}</span>}
        <button className="report-button" onClick={() => setShowReport(true)} disabled={loadState !== "ready"} title={loadState === "ready" ? undefined : t("Available once Home Radar has loaded your network")}>{t("Report card")}</button>
        <button className="scan-mini" onClick={scan} disabled={busy}><Icon name="scan" />{busy ? t("Scanning…") : t("Run scan")}</button>
      </div>
    </header>
      <div className="content">
        <Suspense fallback={<PageLoading />}>
        {page === "Overview" && <Overview data={data} onNavigate={navigate} onSelect={setSelected} onOpenReport={() => loadState === "ready" && setShowReport(true)} freshAlertIds={freshAlertIds} loadState={loadState} onRetry={retryLoad} />}
        {page === "Live" && <LiveView data={data} event={liveEvent} story={demoStory} demoAvailable={demoAvailable} onRunScenario={(kind) => runScenario(kind).catch(() => {})} onPlayStory={playDemoStory} onAct={actOnAlertDevice} onSelect={setSelected} />}
        {page === "Devices" && <Devices devices={data.devices || []} onSelect={setSelected} onScan={scan} busy={busy} />}
        {page === "Privacy" && <Privacy onNavigate={navigate} onOpenDevice={(id) => { const match = (data.devices || []).find((device) => device.id === id); if (match) setSelected(match); }} />}
        {page === "Traffic" && <Traffic traffic={data.traffic || {}} />}
        {page === "Protection" && <Protection />}
        {page === "Health" && <InternetHealth />}
        {page === "Timeline" && <Timeline onOpenDevice={(id) => { const match = (data.devices || []).find((device) => device.id === id); if (match) setSelected(match); }} />}
        {page === "Alerts" && <Alerts alerts={data.alerts || []} onResolve={resolve} onAlertAction={actOnAlertDevice} freshAlertIds={freshAlertIds} />}
        {page === "Settings" && <Settings onRefreshDashboard={load} onPlayDemoStory={playDemoStory} demoStory={demoStory} />}
        <PageFocus key={page} mainRef={mainRef} skip={skipFocus} />
        </Suspense>
      </div>
    </main>
    <DeviceDrawer device={selected ? (data.devices || []).find((device) => device.id === selected.id) || selected : null} onClose={() => setSelected(null)} onUpdate={(updated) => { setSelected(updated); load(); }} />
    {!setupComplete && <SetupWizard onComplete={() => setSetupComplete(true)} />}
  </div>
  {showReport && loadState === "ready" && <Suspense fallback={<PageLoading hidden />}><ReportCard data={{ ...data, alerts: data.alerts || [] }} onClose={() => setShowReport(false)} /></Suspense>}
  </>;
}
