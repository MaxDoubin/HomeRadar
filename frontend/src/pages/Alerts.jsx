import React, { useEffect, useRef, useState } from "react";
import { Icon } from "../icons";
import { explainAlert } from "../insights";
import { alertInfo } from "../lib/status";
import { Slot } from "../components/Slot";
import { AlertGuide, SimulatedTag } from "../components/AlertGuide";
import { translateBackend } from "../lib/backendText";
import { dateTimeLabel } from "../lib/clock";
import { t, tc } from "../lib/i18n";

const FILTERS = [
  { id: "all", label: "All", test: () => true },
  { id: "attention", label: "Needs attention", test: (alert) => alertInfo(alert).tone !== "info" },
  { id: "threats", label: "Threats", test: (alert) => alertInfo(alert).tone === "danger" },
  { id: "info", label: "For your information", test: (alert) => alertInfo(alert).tone === "info" },
  { id: "simulated", label: "Simulated", test: (alert) => explainAlert(alert).simulated },
];

const RANK = { danger: 2, warn: 1, info: 0 };
const when = (alert) => dateTimeLabel(new Date(alert.created_at));
const time = (alert) => new Date(alert.created_at).getTime() || 0;

// Identical repeats (same title on the same device) collapse into one card with a count.
export function groupAlerts(alerts) {
  const groups = new Map();
  for (const alert of alerts) {
    const key = `${alert.title}\u0000${alert.device_id ?? ""}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(alert);
  }
  return [...groups.entries()].map(([key, items]) => {
    const sorted = [...items].sort((a, b) => time(b) - time(a));
    const severity = sorted.map((alert) => alertInfo(alert)).sort((a, b) => RANK[b.tone] - RANK[a.tone])[0];
    return { key, items: sorted, lead: sorted[0], severity };
  });
}

export function Alerts({ alerts, onResolve, onAlertAction, onNavigate, onReload, freshAlertIds = new Set() }) {
  const [filter, setFilter] = useState("all");
  const [expanded, setExpanded] = useState(() => new Set());
  const [confirming, setConfirming] = useState(false);
  const [progress, setProgress] = useState(null);
  const [failed, setFailed] = useState([]);
  const [resolvedCount, setResolvedCount] = useState(0);
  const mounted = useRef(true);
  const cancelRef = useRef(null);
  useEffect(() => () => { mounted.current = false; }, []);
  useEffect(() => { if (confirming) cancelRef.current?.focus(); }, [confirming]);

  const active = FILTERS.find((entry) => entry.id === filter) || FILTERS[0];
  const shown = alerts.filter(active.test);
  const groups = groupAlerts(shown);
  const busy = progress !== null;

  // One resolve call per alert, one at a time; anything that fails is kept so it can be retried.
  const resolveMany = async (ids) => {
    setConfirming(false);
    setFailed([]);
    setResolvedCount(0);
    const failures = [];
    let done = 0;
    for (const id of ids) {
      if (mounted.current) setProgress({ done, total: ids.length });
      try {
        await onResolve(id);
      } catch {
        failures.push(id);
      }
      done += 1;
    }
    if (!mounted.current) return;
    setProgress(null);
    setFailed(failures);
    setResolvedCount(ids.length - failures.length);
  };
  const toggle = (key) => setExpanded((current) => { const next = new Set(current); if (next.has(key)) next.delete(key); else next.add(key); return next; });

  return <section>
    <div className="page-heading"><div><h1>{t("Alerts")}</h1><p className="subtle">{t("Every alert explained in plain words, with what to do next.")}</p></div></div>
    {alerts.length > 0 && <div className="alert-toolbar">
      <div className="chips" role="group" aria-label={t("Filter alerts")}>
        {FILTERS.map((entry) => <button key={entry.id} className="chip" aria-pressed={filter === entry.id} onClick={() => { setFilter(entry.id); setConfirming(false); }}>{tc("alerts", entry.label)} <b>{alerts.filter(entry.test).length}</b></button>)}
      </div>
      {shown.length > 0 && !confirming && <button onClick={() => setConfirming(true)} disabled={busy}>{t("Resolve all shown ({count})", { count: shown.length })}</button>}
    </div>}
    {confirming && <div className="confirm-bar" role="group" aria-label={t("Confirm resolving alerts")}>
      <p><b>{shown.length === 1 ? t("Resolve 1\u00a0alert?") : t("Resolve {count}\u00a0alerts?", { count: shown.length })}</b> {t("They will be marked as handled and leave this list. Nothing on your network changes.")}</p>
      <div className="alert-actions">
        <button className="primary" onClick={() => resolveMany(shown.map((alert) => alert.id))}>{shown.length === 1 ? t("Yes, resolve it") : t("Yes, resolve them all")}</button>
        <button ref={cancelRef} onClick={() => setConfirming(false)}>{t("Cancel")}</button>
      </div>
    </div>}
    <div aria-live="polite">
      {busy && <p className="bulk-status" role="status">{t("Resolving {current} of {total}…", { current: Math.min(progress.done + 1, progress.total), total: progress.total })}</p>}
      {!busy && failed.length > 0 && <div className="bulk-status bulk-failed" role="alert">
        <p>{resolvedCount > 0 ? `${resolvedCount === 1 ? t("1\u00a0alert resolved.") : t("{count}\u00a0alerts resolved.", { count: resolvedCount })} ` : ""}{failed.length === 1 ? t("1\u00a0alert couldn't be resolved.") : t("{count}\u00a0alerts couldn't be resolved.", { count: failed.length })} {t("They are still open.")}</p>
        <button onClick={() => resolveMany(failed)}>{t("Try again")}</button>
      </div>}
      {!busy && failed.length === 0 && resolvedCount > 0 && <p className="bulk-status good-text" role="status"><Icon name="check" /> {resolvedCount === 1 ? t("1\u00a0alert resolved.") : t("{count}\u00a0alerts resolved.", { count: resolvedCount })}</p>}
    </div>
    <div className="alert-list">
      {groups.length > 0 && <h2 className="sr-only">{t("Open alerts")}</h2>}
      {groups.map((group) => {
        const { lead, severity, items } = group;
        const many = items.length > 1;
        const open = expanded.has(group.key);
        const fresh = items.some((alert) => freshAlertIds.has(alert.id));
        return <article className={`alert-card ${severity.tone}${fresh ? " alert-new" : ""}`} key={group.key}>
          <i className={`sev ${severity.tone}`} aria-hidden="true" />
          <div className="alert-body">
            <p className="alert-meta"><span className={`${severity.tone}-text`}>{t(severity.label)}</span><SimulatedTag alert={lead} />{many && <span className="count-badge">{t("{count} times", { count: items.length })}</span>}<time dateTime={lead.created_at}>{many ? t("Latest {time}", { time: when(lead) }) : when(lead)}</time></p>
            <h3>{translateBackend(lead.title, lead.device)}</h3>
            <AlertGuide alert={lead} onAct={onAlertAction} onResolve={onResolve} onNavigate={onNavigate} />
            <Slot name="alerts" only={(entry) => entry.match(lead)} alert={lead} reload={onReload} onNavigate={onNavigate} />
            <details className="alert-detail"><summary>{t("Technical details")}</summary><p>{translateBackend(lead.description, lead.device)}</p></details>
            {many && <>
              <button className="text-button show-all" aria-expanded={open} onClick={() => toggle(group.key)}>{open ? t("Hide the repeats") : t("Show all {count}", { count: items.length })}</button>
              {open && <ul className="alert-repeats">
                {items.map((alert) => <li key={alert.id}><time dateTime={alert.created_at}>{when(alert)}</time><button disabled={busy} onClick={() => resolveMany([alert.id])} aria-label={t("Resolve the alert from {time}", { time: when(alert) })}>{t("Resolve")}</button></li>)}
              </ul>}
            </>}
          </div>
          <button className="resolve" disabled={busy} onClick={() => resolveMany(items.map((alert) => alert.id))}>{many ? t("Resolve all {count}", { count: items.length }) : t("Resolve")}</button>
        </article>;
      })}
      {!alerts.length && <div className="panel empty-state calm"><span className="calm-badge" aria-hidden="true"><Icon name="check" /></span><h2>{t("All clear")}</h2><p className="subtle">{t("No open alerts. New ones will show up here.")}</p></div>}
      {alerts.length > 0 && !groups.length && <div className="panel empty-state"><h2>{t("Nothing in “{filter}”", { filter: tc("alerts", active.label) })}</h2><p className="subtle">{t("None of your open alerts fit this view.")}</p><button onClick={() => setFilter("all")}>{t("Show all alerts")}</button></div>}
    </div>
  </section>;
}
