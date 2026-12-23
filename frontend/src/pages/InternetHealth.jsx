import React, { useCallback, useEffect, useState } from "react";
import { Icon } from "../icons";
import { plural } from "../insights";
import {
  getHealthHistory, getHealthStatus, getOutages, getRouterCheckup, runHealthCheck, runRouterCheckup,
} from "../lib/protectionApi";
import { timeAgo } from "../lib/time";
import { dateTimeLabel } from "../lib/clock";
import { above, below, Slot } from "../components/Slot";
import { t } from "../lib/i18n";
import { translateBackend } from "../lib/backendText";

const STATUS = {
  online: { tone: "good", icon: "internet", title: "Your internet is working" },
  degraded: { tone: "warn", icon: "internet", title: "Your internet is slow or unreliable" },
  offline: { tone: "bad", icon: "stop", title: "Your internet is down" },
  unknown: { tone: "off", icon: "internet", title: "Checking your internet" },
};
// A new home: "down" would claim that something stopped working.
const NEVER_ONLINE = { tone: "warn", icon: "internet", title: "Not connected to the internet yet" };
const RANGES = [{ key: "24h", label: "Last 24 hours", seconds: 86400, words: "24 hours" }, { key: "7d", label: "Last 7 days", seconds: 604800, words: "7 days" }];

