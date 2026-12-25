import React, { useEffect, useRef, useState } from "react";
import { Icon } from "../icons";
import { plural } from "../insights";
import { t } from "../lib/i18n";
import { translateBackend } from "../lib/backendText";
import {
  confirmDeleteHistory, downloadExport, getPrivacyConnections, getRetention, requestDeleteHistory, saveRetention,
} from "../lib/protectionApi";
import { timeAgo } from "../lib/time";
import { formatNumber } from "../lib/clock";

// "downloaded": the file is here and working, and is not fetched again. Calling that "off"
// would sound like the protection itself is off.
const CONNECTION_STATES = {
  in_use: { label: "In use", tone: "warn" },
  downloaded: { label: "Downloaded, not updating", tone: "good" },
  off: { label: "Off", tone: "good" },
};
const stateOf = (c) => (CONNECTION_STATES[c.state] ? c.state : c.enabled ? "in_use" : "off");

function Connection({ connection: c }) {
  const state = stateOf(c);
  const places = c.destinations?.length ? c.destinations : c.destination ? [c.destination] : [];
  return <li className={state === "off" ? "off" : "on"}>
    <div className="connection-head">
      <strong>{translateBackend(c.name)}</strong>
      <span className={`coverage-pill ${CONNECTION_STATES[state].tone}`}>{t(CONNECTION_STATES[state].label)}</span>
    </div>
    <p>{translateBackend(c.purpose)}{state === "downloaded" && <> <b>{t("The list you have keeps working.")}</b></>}</p>
    <dl>
      {places.length > 0 && <><dt>{t("Talks to")}</dt><dd>{places.map((place) => <span key={place} className="connection-place">{translateBackend(place)}</span>)}</dd></>}
      <dt>{t("What it sends")}</dt><dd>{translateBackend(c.data_sent)}</dd>
      {state !== "off" && <><dt>{t("Last used")}</dt><dd>{c.last_used_at ? timeAgo(c.last_used_at) : t("Not yet")}</dd></>}
    </dl>
    {c.how_to_disable && <details><summary>{state === "off" ? t("More about this") : t("How to turn it off")}</summary><p>{translateBackend(c.how_to_disable)}</p></details>}
  </li>;
}

export function Connections() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let cancelled = false;
    getPrivacyConnections().then((r) => { if (!cancelled) setData(r); }).catch(() => { if (!cancelled) setError(true); });
    return () => { cancelled = true; };
  }, []);
  if (error) return <p className="subtle">{t("Couldn't load the list of outside connections.")}</p>;
  if (!data) return <p className="empty">{t("Loading…")}</p>;
  const connections = data.connections || [];
  const idle = connections.filter((c) => stateOf(c) === "off");
  return <>
    {data.summary?.text && <p className="lead-small">{translateBackend(data.summary.text)}</p>}
    <ul className="connection-list">{connections.filter((c) => stateOf(c) !== "off").map((c) => <Connection key={c.id} connection={c} />)}</ul>
    {idle.length > 0 && <details className="connections-idle">
      <summary>{t("Not in use ({count})", { count: idle.length })}</summary>
      <ul className="connection-list">{idle.map((c) => <Connection key={c.id} connection={c} />)}</ul>
    </details>}
    {data.never_sent?.length > 0 && <div className="never-sent">
      <h4>{t("Home Radar never sends")}</h4>
      <ul>{data.never_sent.map((item, i) => <li key={i}><Icon name="check" />{translateBackend(item)}</li>)}</ul>
    </div>}
  </>;
}

const FIELDS = [
  { key: "traffic_days", label: "Website lookups", hint: "How long to remember which websites each device looked up.", min: 1, max: 365 },
  { key: "alert_days", label: "Alerts", hint: "Alerts you have dealt with are removed after this many days. Open ones stay until you resolve them or they expire.", min: 7, max: 730 },
  { key: "health_days", label: "Internet checks", hint: "How long to keep connection checks and outage history.", min: 1, max: 90 },
];

