import React, { useEffect, useState } from "react";
import { api } from "../api";
import { DeviceIcon } from "../icons";
import {
  entryName, deviceName, deviceTypeLabel, explainAlert, reportTips,
} from "../insights";
import { blockStats, coverage } from "../lib/blockStats";
import { householdGrade } from "../lib/grade";
import { translateBackend } from "../lib/backendText";
import { getLanguage, t } from "../lib/i18n";
import { clockRange, endSentence } from "../lib/clock";
import { stateLabel, tone } from "../lib/status";
import { Modal } from "../components/Modal";

const MAX_ALERT_GROUPS = 8;
// "This week" tiles, in order; zero counts are left out so the printed page stays short.
const WEEK_STATS = [
  ["threats_stopped", "Threats stopped"],
  ["trackers_blocked", "Trackers blocked"],
  ["new_devices", "New devices"],
  ["alerts_raised", "Alerts raised"],
  ["alerts_resolved", "Alerts handled"],
  ["pauses", "Internet pauses"],
];
const IMPACT_STATS = [
  ["threats_stopped", "Threats stopped"],
  ["trackers_blocked", "Trackers blocked"],
  // Every device seen and every day running, protected or not (see ImpactCard).
  ["devices_protected", "Devices watched over"],
  ["days_protected", "Days with Home Radar"],
];
const MAX_HIGHLIGHTS = 5;
// /impact sends { value, label } per number; accept a bare number too.
const impactValue = (entry) => { const value = Number(entry && typeof entry === "object" ? entry.value : entry); return Number.isFinite(value) ? value : null; };
const SEVERITY_ORDER = { critical: 0, high: 1, warning: 1, medium: 2, low: 3, info: 4 };

