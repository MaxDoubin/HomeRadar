import React, { useEffect, useState } from "react";
import { api } from "../api";
import { DeviceIcon } from "../icons";
import {
  deviceName, deviceTypeLabel, explainAlert, formatClock, gradeVerdict, letterGrade, plural, reportTips,
} from "../insights";
import { stateLabel, tone } from "../lib/status";
import { Modal } from "../components/Modal";

const MAX_ALERT_GROUPS = 8;
const SEVERITY_ORDER = { critical: 0, high: 1, warning: 1, medium: 2, low: 3, info: 4 };

// Alerts of the same kind ("Suspicious connection: 1.2.3.4", "Suspicious connection: 5.6.7.8")
// become one entry with a count, most serious first. Unrecognised alerts group by exact title.
export function groupAlerts(alerts = [], devices = []) {
  const groups = new Map();
  alerts.forEach((alert) => {
    const guide = explainAlert(alert);
    const key = guide.kind === "general" ? `title:${alert.title}` : guide.kind;
    if (!groups.has(key)) groups.set(key, { title: (alert.title || "Alert").split(":")[0].trim(), alerts: [], rank: 9 });
    const group = groups.get(key);
    group.alerts.push(alert);
    group.rank = Math.min(group.rank, SEVERITY_ORDER[alert.severity] ?? 5);
  });
  return [...groups.values()].map((group) => {
    const names = [...new Set(group.alerts.map((alert) => devices.find((device) => device.id === alert.device_id)).filter(Boolean).map(deviceName))];
    const specifics = [...new Set(group.alerts.map((alert) => (alert.title || "").split(":").slice(1).join(":").trim()).filter(Boolean))];
    return { ...group, count: group.alerts.length, guide: explainAlert(group.alerts[0]), simulated: group.alerts.some((alert) => explainAlert(alert).simulated), deviceNames: names, specifics };
  }).sort((a, b) => a.rank - b.rank || b.count - a.count);
}

