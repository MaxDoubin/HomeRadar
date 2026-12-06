import React, { useCallback, useEffect, useState } from "react";
import { Icon } from "../icons";
import { plural } from "../insights";
import {
  getHealthHistory, getHealthStatus, getOutages, getRouterCheckup, runHealthCheck, runRouterCheckup,
} from "../lib/protectionApi";
import { timeAgo } from "../lib/time";

const STATUS = {
  online: { tone: "good", icon: "internet", title: "Your internet is working" },
  degraded: { tone: "warn", icon: "internet", title: "Your internet is slow or unreliable" },
  offline: { tone: "bad", icon: "stop", title: "Your internet is down" },
  unknown: { tone: "off", icon: "internet", title: "Checking your internet" },
};
const RANGES = [{ key: "24h", label: "Last 24 hours", seconds: 86400, words: "24 hours" }, { key: "7d", label: "Last 7 days", seconds: 604800, words: "7 days" }];

export function formatDuration(seconds) {
  const total = Math.max(0, Math.round(seconds || 0));
  if (total < 60) return `${total} sec`;
  const minutes = Math.round(total / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

function formatWhen(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

const median = (values) => {
  const sorted = values.filter((v) => typeof v === "number").sort((a, b) => a - b);
  if (!sorted.length) return null;
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};

export function describeHistory(history, words) {
  const buckets = history?.buckets || [];
  if (!buckets.length) return `No internet checks were recorded in the last ${words} yet.`;
  const pct = history.availability_pct;
  const parts = [typeof pct === "number" ? `Your internet was available ${Number(pct.toFixed(1))}% of the last ${words}.` : `Showing the last ${words}.`];
  const typical = median(buckets.map((b) => b.dns_ms_avg));
  if (typical !== null) parts.push(`A typical website lookup took ${Math.round(typical)} ms.`);
  const slow = Math.max(...buckets.map((b) => b.https_ms_max ?? 0));
  if (slow > 0) parts.push(`The slowest web check took ${Math.round(slow)} ms.`);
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
      <title id="health-chart-title">Internet availability and speed, {info.label.toLowerCase()}</title>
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
    <div className="chart-axis" aria-hidden="true"><span>{info.words} ago</span><span>now</span></div>
    <ul className="chart-legend" aria-hidden="true">
      <li><i className="swatch bar" /> Bars: share of the time your internet worked</li>
      <li><i className="swatch dns" /> Website lookup speed</li>
      <li><i className="swatch web" /> Web connection speed</li>
    </ul>
    <figcaption className="chart-summary">{summary}</figcaption>
  </figure>;
}

function CheckRow({ label, state, text, children }) {
  const info = { ok: ["Good", "good"], bad: ["Problem", "bad"], none: ["Not checked", "muted"] }[state];
  return <li className="health-row">
    <span className={`coverage-pill ${info[1]}`}>{info[0]}</span>
    <span><strong>{label}</strong><small>{text}</small>{children}</span>
  </li>;
}

export function HealthChecks({ status }) {
  const { gateway, dns, https } = status;
  const ms = (value) => (typeof value === "number" ? ` (${Math.round(value)} ms)` : "");
  return <ul className="health-rows" aria-label="Connection checks">
    <CheckRow label="Your router" state={!gateway ? "none" : gateway.ok ? "ok" : "bad"}
      text={!gateway ? "Not checked yet." : gateway.ok ? `Your router is answering${ms(gateway.ms)}.` : "Your router isn't answering. Check that it's powered on and plugged in."} />
    <CheckRow label="Website lookups" state={!dns ? "none" : dns.ok ? "ok" : "bad"}
      text={!dns ? "Not checked yet." : dns.ok ? `Website names are being looked up${ms(dns.ms)}.` : "Website names aren't being looked up, so pages won't load even if the connection is up."}>
      {dns?.upstreams?.length > 0 && <details className="health-upstreams"><summary>Which servers answered</summary><ul>{dns.upstreams.map((u) => <li key={u.upstream}>{u.upstream}: {u.ok ? `answering${ms(u.ms)}` : "not answering"}</li>)}</ul></details>}
    </CheckRow>
    <CheckRow label="The wider web" state={!https || https.ok === null || https.ok === undefined ? "none" : https.ok ? "ok" : "bad"}
      text={!https ? "Not checked yet." : https.ok === null || https.ok === undefined ? "This check is turned off." : https.ok ? `A secure web connection worked${ms(https.ms)}.` : "A test web connection failed. Your internet provider may be having trouble."} />
  </ul>;
}

export function OutageList({ outages }) {
  if (!outages.length) return <p className="subtle">No outages or slowdowns recorded. Your connection has been steady.</p>;
  return <ol className="outage-list">{outages.map((o) => <li key={o.id} className={o.ongoing ? "ongoing" : ""}>
    <span className={`coverage-pill ${o.kind === "slowdown" ? "warn" : "bad"}`}>{o.ongoing ? "Happening now" : o.kind === "slowdown" ? "Slowdown" : "Outage"}</span>
    <span>
      <strong>{o.summary}</strong>
      <small>{o.cause_text}</small>
      <small>{formatWhen(o.started_at)}{o.ongoing ? ", still going" : `, lasted ${formatDuration(o.duration_seconds)}`}</small>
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
    getRouterCheckup().then((r) => { if (!cancelled) setReport(r); }).catch(() => { if (!cancelled) setError("Couldn't load the last checkup."); });
    return () => { cancelled = true; };
  }, []);
  const run = async () => {
    setRunning(true);
    setError("");
    try { setReport(await runRouterCheckup()); } catch { setError("The checkup couldn't run. Try again in a moment."); } finally { setRunning(false); }
  };
  const findings = report?.findings || [];
  return <article className="panel router-checkup">
    <header><h2>Router checkup</h2><button className="primary" onClick={run} disabled={running}>{running ? "Checking…" : report?.checked_at ? "Run checkup again" : "Run checkup"}</button></header>
    <p className="subtle">Looks at your router for open doors that strangers on the internet could use, like a login page with no encryption or ports opened for devices.</p>
    <div role="status" aria-live="polite">
      {running && <p className="subtle">Checking your router. This can take up to a minute…</p>}
      {error && <p className="selftest-error">{error}</p>}
    </div>
    {report && !report.checked_at && !running && <p className="subtle">{report.summary || "No router checkup has been run yet."}</p>}
    {report?.checked_at && <>
      <p className="checkup-summary"><Icon name={report.all_clear ? "check" : "alerts"} /><span>{report.summary}<small>Checked {timeAgo(report.checked_at)}{report.gateway_ip ? ` · router ${report.gateway_ip}` : ""}</small></span></p>
      {report.all_clear && !findings.length && <div className="notice good"><p>All clear. We didn't find anything to fix.</p></div>}
      {findings.length > 0 && <ul className="finding-list">{findings.map((f) => {
        const sev = SEVERITY[f.severity] || SEVERITY.info;
        return <li key={f.key} className={`finding ${sev.tone}`}>
          <span className={`coverage-pill ${sev.tone}`}>{sev.label}</span>
          <h3>{f.title}</h3>
          <p>{f.description}</p>
          {f.recommendation && <p className="finding-fix"><b>How to fix it:</b> {f.recommendation}</p>}
          {f.evidence?.length > 0 && <details><summary>What we found</summary><ul>{f.evidence.map((item, i) => <li key={i}>{item}</li>)}</ul></details>}
        </li>;
      })}</ul>}
    </>}
  </article>;
}

export function InternetHealth() {
  const [status, setStatus] = useState(null);
  const [statusError, setStatusError] = useState(false);
  const [checking, setChecking] = useState(false);
  const [checkedNote, setCheckedNote] = useState("");
  const [range, setRange] = useState("24h");
  const [history, setHistory] = useState(null);
  const [historyError, setHistoryError] = useState(false);
  const [outages, setOutages] = useState(null);

  const loadStatus = useCallback(() => {
    setStatusError(false);
    getHealthStatus().then((r) => setStatus(r)).catch(() => setStatusError(true));
  }, []);
  useEffect(() => { loadStatus(); getOutages().then(setOutages).catch(() => setOutages([])); }, [loadStatus]);
  useEffect(() => {
    let cancelled = false;
    setHistory(null);
    setHistoryError(false);
    getHealthHistory(range).then((r) => { if (!cancelled) setHistory(r); }).catch(() => { if (!cancelled) setHistoryError(true); });
    return () => { cancelled = true; };
  }, [range]);

  const checkNow = async () => {
    setChecking(true);
    setCheckedNote("");
    try {
      setStatus(await runHealthCheck());
      setStatusError(false);
      setCheckedNote("Checked just now.");
      getOutages().then(setOutages).catch(() => {});
    } catch {
      setCheckedNote("The check couldn't run. Try again in a moment.");
    } finally { setChecking(false); }
  };

  const info = STATUS[status?.status] || STATUS.unknown;
  return <section className="health-page" data-testid="health-page">
    <div className="page-heading">
      <div><h1>Internet health</h1><p className="subtle">Is your internet working, and how has it been lately?</p></div>
    </div>
    {statusError && <div className="panel empty-state"><Icon name="internet" /><h2>Couldn't check your internet</h2><p className="subtle">Home Radar didn't answer. Check that it's running, then try again.</p><div className="row-center"><button onClick={loadStatus}>Try again</button></div></div>}
    {!statusError && !status && <p className="empty">Checking…</p>}
    {status && <>
      <div className={`protection-hero ${info.tone}`} data-status={status.status}>
        <span className="protection-hero-icon"><Icon name={info.icon} /></span>
        <div>
          <h2>{info.title}</h2>
          {status.headline && <p className="lead">{status.headline}</p>}
          <p className="subtle">{status.last_checked_at ? `Last checked ${timeAgo(status.last_checked_at)}.` : "Not checked yet."}</p>
          <div className="hero-actions"><button className="primary" onClick={checkNow} disabled={checking}>{checking ? "Checking…" : "Check now"}</button></div>
          <p className="subtle" role="status" aria-live="polite">{checkedNote}</p>
        </div>
      </div>
      <article className="panel"><header><h2>What we checked</h2></header><HealthChecks status={status} /></article>
    </>}
    <article className="panel">
      <header><h2>Availability and speed</h2>
        <div className="segmented" role="group" aria-label="Time period">
          {RANGES.map((item) => <button key={item.key} className={range === item.key ? "selected" : ""} aria-pressed={range === item.key} onClick={() => setRange(item.key)}>{item.label}</button>)}
        </div>
      </header>
      {historyError ? <p className="subtle">Couldn't load the history.</p> : !history ? <p className="empty">Loading…</p> : <HealthChart history={history} range={range} />}
    </article>
    <article className="panel">
      <header><h2>Outages and slowdowns</h2>{outages?.length > 0 && <span className="subtle">{plural(outages.length, "event")}</span>}</header>
      {outages === null ? <p className="empty">Loading…</p> : <OutageList outages={outages} />}
    </article>
    <RouterCheckupCard />
  </section>;
}