export function RetentionControls() {
  const [saved, setSaved] = useState(null);
  const [values, setValues] = useState({});
  const [status, setStatus] = useState({ tone: "", text: "" });
  const [loadError, setLoadError] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let cancelled = false;
    getRetention().then((r) => { if (!cancelled) { setSaved(r); setValues(Object.fromEntries(FIELDS.map((f) => [f.key, String(r[f.key])]))); } }).catch(() => { if (!cancelled) setLoadError(true); });
    return () => { cancelled = true; };
  }, []);
  if (loadError) return <p className="subtle">{t("Couldn't load your history settings.")}</p>;
  if (!saved) return <p className="empty">{t("Loading…")}</p>;
  const bounds = (f) => ({ min: saved.bounds?.[f.key]?.min ?? f.min, max: saved.bounds?.[f.key]?.max ?? f.max });
  const problems = {};
  FIELDS.forEach((f) => {
    const { min, max } = bounds(f);
    const n = Number(values[f.key]);
    if (values[f.key] === "" || !Number.isInteger(n) || n < min || n > max) problems[f.key] = t("Enter a whole number of days from {min} to {max}.", { min, max });
  });
  const valid = Object.keys(problems).length === 0;
  const dirty = FIELDS.some((f) => String(saved[f.key]) !== String(values[f.key]));
  const change = (key, value) => { setValues((v) => ({ ...v, [key]: value })); setStatus({ tone: "", text: "" }); };
  const submit = async (event) => {
    event.preventDefault();
    if (!valid) return;
    setBusy(true);
    try {
      const result = await saveRetention(Object.fromEntries(FIELDS.map((f) => [f.key, Number(values[f.key])])));
      setSaved(result);
      setValues(Object.fromEntries(FIELDS.map((f) => [f.key, String(result[f.key])])));
      setStatus({ tone: "good", text: t("Saved. Anything older is cleared out within about an hour.") });
    } catch (err) {
      setStatus({ tone: "bad", text: err.message ? t("Couldn't save: {message}", { message: err.message }) : t("Couldn't save. Try again.") });
    } finally { setBusy(false); }
  };
  const reset = () => { setValues(Object.fromEntries(FIELDS.map((f) => [f.key, String(saved.defaults?.[f.key] ?? saved[f.key])]))); setStatus({ tone: "", text: "" }); };
  return <form className="retention-form" onSubmit={submit} noValidate>
    {FIELDS.map((f) => {
      const { min, max } = bounds(f);
      const id = `retention-${f.key}`;
      return <div className="retention-field" key={f.key}>
        <label htmlFor={id}>{t(f.label)}</label>
        <div className="retention-input"><input id={id} type="number" inputMode="numeric" min={min} max={max} value={values[f.key]} onChange={(e) => change(f.key, e.target.value)} aria-describedby={`${id}-hint`} aria-invalid={Boolean(problems[f.key])} /><span>{t("days")}</span></div>
        <small id={`${id}-hint`} className={problems[f.key] ? "field-error" : ""}>{problems[f.key] || t("{hint} ({min} to {max} days)", { hint: t(f.hint), min, max })}</small>
      </div>;
    })}
    <div className="row-end">
      <span className={`save-status ${status.tone}`} role="status" aria-live="polite">{status.text}</span>
      <button type="button" onClick={reset} disabled={busy}>{t("Use recommended")}</button>
      <button className="primary" type="submit" disabled={busy || !valid || !dirty}>{busy ? t("Saving…") : t("Save")}</button>
    </div>
  </form>;
}

export function DownloadData() {
  const [busy, setBusy] = useState("");
  const [status, setStatus] = useState({ tone: "", text: "" });
  const go = async (format) => {
    setBusy(format);
    setStatus({ tone: "", text: "" });
    try {
      const name = await downloadExport(format);
      setStatus({ tone: "good", text: t("Downloaded {name}.", { name }) });
    } catch {
      setStatus({ tone: "bad", text: t("The download didn't work. Try again.") });
    } finally { setBusy(""); }
  };
  return <div>
    <p className="subtle">{t("Get a copy of what Home Radar has stored: devices, family members and rules, alerts, website lookups and settings. It holds the newest 200,000 entries of each kind. Passwords and keys are never included.")}</p>
    <div className="hero-actions">
      <button onClick={() => go("json")} disabled={Boolean(busy)}>{busy === "json" ? t("Preparing…") : t("Download as JSON")}</button>
      <button onClick={() => go("csv")} disabled={Boolean(busy)}>{busy === "csv" ? t("Preparing…") : t("Download as spreadsheets (ZIP)")}</button>
    </div>
    <p className={`save-status ${status.tone}`} role="status" aria-live="polite">{status.text}</p>
  </div>;
}

const SCOPES = [
  { key: "traffic", label: "Website lookups", hint: "Which sites your devices looked up" },
  { key: "alerts", label: "Alerts", hint: "Past alerts, including resolved ones, and their lines in What happened" },
  { key: "events", label: "What happened", hint: "Device, family and alert activity, kept for 90 days" },
  { key: "health", label: "Internet checks", hint: "Connection checks and outage history" },
];
const TABLE_LABELS = {
  traffic_logs: "website lookups", alerts: "alerts", events: "entries in What happened", health_samples: "internet checks", health_outages: "outage records",
  seen_domains: "remembered website names", device_habits: "learned habits", habit_flagged_hours: "unusual hours",
};
const tableLabel = (name) => (TABLE_LABELS[name] ? t(TABLE_LABELS[name]) : name.replace(/_/g, " "));

