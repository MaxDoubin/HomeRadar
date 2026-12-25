import React, { useState } from "react";
import { Icon } from "../icons";
import { explainAlert, overviewHeadline } from "../insights";
import { translateBackend } from "../lib/backendText";
import { blockStats, coverage } from "../lib/blockStats";
import { formatNumber } from "../lib/clock";
import { householdGrade } from "../lib/grade";
import { t, tc } from "../lib/i18n";
import { addressMoved, macHoldsBack } from "../lib/protectionApi";
import { alertInfo } from "../lib/status";
import { timeAgo } from "../lib/time";
import { useHouseholdChecks } from "../hooks/useHouseholdChecks";
import { useProtectionStatus } from "../hooks/useProtectionStatus";
import { ActivityChart } from "../components/ActivityChart";
import { SimulatedTag } from "../components/AlertGuide";
import { BedtimeCard } from "../components/BedtimeCard";
import { DeviceRow } from "../components/DeviceRow";
import { GradeActions } from "../components/GradeActions";
import { GradeMark } from "../components/GradeMark";
import { knownFlaws, SecurityChecksCard } from "../components/SecurityChecksCard";
import { ProtectionBanner } from "../components/ProtectionBanner";
import { WeeklySummaryCard } from "../components/WeeklySummaryCard";
import { ImpactCard } from "../components/ImpactCard";
import { Fold } from "../components/Fold";
import { HomeNotices } from "../components/HomeNotices";
import { Slot } from "../components/Slot";
import { LIMITS, liveData, useSlot } from "../lib/slots";

// Home shows a taste of the list; the Devices page has all of it.
const HOME_DEVICES = 4;