// Alerts of the same kind ("Suspicious connection: 1.2.3.4", "Suspicious connection: 5.6.7.8")
// become one entry with a count, most serious first. Unrecognised alerts group by exact title.
export function groupAlerts(alerts = [], devices = []) {
  const groups = new Map();
  alerts.forEach((alert) => {
    const guide = explainAlert(alert);
    const key = guide.kind === "general" ? `title:${alert.title}` : guide.kind;
    if (!groups.has(key)) groups.set(key, { title: (translateBackend(alert.title, alert.device) || t("Alert")).split(":")[0].trim(), alerts: [], rank: 9 });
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
  const blocks = blockStats(traffic);
  // With the breakdown, only real threats count as "dangerous"; without it, keep the old total.
  const dangerous = blocks.split ? blocks.threats : blocks.total;
  const [household, setHousehold] = useState("");
  const [extras, setExtras] = useState({});
  useEffect(() => {
    let cancelled = false;
    api("/settings").then((result) => { if (!cancelled) setHousehold(result?.household_name || ""); }).catch(() => {});
    const sources = { vulnerabilities: "/vulnerabilities", privacy: "/privacy/report?hours=24", bedtime: "/bedtime", week: "/timeline/weekly-summary", impact: "/impact", protection: "/protection/status" };
    Promise.allSettled(Object.values(sources).map((path) => api(path))).then((results) => {
      if (cancelled) return;
      const loaded = {};
      Object.keys(sources).forEach((key, index) => { if (results[index].status === "fulfilled") loaded[key] = results[index].value; });
      setExtras(loaded);
    });
    return () => { cancelled = true; };
  }, []);
  // Same helpers as Home, so the printed numbers match what the page shows.
  const graded = householdGrade(status);
  const score = graded.score;
  const grade = graded.letter;
  const deviceCount = status.device_count ?? devices.length;
  const cover = coverage(extras.protection, status, deviceCount);
  const pending = devices.filter((device) => device.is_authorized === 0).length;
  const tips = reportTips({ devices, alerts, extras });
  const privacyTotals = extras.privacy?.totals;
  const topCompany = extras.privacy?.top_companies?.[0]?.company;
  const vulnerable = (extras.vulnerabilities?.devices || []).filter((entry) => entry.status === "catalog_matches" && entry.kev_count > 0);
  const bedtimes = extras.bedtime?.devices || [];
  const locale = getLanguage() === "es" ? "es-US" : "en-US";
  const weekCounts = extras.week?.counts || {};
  const weekStats = WEEK_STATS.map(([key, label]) => [key, label, Number(weekCounts[key])]).filter(([, , value]) => value > 0);
  const weekHighlights = Array.isArray(extras.week?.highlights) ? extras.week.highlights.filter((line) => typeof line === "string" && line.trim()).slice(0, MAX_HIGHLIGHTS) : [];
  const showWeek = Boolean(extras.week?.counts) || weekHighlights.length > 0;
  const impactStats = IMPACT_STATS.map(([key, label]) => [key, label, impactValue(extras.impact?.[key])]).filter(([, , value]) => value !== null);
  const sinceDate = extras.impact?.since ? new Date(extras.impact.since) : null;
  const sinceLabel = sinceDate && !Number.isNaN(sinceDate.getTime()) ? sinceDate.toLocaleDateString(locale, { year: "numeric", month: "long", day: "numeric" }) : "";
  const today = new Date().toLocaleDateString(locale, { year: "numeric", month: "long", day: "numeric" });
  const groups = groupAlerts(alerts, devices);
  const shownGroups = groups.slice(0, MAX_ALERT_GROUPS);
  const hiddenGroups = groups.slice(MAX_ALERT_GROUPS);
  const hiddenAlerts = hiddenGroups.reduce((sum, group) => sum + group.count, 0);
  const trusted = devices.filter((device) => device.is_authorized === 1).length;
  const wins = [
    score >= 80 && grade && t("Your security score is {score} out of 100, a grade of {grade}.", { score, grade }),
    !alerts.some((alert) => alert.severity === "critical") && t("No urgent alerts are open."),
    dangerous > 0 && (dangerous === 1 ? t("Home Radar blocked {count}\u00a0dangerous request today.", { count: 1 }) : t("Home Radar blocked {count}\u00a0dangerous requests today.", { count: dangerous })),
    trusted > 0 && (trusted === 1 ? t("{count}\u00a0device is marked as trusted.", { count: 1 }) : t("{count}\u00a0devices are marked as trusted.", { count: trusted })),
  ].filter(Boolean).slice(0, 3);
  const grouped = groups.length < alerts.length;
  const openSummary = alerts.length === 1 ? t("{count}\u00a0open alert.", { count: 1 })
    : !grouped ? t("{count}\u00a0open alerts.", { count: alerts.length })
    : groups.length === 1 ? t("{count}\u00a0open alerts, grouped into {groups}\u00a0kind.", { count: alerts.length, groups: 1 })
    : t("{count}\u00a0open alerts, grouped into {groups}\u00a0kinds.", { count: alerts.length, groups: groups.length });
  const hiddenList = hiddenGroups.map((group) => `${group.count === 1 ? translateBackend(group.alerts[0].title, group.alerts[0].device) : group.title} (${group.count})`).join(", ");
  const hiddenVars = { alerts: hiddenAlerts, kinds: hiddenGroups.length, list: hiddenList };
  const hiddenSummary = hiddenAlerts === 1 ? t("…and {alerts}\u00a0more alert in {kinds}\u00a0other kind: {list}. See the Alerts page for every one.", hiddenVars)
    : hiddenGroups.length === 1 ? t("…and {alerts}\u00a0more alerts in {kinds}\u00a0other kind: {list}. See the Alerts page for every one.", hiddenVars)
    : t("…and {alerts}\u00a0more alerts in {kinds}\u00a0other kinds: {list}. See the Alerts page for every one.", hiddenVars);
  const trackerSummary = () => {
    if (!privacyTotals.tracker_requests) return t("None of your devices contacted a known tracking company in the last 24 hours.");
    const vars = { count: privacyTotals.companies || 0, times: Number(privacyTotals.tracker_requests).toLocaleString(), blocked: Number(privacyTotals.blocked_requests || 0).toLocaleString(), company: topCompany };
    if (vars.count === 1) return topCompany
      ? t("Your devices contacted {count}\u00a0tracking company {times} times in the last 24 hours, most often {company}. Home Radar blocked {blocked} of them.", vars)
      : t("Your devices contacted {count}\u00a0tracking company {times} times in the last 24 hours. Home Radar blocked {blocked} of them.", vars);
    return topCompany
      ? t("Your devices contacted {count}\u00a0tracking companies {times} times in the last 24 hours, most often {company}. Home Radar blocked {blocked} of them.", vars)
      : t("Your devices contacted {count}\u00a0tracking companies {times} times in the last 24 hours. Home Radar blocked {blocked} of them.", vars);
  };
  const seenLine = (list) => list.length > 4
    ? t("Seen: {list} and {more} more", { list: list.slice(0, 4).join(", "), more: list.length - 4 })
    : t("Seen: {list}", { list: list.join(", ") });
  const deviceLine = (list) => list.length === 1 ? t("Device: {list}", { list: list[0] })
    : list.length > 4 ? t("Devices: {list} and {more} more", { list: list.slice(0, 4).join(", "), more: list.length - 4 })
    : t("Devices: {list}", { list: list.join(", ") });
  return <Modal as="article" className="report" backdropClassName="report-backdrop" labelledBy="report-title" onClose={onClose}>
      <div className="report-actions">
        <button className="primary" onClick={() => window.print()}>{t("Print / Save as PDF")}</button>
        <button onClick={onClose}>{t("Close")}</button>
      </div>
      <header className="report-head">
        <span className="brand-mark"><DeviceIcon name="radar" /></span>
        <div><p className="kicker">{t("Home security report card")}</p><h1 id="report-title" tabIndex={-1} data-modal-initial>{household || t("Your household")}</h1><p className="subtle">{t("Prepared {date}", { date: today })}</p></div>
      </header>
      <section className="report-grade">
        {grade ? <strong className={`${tone(score)}-text`}>{grade}</strong> : <strong aria-label={t("No grade yet")}>–</strong>}
        <div><h2>{graded.verdict}</h2>{grade && <p>{t("Security score {score} of 100", { score })}</p>}</div>
      </section>
      <section className={blocks.split ? "report-stats split" : "report-stats"}>
        {cover.known
          ? <div data-testid="report-stat-devices"><strong>{cover.level === "protected" ? cover.total : t("{covered} of {total}", { covered: cover.covered, total: cover.total })}</strong><span>{t("Devices protected")}</span></div>
          : <div data-testid="report-stat-devices"><strong>{deviceCount}</strong><span>{t("Devices on your network")}</span></div>}
        <div><strong>{pending}</strong><span>{t("Need review")}</span></div>
        {blocks.split
          ? <><div data-testid="report-stat-threats"><strong>{blocks.threats}</strong><span>{t("Threats stopped today")}</span></div>
            <div data-testid="report-stat-trackers"><strong>{blocks.trackers}</strong><span>{t("Ads & trackers blocked")}</span></div></>
          : <div data-testid="report-stat-blocked"><strong>{blocks.total}</strong><span>{t("Blocked lookups today")}</span></div>}
        <div><strong>{alerts.length}</strong><span>{t("Open alerts")}</span></div>
      </section>
      {showWeek && <section className="report-section report-week" data-testid="report-week">
        <h3>{t("This week")}</h3>
        <p className="subtle">{t("The last 7 days on your network.")}</p>
        {weekStats.length > 0
          ? <dl className="report-tiles">{weekStats.map(([key, label, value]) => <div key={key}><dt>{t(label)}</dt><dd>{value.toLocaleString(locale)}</dd></div>)}</dl>
          : <p>{t("A quiet week. Nothing needed your attention.")}</p>}
        {weekHighlights.length > 0 && <>
          <h4>{t("Highlights")}</h4>
          <ul className="report-list">{weekHighlights.map((line, index) => <li key={`${index}-${line}`}>{translateBackend(line, extras.week.devices)}</li>)}</ul>
        </>}
      </section>}
      {impactStats.length > 0 && <section className="report-section report-impact" data-testid="report-impact">
        <h3>{t("Since you started")}</h3>
        <p className="subtle">{sinceLabel ? t("Everything Home Radar has done for your home since {date}.", { date: sinceLabel }) : t("Everything Home Radar has done for your home so far.")}</p>
        <dl className="report-tiles">{impactStats.map(([key, label, value]) => <div key={key}><dt>{t(label)}</dt><dd>{value.toLocaleString(locale)}</dd></div>)}</dl>
      </section>}
      {wins.length > 0 && <section className="report-section" data-testid="report-wins">
        <h3>{t("What went well")}</h3>
        <ul className="report-list">{wins.map((win) => <li key={win}>{win}</li>)}</ul>
      </section>}
      <section className="report-section">
        <h3>{t("What needs attention")}</h3>
        {groups.length > 0 && <p className="subtle">{openSummary}</p>}
        {shownGroups.map((group, index) => <div className="report-alert" key={index}>
          <b>{group.count === 1 ? translateBackend(group.alerts[0].title, group.alerts[0].device) : group.title}{group.simulated ? ` ${t("(simulated)")}` : ""}</b>{group.count > 1 && <span className="report-count">{t("{count} alerts", { count: group.count })}</span>}
          <p>{group.guide.meaning}</p>
          {group.specifics.length > 0 && <p>{seenLine(group.specifics)}</p>}
          {group.deviceNames.length > 0 && <p>{deviceLine(group.deviceNames)}</p>}
          <p><i>{t("What to do:")}</i> {group.guide.action}</p>
        </div>)}
        {hiddenGroups.length > 0 && <p className="report-more">{hiddenSummary}</p>}
        {!alerts.length && <p>{t("Nothing right now. Your network is quiet.")}</p>}
      </section>
      {(privacyTotals?.dns_queries > 0 || extras.vulnerabilities?.status || bedtimes.length > 0) && <section className="report-section" data-testid="report-privacy-security">
        <h3>{t("Privacy and security")}</h3>
        <ul className="report-list">
          {privacyTotals?.dns_queries > 0 && <li>{trackerSummary()}</li>}
          {extras.vulnerabilities?.status === "catalog_empty" && <li>{translateBackend(extras.vulnerabilities.message)}</li>}
          {extras.vulnerabilities?.status === "ok" && <li>{vulnerable.length
            ? t(vulnerable.length === 1 ? "{count}\u00a0device comes from makers with actively exploited vulnerabilities on CISA's list: {names}. That doesn't mean they're affected; keep their software up to date." : "{count}\u00a0devices come from makers with actively exploited vulnerabilities on CISA's list: {names}. That doesn't mean they're affected; keep their software up to date.", { count: vulnerable.length, names: vulnerable.map((entry) => entryName(entry)).join(", ") })
            : t("No device matched a maker on CISA's list of actively exploited vulnerabilities.")}</li>}
          {bedtimes.map((entry) => <li key={entry.device_id}>{endSentence(clockRange(entry.block_start, entry.block_end) ? t("Bedtime for {name}: every night, {window}.", { name: entryName(entry), window: clockRange(entry.block_start, entry.block_end) }) : t("Bedtime for {name}: {summary}", { name: entryName(entry), summary: translateBackend(entry.summary) }))}</li>)}
        </ul>
      </section>}
      <section className="report-section">
        <h3>{t("Your next 3 steps")}</h3>
        <ol>{tips.map((tip) => <li key={tip}>{tip}</li>)}</ol>
      </section>
      <section className="report-section report-devices">
        <h3>{t("Devices on your network")}</h3>
        <table className="report-table">
          <thead><tr><th>{t("Device")}</th><th>{t("Type")}</th><th>{t("Status")}</th><th>{t("Trust")}</th></tr></thead>
          <tbody>{devices.map((device) => <tr key={device.id}><td>{deviceName(device)}</td><td>{deviceTypeLabel(device.device_type)}</td><td>{stateLabel(device).label}</td><td>{device.trust_score ?? "-"}</td></tr>)}</tbody>
        </table>
        {!devices.length && <p>{t("No devices discovered yet. Run a scan first.")}</p>}
      </section>
      <footer className="report-foot">{t("Generated by Home Radar, free and open-source home network security. Your network data stays on your own computer.")}</footer>
  </Modal>;
}
