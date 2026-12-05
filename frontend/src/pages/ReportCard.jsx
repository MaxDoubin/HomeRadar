import React, { useEffect, useState } from "react";
import { api } from "../api";
import { DeviceIcon } from "../icons";
import {
  deviceName, deviceTypeLabel, explainAlert, formatClock, gradeVerdict, letterGrade, plural, reportTips,
} from "../insights";
import { stateLabel, tone } from "../lib/status";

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
  return <div className="report-backdrop" role="dialog" aria-modal="true" aria-labelledby="report-title">
    <article className="report">
      <div className="report-actions">
        <button className="primary" onClick={() => window.print()}>Print / Save as PDF</button>
        <button onClick={onClose}>Close</button>
      </div>
      <header className="report-head">
        <span className="brand-mark"><DeviceIcon name="radar" /></span>
        <div><p className="kicker">Home security report card</p><h1 id="report-title">{household || "Your household"}</h1><p className="subtle">{today}</p></div>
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
      <section className="report-section">
        <h3>What needs attention</h3>
        {alerts.slice(0, 5).map((alert) => {
          const guide = explainAlert(alert);
          return <div className="report-alert" key={alert.id}><b>{alert.title}{guide.simulated ? " (simulated)" : ""}</b><p>{guide.meaning}</p><p><i>What to do:</i> {guide.action}</p></div>;
        })}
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
      <section className="report-section">
        <h3>Devices on your network</h3>
        <table className="report-table">
          <thead><tr><th>Device</th><th>Type</th><th>Status</th><th>Trust</th></tr></thead>
          <tbody>{devices.map((device) => <tr key={device.id}><td>{deviceName(device)}</td><td>{deviceTypeLabel(device.device_type)}</td><td>{stateLabel(device).label}</td><td>{device.trust_score ?? "-"}</td></tr>)}</tbody>
        </table>
        {!devices.length && <p>No devices discovered yet. Run a scan first.</p>}
      </section>
      <footer className="report-foot">Generated by Home Radar, free and open-source home network security. Your network data stays on your own computer.</footer>
    </article>
  </div>;
}