export function formatDuration(seconds) {
  const total = Math.max(0, Math.round(seconds || 0));
  if (total < 60) return t("{n} sec", { n: total });
  const minutes = Math.round(total / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

function formatWhen(value) {
  return dateTimeLabel(new Date(value), { weekday: "short", month: "short", day: "numeric" });
}

const median = (values) => {
  const sorted = values.filter((v) => typeof v === "number").sort((a, b) => a - b);
  if (!sorted.length) return null;
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};

const HOUR = 3600;

// How many seconds of the period the checks really cover. Home Radar may have been installed
// this morning or switched off for the night, and no check means nothing is known. A bucket
// stands for the time up to the next one, unless that one is much later than usual.
export function secondsCovered(history) {
  const size = history?.bucket_seconds || 600;
  const starts = (history?.buckets || []).map((b) => new Date(b.start).getTime() / 1000).filter((s) => !Number.isNaN(s)).sort((a, b) => a - b);
  if (!starts.length) return 0;
  const steps = starts.slice(1).map((start, index) => start - starts[index]);
  const usual = Math.max(size, median(steps) || 0);
  return steps.reduce((sum, step) => sum + (step > usual * 2 ? size : step), size);
}

const MOST = 0.9; // of a period: enough to speak for the whole of it

export function describeHistory(history, words) {
  const buckets = history?.buckets || [];
  // "the last 24 hours" / "the last 7 days" are translated whole so Spanish gets the right gender.
  const period = t(`the last ${words}`);
  if (!buckets.length) return t("No internet checks were recorded in {period} yet.", { period });
  const covered = secondsCovered(history);
  if (covered < HOUR) return t("Home Radar has only just started checking. Come back tomorrow for a full day.");
  const pct = typeof history.availability_pct === "number" ? Number(history.availability_pct.toFixed(1)) : null;
  const parts = [];
  if (covered >= RANGES.find((item) => item.words === words).seconds * MOST) {
    parts.push(pct === null ? t("Showing {period}.", { period }) : t("Your internet was available {pct}% of {period}.", { pct, period }));
  } else {
    const hours = Math.round(covered / HOUR);
    parts.push(hours === 1 ? t("Home Radar has checks for about 1 hour of {period}.", { period })
      : hours < 48 ? t("Home Radar has checks for about {hours} hours of {period}.", { hours, period })
        : t("Home Radar has checks for about {days} days of {period}.", { days: Math.round(hours / 24), period }));
    if (pct !== null) parts.push(t("Your internet was available {pct}% of that time.", { pct }));
  }
  const typical = median(buckets.map((b) => b.dns_ms_avg));
  if (typical !== null) parts.push(t("A typical website lookup took {ms} ms.", { ms: Math.round(typical) }));
  const slow = Math.max(...buckets.map((b) => b.https_ms_max ?? 0));
  if (slow > 0) parts.push(t("The slowest web check took {ms} ms.", { ms: Math.round(slow) }));
  return parts.join(" ");
}

export function HealthChart({ history, range }) {
  const buckets = history?.buckets || [];
  const info = RANGES.find((item) => item.key === range) || RANGES[0];
  const summary = describeHistory(history, info.words);
  if (!buckets.length) return <p className="chart-empty">{summary}</p>;
  const size = history.bucket_seconds || 600;
  const slots = Math.max(1, Math.round(info.seconds / size));
  const times = buckets.map((b) => new Date(b.start).getTime()).filter((t) => !Number.isNaN(t));
  const end = Math.max(...times) + size * 1000;
  const first = end - info.seconds * 1000;
  const slotOf = (b) => Math.min(slots - 1, Math.max(0, Math.floor((new Date(b.start).getTime() - first) / (size * 1000))));
  const width = 100 / slots;
  const maxMs = Math.max(50, ...buckets.map((b) => Math.max(b.dns_ms_avg || 0, b.https_ms_avg || 0)));
  const line = (key) => buckets.filter((b) => typeof b[key] === "number").map((b) => `${(slotOf(b) + 0.5) * width},${60 - (b[key] / maxMs) * 26}`).join(" ");
  return <figure className="health-chart">
    <svg viewBox="0 0 100 60" preserveAspectRatio="none" role="img" aria-labelledby="health-chart-title health-chart-desc">
      <title id="health-chart-title">{t("Internet availability and speed, {period}", { period: t(info.label).toLowerCase() })}</title>
      <desc id="health-chart-desc">{summary}</desc>
      {buckets.map((b) => {
        const pct = typeof b.availability_pct === "number" ? b.availability_pct : 100;
        const height = Math.max(1.5, (pct / 100) * 24);
        return <rect key={b.start} className={`bar ${pct < 90 ? "bad" : pct < 99 ? "warn" : ""}`} x={slotOf(b) * width + width * 0.1} width={width * 0.8} y={24 - height} height={height} />;
      })}
      <line className="chart-divider" x1="0" x2="100" y1="28" y2="28" />
      <polyline className="line dns" points={line("dns_ms_avg")} vectorEffect="non-scaling-stroke" />
      <polyline className="line web" points={line("https_ms_avg")} vectorEffect="non-scaling-stroke" />
    </svg>
    <div className="chart-axis" aria-hidden="true"><span>{t(`${info.words} ago`)}</span><span>{t("now")}</span></div>
    <ul className="chart-legend" aria-hidden="true">
      <li><i className="swatch bar" /> {t("Bars: share of the time your internet worked")}</li>
      <li><i className="swatch dns" /> {t("Website lookup speed")}</li>
      <li><i className="swatch web" /> {t("Web connection speed")}</li>
    </ul>
    <figcaption className="chart-summary">{summary}</figcaption>
  </figure>;
}

function CheckRow({ label, state, text, children }) {
  const info = { ok: ["Good", "good"], bad: ["Problem", "bad"], none: ["Not checked", "muted"], quiet: ["No reply", "muted"] }[state];
  return <li className="health-row">
    <span className={`coverage-pill ${info[1]}`}>{t(info[0])}</span>
    <span><strong>{label}</strong><small>{text}</small>{children}</span>
  </li>;
}

export function HealthChecks({ status }) {
  const { gateway, dns, https } = status;
  // Many routers ignore this kind of check. When websites load through it, it is plainly on.
  const routerQuiet = gateway?.ok === false && dns?.ok && https?.ok !== false && status.status !== "offline";
  const routerSkipped = gateway && (gateway.ok === null || gateway.ok === undefined);
  const ms = (value) => (typeof value === "number" ? ` (${Math.round(value)} ms)` : "");
  return <ul className="health-rows" aria-label={t("Connection checks")}>
    <CheckRow label={t("Your router")} state={!gateway || routerSkipped ? "none" : routerQuiet ? "quiet" : gateway.ok ? "ok" : "bad"}
      text={routerSkipped && status.simulated_home ? t("Not checked in this demo. Your real router is left alone.")
        : routerSkipped ? t("Not checked. Home Radar couldn't tell which device is your router.")
          : routerQuiet ? t("Your router doesn't answer this kind of check. That's common, and your internet is working.")
            : !gateway ? t("Not checked yet.") : gateway.ok ? t("Your router is answering{ms}.", { ms: ms(gateway.ms) }) : t("Your router isn't answering. Check that it's powered on and plugged in.")} />
    <CheckRow label={t("Website lookups")} state={!dns ? "none" : dns.ok ? "ok" : "bad"}
      text={!dns ? t("Not checked yet.") : dns.ok ? t("Website names are being looked up{ms}.", { ms: ms(dns.ms) }) : t("Website names aren't being looked up, so pages won't load even if the connection is up.")}>
      {dns?.upstreams?.length > 0 && <details className="health-upstreams"><summary>{t("Which servers answered")}</summary><ul>{dns.upstreams.map((u) => <li key={u.upstream}>{u.upstream}: {u.ok ? t("answering{ms}", { ms: ms(u.ms) }) : t("not answering")}</li>)}</ul></details>}
    </CheckRow>
    <CheckRow label={t("The wider web")} state={!https || https.ok === null || https.ok === undefined ? "none" : https.ok ? "ok" : "bad"}
      text={!https ? t("Not checked yet.") : https.ok === null || https.ok === undefined ? t("This check is turned off.") : https.ok ? t("A secure web connection worked{ms}.", { ms: ms(https.ms) }) : t("A test web connection failed. Your internet provider may be having trouble.")} />
  </ul>;
}

// "Steady" needs a whole day of checks and an internet that works now. A home that has never
// been online, or was only just switched on, has nothing to look back on yet.
function noOutagesText(status, watchedADay) {
  if (!watchedADay || !status || status.never_online || status.status === "unknown") return t("No outages or slowdowns recorded so far.");
  if (status.status === "online") return t("No outages or slowdowns recorded. Your connection has been steady.");
  return t("No outages or slowdowns recorded.");
}

export function OutageList({ outages, status, watchedADay = false }) {
  if (!outages.length) return <p className="subtle">{noOutagesText(status, watchedADay)}</p>;
  return <ol className="outage-list">{outages.map((o) => <li key={o.id} className={o.ongoing ? "ongoing" : ""}>
    <span className={`coverage-pill ${o.kind === "slowdown" ? "warn" : "bad"}`}>{o.ongoing ? t("Happening now") : o.kind === "slowdown" ? t("Slowdown") : t("Outage")}</span>
    <span>
      <strong>{translateBackend(o.summary)}</strong>
      <small>{translateBackend(o.cause_text)}</small>
      <small>{formatWhen(o.started_at)}{o.ongoing ? t(", still going") : t(", lasted {duration}", { duration: formatDuration(o.duration_seconds) })}</small>
    </span>
  </li>)}</ol>;
}

const SEVERITY = {
  critical: { label: "Fix soon", tone: "bad" },
  warning: { label: "Worth fixing", tone: "warn" },
  info: { label: "Good to know", tone: "muted" },
};

export function RouterCheckupCard() {
  const [report, setReport] = useState(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    getRouterCheckup().then((r) => { if (!cancelled) setReport(r); }).catch(() => { if (!cancelled) setError(t("Couldn't load the last checkup.")); });
    return () => { cancelled = true; };
  }, []);
  const run = async () => {
    setRunning(true);
    setError("");
    try { setReport(await runRouterCheckup()); } catch (e) { setError(e?.status === 409 ? t("A router checkup is already running. Give it a minute, then try again.") : t("The checkup couldn't run. Try again in a moment.")); } finally { setRunning(false); }
  };
  const findings = report?.findings || [];
  return <article className="panel router-checkup">
    <header><h2>{t("Router checkup")}</h2><button className="primary" onClick={run} disabled={running}>{running ? t("Checking…") : report?.checked_at ? t("Run checkup again") : t("Run checkup")}</button></header>
    <p className="subtle">{t("Looks at your router for open doors that strangers on the internet could use, like a login page with no encryption or ports opened for devices.")}</p>
    <div role="status" aria-live="polite">
      {running && <p className="subtle">{t("Checking your router. This can take up to a minute…")}</p>}
      {error && <p className="selftest-error">{error}</p>}
    </div>
    {report && !report.checked_at && !running && <p className="subtle">{translateBackend(report.summary) || t("No router checkup has been run yet.")}</p>}
    {report?.checked_at && <>
      <p className="checkup-summary"><Icon name={report.all_clear ? "check" : "alerts"} /><span>{translateBackend(report.summary)}<small>{t("Checked {when}", { when: timeAgo(report.checked_at) })}{report.gateway_ip ? t(" · router {ip}", { ip: report.gateway_ip }) : ""}</small></span></p>
      {report.all_clear && !findings.length && <div className="notice good"><p>{t("All clear. We didn't find anything to fix.")}</p></div>}
      {findings.length > 0 && <ul className="finding-list">{findings.map((f) => {
        const sev = SEVERITY[f.severity] || SEVERITY.info;
        return <li key={f.key} className={`finding ${sev.tone}`}>
          <span className={`coverage-pill ${sev.tone}`}>{t(sev.label)}</span>
          <h3>{translateBackend(f.title, f.device)}</h3>
          <p>{translateBackend(f.description, f.device)}</p>
          {f.recommendation && <p className="finding-fix"><b>{t("How to fix it:")}</b> {translateBackend(f.recommendation)}</p>}
          {f.evidence?.length > 0 && <details><summary>{t("What we found")}</summary><ul>{f.evidence.map((item, i) => <li key={i}>{translateBackend(item)}</li>)}</ul></details>}
        </li>;
      })}</ul>}
    </>}
  </article>;
}

export function InternetHealth({ onNavigate }) {
  const [status, setStatus] = useState(null);
  const [statusError, setStatusError] = useState(false);
  const [checking, setChecking] = useState(false);
  const [checkedNote, setCheckedNote] = useState("");
  const [range, setRange] = useState("24h");
  const [history, setHistory] = useState(null);
  const [historyError, setHistoryError] = useState(false);
  const [outages, setOutages] = useState(null);
  const [outagesError, setOutagesError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [checks, setChecks] = useState(0); // each manual check adds a point to the history

  const loadStatus = useCallback(() => {
    setStatusError(false);
    getHealthStatus().then((r) => setStatus(r)).catch(() => setStatusError(true));
  }, []);
  // An empty list means a steady connection, so a list that didn't load must never look empty.
  const loadOutages = useCallback(() => getOutages().then((list) => { setOutages(list); setOutagesError(false); }).catch(() => setOutagesError(true)), []);
  useEffect(() => { loadStatus(); loadOutages(); }, [loadStatus, loadOutages, attempt]);
  useEffect(() => {
    let cancelled = false;
    setHistory(null);
    setHistoryError(false);
    getHealthHistory(range).then((r) => { if (!cancelled) setHistory(r); }).catch(() => { if (!cancelled) setHistoryError(true); });
    return () => { cancelled = true; };
  }, [range, attempt, checks]);

  const checkNow = async () => {
    setChecking(true);
    setCheckedNote("");
    try {
      setStatus(await runHealthCheck());
      setStatusError(false);
      setCheckedNote(t("Checked just now."));
      setChecks((n) => n + 1);
      loadOutages();
    } catch {
      setCheckedNote(t("The check couldn't run. Try again in a moment."));
    } finally { setChecking(false); }
  };

  const info = status?.never_online ? NEVER_ONLINE : STATUS[status?.status] || STATUS.unknown;
  return <section className="health-page" data-testid="health-page">
    <div className="page-heading">
      <div><h1>{t("Internet health")}</h1><p className="subtle">{t("Is your internet working, and how has it been lately?")}</p></div>
    </div>
    <Slot name="health" only={above} onNavigate={onNavigate} />
    {statusError && <div className="panel empty-state"><Icon name="internet" /><h2>{t("Couldn't check your internet")}</h2><p className="subtle">{t("Home Radar didn't answer. Check that it's running, then try again.")}</p><div className="row-center"><button onClick={() => setAttempt((count) => count + 1)}>{t("Try again")}</button></div></div>}
    {!statusError && !status && <p className="empty">{t("Checking…")}</p>}
    {status && <>
      <div className={`protection-hero ${info.tone}`} data-status={status.status}>
        <span className="protection-hero-icon"><Icon name={info.icon} /></span>
        <div>
          <h2>{t(info.title)}</h2>
          {status.headline && <p className="lead">{translateBackend(status.headline)}</p>}
          <p className="subtle">{status.last_checked_at ? t("Last checked {when}.", { when: timeAgo(status.last_checked_at) }) : t("Not checked yet.")}</p>
          <div className="hero-actions"><button className="primary" onClick={checkNow} disabled={checking}>{checking ? t("Checking…") : t("Check now")}</button></div>
          <p className="subtle" role="status" aria-live="polite">{checkedNote}</p>
        </div>
      </div>
      <article className="panel"><header><h2>{t("What we checked")}</h2></header><HealthChecks status={status} /></article>
    </>}
    <article className="panel">
      <header><h2>{t("Availability and speed")}</h2>
        <div className="segmented" role="group" aria-label={t("Time period")}>
          {RANGES.map((item) => <button key={item.key} className={range === item.key ? "selected" : ""} aria-pressed={range === item.key} onClick={() => setRange(item.key)}>{t(item.label)}</button>)}
        </div>
      </header>
      {historyError ? <p className="subtle">{t("Couldn't load the history.")}</p> : !history ? <p className="empty">{t("Loading…")}</p> : <HealthChart history={history} range={range} />}
    </article>
    <article className="panel">
      <header><h2>{t("Outages and slowdowns")}</h2>{outages?.length > 0 && <span className="subtle">{plural(outages.length, "event")}</span>}</header>
      {outages === null && outagesError ? <p className="subtle">{t("Couldn't load the list of outages.")}</p>
        : outages === null || (!status && !statusError) ? <p className="empty">{t("Loading…")}</p>
          : <OutageList outages={outages} status={status} watchedADay={secondsCovered(history) >= 24 * HOUR * MOST} />}
    </article>
    <RouterCheckupCard />
    <Slot name="health" only={below} onNavigate={onNavigate} />
  </section>;
}