export function DeleteHistory() {
  const [scope, setScope] = useState([]);
  const [pending, setPending] = useState(null);
  const [backupsToo, setBackupsToo] = useState(true);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState({ tone: "", text: "" });
  const confirmTitle = useRef(null);
  const scopes = useRef(null);
  const wasPending = useRef(false);
  // The review replaces the list and the other way round, so the focus has to follow.
  useEffect(() => {
    if (pending) confirmTitle.current?.focus();
    else if (wasPending.current) scopes.current?.focus();
    wasPending.current = Boolean(pending);
  }, [pending]);
  const toggle = (key) => { setScope((s) => (s.includes(key) ? s.filter((k) => k !== key) : [...s, key])); setStatus({ tone: "", text: "" }); };
  const review = async () => {
    setBusy(true);
    setStatus({ tone: "", text: "" });
    try {
      setPending(await requestDeleteHistory(scope));
      setBackupsToo(true);
    } catch (err) {
      setStatus({ tone: "bad", text: err.message ? t("Couldn't prepare the deletion: {message}", { message: err.message }) : t("Couldn't prepare the deletion. Try again.") });
    } finally { setBusy(false); }
  };
  const cancel = () => { setPending(null); setStatus({ tone: "", text: t("Nothing was deleted.") }); };
  const confirm = async () => {
    setBusy(true);
    try {
      const alsoBackups = olderBackups > 0 && backupsToo;
      const result = await confirmDeleteHistory(pending.confirmation_token, pending.scope, alsoBackups);
      const total = Object.values(result.deleted || {}).reduce((a, b) => a + Number(b || 0), 0);
      const notes = [t("Deleted {items}. Your devices and settings were not touched.", { items: plural(total, "item") })];
      if (alsoBackups && result.backups_deleted === null) notes.push(t("The older backups could not be replaced, so they still hold this history. Try again later."));
      if (result.erased_from_disk === false) notes.push(t("Home Radar was busy, so traces may stay on the disk for a while. Delete again later to clear them."));
      setStatus({ tone: notes.length > 1 ? "bad" : "good", text: notes.join(" ") });
      setPending(null);
      setScope([]);
    } catch (err) {
      setStatus({ tone: "bad", text: err.status === 403 || err.status === 400 ? t("That confirmation expired. Nothing was deleted. Review and confirm again.") : t("The deletion failed, so nothing may have been deleted. Try again.") });
      setPending(null);
    } finally { setBusy(false); }
  };
  const olderBackups = Number(pending?.older_backups || 0);
  const counts = pending ? Object.entries(pending.will_delete || {}).filter(([, n]) => Number(n) > 0) : [];
  const totalCount = counts.reduce((a, [, n]) => a + Number(n || 0), 0);
  return <div>
    <p className="subtle">{t("Remove stored history from this computer. This can't be undone. Your devices, family rules and settings are kept.")} {t("So are the totals on Home, which are only numbers and name no website or device.")}</p>
    {!pending && <>
      <fieldset className="scope-picker" ref={scopes} tabIndex={-1}><legend>{t("What should be deleted?")}</legend>
        {SCOPES.map((s) => <label key={s.key} className="scope-option"><input type="checkbox" checked={scope.includes(s.key)} onChange={() => toggle(s.key)} /><span><b>{t(s.label)}</b><small>{t(s.hint)}</small></span></label>)}
      </fieldset>
      <button onClick={review} disabled={busy || !scope.length}>{busy ? t("Checking…") : t("Review what will be deleted")}</button>
    </>}
    {pending && <div className="delete-confirm" role="alertdialog" aria-labelledby="delete-confirm-title" aria-describedby="delete-confirm-desc">
      <h4 id="delete-confirm-title" ref={confirmTitle} tabIndex={-1}>{t("Delete this history for good?")}</h4>
      <p id="delete-confirm-desc">{totalCount ? t("This will permanently delete:") : t("There's nothing stored in that history, so there's nothing to delete.")}</p>
      {totalCount > 0 && <ul>{counts.map(([name, n]) => <li key={name}><b>{formatNumber(n)}</b> {tableLabel(name)}</li>)}</ul>}
      {olderBackups > 0 && <label className="scope-option"><input type="checkbox" checked={backupsToo} onChange={(e) => setBackupsToo(e.target.checked)} /><span><b>{t("Also delete older backups")}</b>
        <small>{olderBackups === 1 ? t("1 backup on this computer still holds this history. Home Radar makes a fresh one first.") : t("{count} backups on this computer still hold this history. Home Radar makes a fresh one first.", { count: olderBackups })}</small></span></label>}
      <p className="subtle">{t("You have a few minutes to confirm. After that, you'll need to review again.")}</p>
      <div className="hero-actions">
        <button className="danger-button" onClick={confirm} disabled={busy || !totalCount}>{busy ? t("Deleting…") : t("Delete permanently")}</button>
        <button onClick={cancel} disabled={busy}>{t("Keep my history")}</button>
      </div>
    </div>}
    <p className={`save-status ${status.tone}`} role="status" aria-live="polite">{status.text}</p>
  </div>;
}

export function YourData() {
  return <section className="your-data" aria-labelledby="your-data-title">
    <h2 id="your-data-title">{t("Your data")}</h2>
    <p className="subtle">{t("Home Radar keeps its history on this computer. Here's what it contacts, how long it remembers things, and how to take a copy with you or erase it.")}</p>
    <article className="panel"><header><h3>{t("Outside connections")}</h3></header><Connections /></article>
    <article className="panel"><header><h3>{t("How long to keep history")}</h3></header><RetentionControls /></article>
    <article className="panel"><header><h3>{t("Download my data")}</h3></header><DownloadData /></article>
    <article className="panel danger-zone"><header><h3>{t("Delete history")}</h3></header><DeleteHistory /></article>
  </section>;
}