// `asked` is set when a link leads to a card behind "This week and in total".
export function Overview({ data, asked = null, onNavigate, onSelect, onOpenReport, freshAlertIds = new Set(), loadState = "ready", onRetry, onReload, offline = false }) {
  const { status = {}, devices = [], traffic = {} } = data;
  const checks = useHouseholdChecks(devices.length, offline);
  // One answer about protection feeds the banner, the headline and the "protected" tile.
  const protection = useProtectionStatus(`${devices.length}:${status.dns_enabled}:${status.open_alert_count}:${status.lan_access}`);
  // The notice about a new address says the same as the banner and has the way to fix it. When
  // it can't be drawn, the banner is back: nothing on this page matters more.
  const [brokenNotices, setBrokenNotices] = useState([]);
  const movedNotice = useSlot("home-notices").find((notice) => notice.id === "address-moved");
  const told = addressMoved(protection) && movedNotice && liveData(movedNotice, data.features, { status, protection }) !== null && !brokenNotices.includes("address-moved");
  if (loadState !== "ready") return loadState === "loading"
    ? <div className="overview-state" data-testid="overview-loading" aria-busy="true"><h1>{t("Checking your home…")}</h1><p>{t("Home Radar is gathering the latest from your network.")}</p><span className="skeleton-line" /><span className="skeleton-line short" /><span className="skeleton-line" /></div>
    : <div className="overview-state" data-testid="overview-unreachable"><h1>{t("Can't reach Home Radar")}</h1><p>{t("This page can't get an answer right now, so it can't tell you how your home is doing. Check that Home Radar is running and that you're on the same network, then try again.")}</p>{onRetry && <button className="primary" onClick={onRetry}>{t("Try again")}</button>}</div>;
  const openDevice = (id) => { const match = devices.find((device) => device.id === id); if (match) onSelect(match); };
  const alerts = data.alerts || [];
  const grade = householdGrade(status);
  const score = grade.score;
  const deviceCount = status.device_count ?? devices.length;
  const blocks = blockStats(traffic);
  const cover = coverage(protection, status, deviceCount);
  const openAlerts = status.open_alert_count ?? alerts.length;
  const held = macHoldsBack(protection);
  const headline = overviewHeadline({ alerts, devices, score, openAlerts: status.open_alert_count, protection: cover.level, held });
  const watching = deviceCount === 1 ? t("Home Radar is watching {count}\u00a0device.", { count: 1 }) : t("Home Radar is watching {count}\u00a0devices.", { count: deviceCount });
  // Only say websites are being checked when every device really uses Home Radar. When some
  // or none do, the banner right above says so, and once is enough.
  // With alerts in the headline this line would read as the answer to them.
  const lead = held && headline.held ? t("Home Radar looks for your devices again as soon as your Mac lets it.") : !cover.known || cover.level !== "protected" ? watching
    : deviceCount === 1 ? t("Home Radar is watching {count}\u00a0device and checking the websites it looks up.", { count: deviceCount }) : t("Home Radar is watching {count}\u00a0devices and checking the websites they look up.", { count: deviceCount });
  const allCovered = cover.known && cover.level === "protected";
  const flaws = knownFlaws(checks.vulnerabilities).length;
  // Anything that changes the grade should refresh the steps for raising it.
  const gradeKey = `${score}:${devices.length}:${openAlerts}:${cover.level}`;
  return <div className="overview" data-testid="overview">
    {!told && <ProtectionBanner onNavigate={onNavigate} status={protection} controlled />}
    <section className="overview-hero">
      <h1 className={`headline ${headline.tone}`}>{headline.text}</h1>
      <p className="lead">{lead}</p>
      <div className="hero-actions">
        {alerts.length > 0
          ? <button className="primary" onClick={() => onNavigate("Alerts")}>{alerts.length === 1 ? t("Review {count}\u00a0alert", { count: 1 }) : t("Review {count}\u00a0alerts", { count: alerts.length })}</button>
          : <button className="primary" onClick={() => onNavigate("Devices")}>{t("See your devices")}</button>}
        <button onClick={() => onNavigate("Live")}><Icon name="live" />{t("Open live map")}</button>
      </div>
    </section>

    {/* At most three buttons and two notices, whatever Home Radar learns to do (lib/slots.js). */}
    <div className="home-actions"><Slot name="home-actions" limit={LIMITS.homeActions} features={data.features} reload={onReload} onNavigate={onNavigate} /></div>
    <HomeNotices features={data.features} home={{ status, protection }} onBroken={(id) => setBrokenNotices((ids) => [...ids, id])} reload={onReload} onNavigate={onNavigate} />

    {/* What needs the family comes first; numbers and background follow. */}
    <div className="overview-row">
      <article className="panel attention">
        <header><h2>{t("Needs your attention")}</h2>{alerts.length > 0 && <button className="text-button" onClick={() => onNavigate("Alerts")}>{t("See all")}</button>}</header>
        {alerts.slice(0, 3).map((alert) => {
          const severity = alertInfo(alert);
          return <button key={alert.id} className={`attention-row${freshAlertIds.has(alert.id) ? " alert-new" : ""}`} onClick={() => onNavigate("Alerts")}>
            <i className={`sev ${severity.tone}`} aria-hidden="true" />
            <span><strong>{translateBackend(alert.title, alert.device)}</strong><SimulatedTag alert={alert} /><small>{explainAlert(alert).meaning}</small></span>
            <time>{timeAgo(alert.created_at)}</time>
          </button>;
        })}
        {!alerts.length && <p className="empty">{t("Nothing needs you. Your network is quiet.")}</p>}
        {alerts.length > 3 && <p className="more-note">{alerts.length - 3 === 1 ? t("{count}\u00a0more alert on the Alerts page.", { count: 1 }) : t("{count}\u00a0more alerts on the Alerts page.", { count: alerts.length - 3 })}</p>}
      </article>
      <GradeActions devices={devices} onNavigate={onNavigate} onSelect={onSelect} refreshKey={gradeKey} />
    </div>

    <section className={blocks.split ? "summary split" : "summary"} aria-label={t("Protection summary")}>
      <div className="grade-cell">
        <GradeMark score={score} letter={grade.letter} pending={grade.gettingStarted} />
        <div>
          <span className="label">{t("Security grade")}</span>
          <b>{grade.verdict}</b>
          {!grade.gettingStarted && <small>{t("Score {score} of 100", { score })}</small>}
        </div>
      </div>
      {!cover.known
        ? <div className="fact" data-testid="stat-devices"><b>{deviceCount}</b><span>{deviceCount === 1 ? t("device on your network") : t("devices on your network")}</span></div>
        : <div className="fact" data-testid="stat-devices"><b>{allCovered ? cover.total : t("{covered} of {total}", { covered: cover.covered, total: cover.total })}</b><span>{cover.total === 1 ? t("device protected") : t("devices protected")}</span></div>}
      {blocks.split
        ? <><div className="fact" data-testid="stat-threats"><b>{formatNumber(blocks.threats)}</b><span>{blocks.threats === 1 ? t("threat stopped today") : t("threats stopped today")}</span></div>
          <div className="fact" data-testid="stat-trackers"><b>{formatNumber(blocks.trackers)}</b><span>{t("ads & trackers blocked today")}</span></div></>
        : <div className="fact" data-testid="stat-blocked"><b>{formatNumber(blocks.total)}</b><span>{blocks.total === 1 ? t("blocked lookup today") : t("blocked lookups today")}</span></div>}
      <div className="fact"><b>$0</b><span>{t("a month, no subscription")}</span></div>
      {onOpenReport && <button className="text-button report-inline" onClick={onOpenReport}><Icon name="report" />{t("View report card")}</button>}
    </section>

    <Fold asked={asked} title={t("This week and in total")} hint={flaws ? <span className="warn-text">{flaws === 1 ? t("1 device needs a look") : t("{count} devices need a look", { count: flaws })}</span> : t("Weekly summary, totals, bedtimes and security checks")}>
      <div className="overview-row"><WeeklySummaryCard onNavigate={onNavigate} /><ImpactCard /></div>
      <div className="overview-row">
        <SecurityChecksCard vulnerabilities={checks.vulnerabilities} failed={checks.failed.vulnerabilities} onRefresh={checks.loadVulnerabilities} />
        <BedtimeCard bedtime={checks.bedtime} failed={checks.failed.bedtime} onOpenDevice={openDevice} />
      </div>
    </Fold>

    <article className="panel devices-panel">
      <header><h2>{t("Devices on your network")}</h2><button className="text-button" onClick={() => onNavigate("Devices")}>{devices.length > HOME_DEVICES ? t("See all {count}", { count: devices.length }) : t("See all")}</button></header>
      {devices.slice(0, HOME_DEVICES).map((device) => <DeviceRow key={device.id} device={device} onSelect={onSelect} />)}
      {!devices.length && <p className="empty">{held ? t("No devices found yet. They'll appear here once your Mac lets Home Radar through.") : t("No devices yet. Run a scan to find the devices on your network.")}</p>}
    </article>
    <article className="panel activity">
      <header><h2>{t("Internet activity today")}</h2></header>
      <p className="figure"><b>{formatNumber(traffic.lookups ?? traffic.queries)}</b> {t("lookups")} · <b className="warn-text">{formatNumber(blocks.total)}</b> {tc("requests", "blocked")}</p>
      <ActivityChart timeline={traffic.timeline} />
      {traffic.timeline?.length > 0 && <p className="legend"><span><i className="key" />{t("Requests")}</span><span><i className="key blocked" />{tc("requests", "Blocked")}</span></p>}
    </article>
  </div>;
}
