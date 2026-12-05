import React from "react";
import { Icon } from "../icons";
import { explainAlert, gradeVerdict, letterGrade, overviewHeadline, plural } from "../insights";
import { severityInfo } from "../lib/status";
import { timeAgo } from "../lib/time";
import { useHouseholdChecks } from "../hooks/useHouseholdChecks";
import { ActivityChart } from "../components/ActivityChart";
import { SimulatedTag } from "../components/AlertGuide";
import { BedtimeCard } from "../components/BedtimeCard";
import { DeviceRow } from "../components/DeviceRow";
import { GradeMark } from "../components/GradeMark";
import { SecurityChecksCard } from "../components/SecurityChecksCard";
import { ProtectionBanner } from "../components/ProtectionBanner";

export function Overview({ data, onNavigate, onSelect, onOpenReport, freshAlertIds = new Set(), loadState = "ready", onRetry }) {
  const { status = {}, devices = [], traffic = {} } = data;
  const checks = useHouseholdChecks(devices.length);
  if (loadState !== "ready") return loadState === "loading"
    ? <div className="overview-state" data-testid="overview-loading" aria-busy="true"><h1>Checking your home…</h1><p>Home Radar is gathering the latest from your network.</p><span className="skeleton-line" /><span className="skeleton-line short" /><span className="skeleton-line" /></div>
    : <div className="overview-state" data-testid="overview-unreachable"><h1>Can't reach Home Radar</h1><p>This page can't get an answer right now, so it can't tell you how your home is doing. Check that Home Radar is running and that you're on the same network, then try again.</p>{onRetry && <button className="primary" onClick={onRetry}>Try again</button>}</div>;
  const openDevice = (id) => { const match = devices.find((device) => device.id === id); if (match) onSelect(match); };
  const alerts = data.alerts || [];
  const score = status.security_score ?? 100;
  const grade = letterGrade(score);
  const deviceCount = status.device_count ?? devices.length;
  const blocked = traffic.blocked || 0;
  const openAlerts = status.open_alert_count ?? alerts.length;
  const headline = overviewHeadline({ alerts, devices, score, openAlerts: status.open_alert_count });
  return <div className="overview" data-testid="overview">
    <ProtectionBanner onNavigate={onNavigate} />
    <section className="overview-hero">
      <h1 className={`headline ${headline.tone}`}>{headline.text}</h1>
      <p className="lead">Home Radar is watching {plural(deviceCount, "device")} and checking every website they try to reach.</p>
      <div className="hero-actions">
        {alerts.length > 0
          ? <button className="primary" onClick={() => onNavigate("Alerts")}>Review {plural(alerts.length, "alert")}</button>
          : <button className="primary" onClick={() => onNavigate("Devices")}>See your devices</button>}
        <button onClick={() => onNavigate("Live")}><Icon name="live" />Open live view</button>
      </div>
    </section>

    <section className="summary" aria-label="Protection summary">
      <div className="grade-cell">
        <GradeMark score={score} />
        <div>
          <span className="label">Security grade</span>
          <b>{gradeVerdict(grade)}</b>
          <small>Score {score} of 100 · {plural(openAlerts, "open alert")}</small>
        </div>
      </div>
      <div className="fact"><b>{deviceCount}</b><span>{deviceCount === 1 ? "device" : "devices"} protected</span></div>
      <div className="fact"><b>{blocked}</b><span>{blocked === 1 ? "threat" : "threats"} blocked today</span></div>
      <div className="fact"><b>$0</b><span>a month, no subscription</span></div>
      {onOpenReport && <button className="text-button report-inline" onClick={onOpenReport}><Icon name="report" />View report card</button>}
    </section>

    <section className="overview-columns">
      <article className="panel attention">
        <header><h2>Needs your attention</h2>{alerts.length > 0 && <button className="text-button" onClick={() => onNavigate("Alerts")}>See all</button>}</header>
        {alerts.slice(0, 3).map((alert) => {
          const severity = severityInfo(alert.severity);
          return <button key={alert.id} className={`attention-row${freshAlertIds.has(alert.id) ? " alert-new" : ""}`} onClick={() => onNavigate("Alerts")}>
            <i className={`sev ${severity.tone}`} aria-hidden="true" />
            <span><strong>{alert.title}</strong><SimulatedTag alert={alert} /><small>{explainAlert(alert).meaning}</small></span>
            <time>{timeAgo(alert.created_at)}</time>
          </button>;
        })}
        {!alerts.length && <p className="empty">Nothing needs you. Your network is quiet.</p>}
        {alerts.length > 3 && <p className="more-note">{plural(alerts.length - 3, "more alert")} on the Alerts page.</p>}
      </article>
      <article className="panel activity">
        <header><h2>Internet activity today</h2></header>
        <p className="figure"><b>{traffic.queries || 0}</b> lookups · <b className="warn-text">{blocked}</b> blocked</p>
        <ActivityChart timeline={traffic.timeline} />
        <p className="legend"><span><i className="key" />Requests</span><span><i className="key blocked" />Blocked</span></p>
      </article>
    </section>

    <section className="overview-columns even">
      <SecurityChecksCard vulnerabilities={checks.vulnerabilities} onRefresh={checks.loadVulnerabilities} />
      <BedtimeCard bedtime={checks.bedtime} onOpenDevice={openDevice} />
    </section>

    <article className="panel devices-panel">
      <header><h2>Devices on your network</h2><button className="text-button" onClick={() => onNavigate("Devices")}>See all {devices.length}</button></header>
      {devices.slice(0, 6).map((device) => <DeviceRow key={device.id} device={device} onSelect={onSelect} />)}
      {!devices.length && <p className="empty">No devices yet. Run a scan to find everything on your network.</p>}
    </article>
  </div>;
}