export function ReportCard({ data, onClose }) {
  const { status = {}, devices = [], alerts = [], traffic = {} } = data;
  const [household, setHousehold] = useState("");
  const [extras, setExtras] = useState({});
  useEffect(() => {
    let cancelled = false;
    api("/settings").then((result) => { if (!cancelled) setHousehold(result?.household_name || ""); }).catch(() => {});
    const sources = { vulnerabilities: "/vulnerabilities", privacy: "/privacy/report?hours=24", bedtime: "/bedtime" };
    Promise.allSettled(Object.values(sources).map((path) => api(path))).then((results) => {
      if (cancelled) return;
      const loaded = {};
      Object.keys(sources).forEach((key, index) => { if (results[index].status === "fulfilled") loaded[key] = results[index].value; });
      setExtras(loaded);
    });
    return () => { cancelled = true; };
  }, []);
  const score = status.security_score ?? 100;
  const grade = letterGrade(score);
  const pending = devices.filter((device) => device.is_authorized === 0).length;
  const tips = reportTips({ devices, alerts, extras });
  const privacyTotals = extras.privacy?.totals;
  const topCompany = extras.privacy?.top_companies?.[0]?.company;
  const vulnerable = (extras.vulnerabilities?.devices || []).filter((entry) => entry.status === "catalog_matches" && entry.kev_count > 0);
  const bedtimes = extras.bedtime?.devices || [];
  const today = new Date().toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" });
  const groups = groupAlerts(alerts, devices);
  const shownGroups = groups.slice(0, MAX_ALERT_GROUPS);
  const hiddenGroups = groups.slice(MAX_ALERT_GROUPS);
  const hiddenAlerts = hiddenGroups.reduce((sum, group) => sum + group.count, 0);
  const trusted = devices.filter((device) => device.is_authorized === 1).length;
  const wins = [
    score >= 80 && `Your security score is ${score} out of 100, a grade of ${grade}.`,
    !alerts.some((alert) => alert.severity === "critical") && "No urgent alerts are open.",
    (traffic.blocked || 0) > 0 && `Home Radar blocked ${plural(traffic.blocked, "dangerous request")} today.`,
    trusted > 0 && `${plural(trusted, "device is", "devices are")} marked as trusted.`,
  ].filter(Boolean).slice(0, 3);
  return <Modal as="article" className="report" backdropClassName="report-backdrop" labelledBy="report-title" onClose={onClose}>
      <div className="report-actions">
        <button className="primary" onClick={() => window.print()}>Print / Save as PDF</button>
        <button onClick={onClose}>Close</button>
      </div>
      <header className="report-head">
        <span className="brand-mark"><DeviceIcon name="radar" /></span>
        <div><p className="kicker">Home security report card</p><h1 id="report-title" tabIndex={-1} data-modal-initial>{household || "Your household"}</h1><p className="subtle">Prepared {today}</p></div>
      </header>
      <section className="report-grade">
        <strong className={`${tone(score)}-text`}>{grade}</strong>
        <div><h2>{gradeVerdict(grade)}</h2><p>Security score {score} of 100</p></div>
      </section>
      <section className="report-stats">
        <div><strong>{status.device_count ?? devices.length}</strong><span>Devices protected</span></div>
        <div><strong>{pending}</strong><span>Need review</span></div>
        <div><strong>{traffic.blocked || 0}</strong><span>Threats blocked today</span></div>
        <div><strong>{alerts.length}</strong><span>Open alerts</span></div>
      </section>
      {wins.length > 0 && <section className="report-section" data-testid="report-wins">
        <h3>What went well</h3>
        <ul className="report-list">{wins.map((win) => <li key={win}>{win}</li>)}</ul>
      </section>}
      <section className="report-section">
        <h3>What needs attention</h3>
        {groups.length > 0 && <p className="subtle">{plural(alerts.length, "open alert")}{groups.length < alerts.length ? `, grouped into ${plural(groups.length, "kind")}` : ""}.</p>}
        {shownGroups.map((group, index) => <div className="report-alert" key={index}>
          <b>{group.count === 1 ? group.alerts[0].title : group.title}{group.simulated ? " (simulated)" : ""}</b>{group.count > 1 && <span className="report-count">{group.count} alerts</span>}
          <p>{group.guide.meaning}</p>
          {group.specifics.length > 0 && <p>{`Seen: ${group.specifics.slice(0, 4).join(", ")}${group.specifics.length > 4 ? ` and ${group.specifics.length - 4} more` : ""}`}</p>}
          {group.deviceNames.length > 0 && <p>{`${group.deviceNames.length === 1 ? "Device" : "Devices"}: ${group.deviceNames.slice(0, 4).join(", ")}${group.deviceNames.length > 4 ? ` and ${group.deviceNames.length - 4} more` : ""}`}</p>}
          <p><i>What to do:</i> {group.guide.action}</p>
        </div>)}
        {hiddenGroups.length > 0 && <p className="report-more">…and {plural(hiddenAlerts, "more alert")} in {plural(hiddenGroups.length, "other kind")}: {hiddenGroups.map((group) => `${group.count === 1 ? group.alerts[0].title : group.title} (${group.count})`).join(", ")}. See the Alerts page for every one.</p>}
        {!alerts.length && <p>Nothing right now. Your network is quiet.</p>}
      </section>
      {(privacyTotals?.dns_queries > 0 || extras.vulnerabilities?.status || bedtimes.length > 0) && <section className="report-section" data-testid="report-privacy-security">
        <h3>Privacy and security</h3>
        <ul className="report-list">
          {privacyTotals?.dns_queries > 0 && <li>{privacyTotals.tracker_requests
            ? `Your devices contacted ${plural(privacyTotals.companies || 0, "tracking company", "tracking companies")} ${Number(privacyTotals.tracker_requests).toLocaleString()} times in the last 24 hours${topCompany ? `, most often ${topCompany}` : ""}. Home Radar blocked ${Number(privacyTotals.blocked_requests || 0).toLocaleString()} of them.`
            : "None of your devices contacted a known tracking company in the last 24 hours."}</li>}
          {extras.vulnerabilities?.status === "catalog_empty" && <li>{extras.vulnerabilities.message}</li>}
          {extras.vulnerabilities?.status === "ok" && <li>{vulnerable.length
            ? `${plural(vulnerable.length, "device comes", "devices come")} from makers with actively exploited vulnerabilities on CISA's list: ${vulnerable.map((entry) => entry.name).join(", ")}. That doesn't mean they're affected; keep their software up to date.`
            : "No device matched a maker on CISA's list of actively exploited vulnerabilities."}</li>}
          {bedtimes.map((entry) => <li key={entry.device_id}>Bedtime for {entry.name}: {formatClock(entry.block_start) && formatClock(entry.block_end) ? `every night, ${formatClock(entry.block_start)} to ${formatClock(entry.block_end)}` : entry.summary}.</li>)}
        </ul>
      </section>}
      <section className="report-section">
        <h3>Your next 3 steps</h3>
        <ol>{tips.map((tip) => <li key={tip}>{tip}</li>)}</ol>
      </section>
      <section className="report-section report-devices">
        <h3>Devices on your network</h3>
        <table className="report-table">
          <thead><tr><th>Device</th><th>Type</th><th>Status</th><th>Trust</th></tr></thead>
          <tbody>{devices.map((device) => <tr key={device.id}><td>{deviceName(device)}</td><td>{deviceTypeLabel(device.device_type)}</td><td>{stateLabel(device).label}</td><td>{device.trust_score ?? "-"}</td></tr>)}</tbody>
        </table>
        {!devices.length && <p>No devices discovered yet. Run a scan first.</p>}
      </section>
      <footer className="report-foot">Generated by Home Radar, free and open-source home network security. Your network data stays on your own computer.</footer>
  </Modal>;
}
