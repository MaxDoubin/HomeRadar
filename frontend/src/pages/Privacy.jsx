import React, { useEffect, useState } from "react";
import { api } from "../api";
import { DeviceIcon, Icon } from "../icons";
import { above, below, Slot } from "../components/Slot";
import { YourData } from "../components/YourData";
import { entryName, plural } from "../insights";
import { t } from "../lib/i18n";
import { translateBackend } from "../lib/backendText";
import { formatNumber } from "../lib/clock";

const PERIODS = [{ hours: 24, label: "Last 24 hours" }, { hours: 168, label: "Last 7 days" }];

export function Privacy({ onNavigate, onOpenDevice }) {
  const [hours, setHours] = useState(24);
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setError("");
    api(`/privacy/report?hours=${hours}`)
      .then((result) => { if (!cancelled) setReport(result); })
      .catch((err) => { if (!cancelled) { setReport(null); setError(err.message || "error"); } });
    return () => { cancelled = true; };
  }, [hours, attempt]);
  const totals = report?.totals || {};
  const companies = report?.top_companies || [];
  const devices = report?.devices || [];
  const period = hours === 24 ? "the last 24 hours" : "the last 7 days";
  return <section className="privacy" data-testid="privacy-page">
    <div className="page-heading">
      <div><h1>{t("Who's tracking you?")}</h1><p className="subtle">{t("The advertising and analytics companies your devices contact, from the website lookups Home Radar handles.")}</p></div>
      <div className="segmented" role="group" aria-label={t("Time period")}>
        {PERIODS.map((item) => <button key={item.hours} className={hours === item.hours ? "selected" : ""} aria-pressed={hours === item.hours} onClick={() => setHours(item.hours)}>{t(item.label)}</button>)}
      </div>
    </div>
    <Slot name="privacy" only={above} onNavigate={onNavigate} />
    {error && <div className="panel empty-state"><Icon name="privacy" /><h2>{t("Couldn't load the report")}</h2><p className="subtle">{t("Home Radar didn't answer. Check that it's running, then try again.")}</p><div className="row-center"><button onClick={() => setAttempt((value) => value + 1)}>{t("Try again")}</button></div></div>}
    {!error && !report && <p className="empty">{t("Loading…")}</p>}
    {report && !totals.dns_queries && <div className="panel empty-state"><Icon name="privacy" /><h2>{t("Nothing to report yet")}</h2><p className="subtle">{t("This fills in once your devices use Home Radar for their website lookups (DNS). The Settings page explains how to turn that on.")}</p></div>}
    {report && totals.dns_queries > 0 && <>
      <section className="summary compact" aria-label={t("Tracking summary")}>
        <div className="fact"><b>{formatNumber(totals.tracker_requests)}</b><span>{t("tracker requests")}</span></div>
        <div className="fact"><b>{totals.companies || 0}</b><span>{totals.companies === 1 ? t("company seen") : t("companies seen")}</span></div>
        <div className="fact"><b className="good-text">{formatNumber(totals.blocked_requests)}</b><span>{t("blocked by Home Radar")}</span></div>
      </section>
      {!totals.tracker_requests
        ? <div className="panel empty-state"><Icon name="shield" /><h2>{t("No trackers seen")}</h2><p className="subtle">{t("None of your devices contacted a known tracking company in {period}.", { period: t(period) })}</p></div>
        : <div className="overview-columns">
          <article className="panel">
            <header><h2>{t("Top companies")}</h2></header>
            <ol className="company-list">{companies.map((company) => <li key={company.company}>
              <span><strong>{company.company}</strong><small>{translateBackend(company.category)} · {plural(company.devices || 0, "device")}</small></span>
              <span className="company-count"><b>{formatNumber(company.requests)}</b><small>{company.blocked ? t("{count} blocked", { count: formatNumber(company.blocked) }) : t("none blocked")}</small></span>
            </li>)}</ol>
          </article>
          <article className="panel">
            <header><h2>{t("By device")}</h2></header>
            {devices.map((device) => {
              const share = device.dns_queries ? Math.round((device.tracker_requests / device.dns_queries) * 100) : 0;
              return <button className="privacy-device" key={device.device_id} onClick={() => onOpenDevice?.(device.device_id)}>
                <span className="device-avatar"><DeviceIcon type={device.device_type} /></span>
                <span>
                  <strong>{entryName(device)}</strong>
                  <small>{t("{trackers} of {lookups} lookups ({share}%) went to trackers", { trackers: formatNumber(device.tracker_requests), lookups: formatNumber(device.dns_queries), share })}</small>
                  <small className="company-chips">{(device.companies || []).slice(0, 3).map((company) => <span key={company.company}>{company.company}</span>)}</small>
                </span>
              </button>;
            })}
          </article>
        </div>}
    </>}
    <Slot name="privacy" only={below} onNavigate={onNavigate} />
    <YourData />
    <p className="footnote">{t("Home Radar compares each website lookup against a hand-checked list of well-known advertising, analytics, and device-telemetry domains. The check happens on this computer; nothing is sent anywhere.")} {onNavigate && <button className="text-button" onClick={() => onNavigate("Traffic")}>{t("See all website lookups")}</button>}</p>
  </section>;
}
