import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { t } from "../lib/i18n";
import { tServer } from "../lib/backendText";
import { dateTimeLabel, endSentence } from "../lib/clock";
import { rawMessage } from "../lib/format";
import { Notice } from "./Notice";

// SMTP settings, test-send and the weekly digest schedule (backend/api/email_routes.py).
// The password is write-only: the backend only tells us whether one is saved, and this
// form never holds a saved password, only one that is being typed.
//
// The address the summary goes to is NOT edited here: it is the "Send the summary to"
// field in the same Settings group, so a family has one address to manage.

const EMPTY = { host: "", port: "587", tls_mode: "starttls", username: "", from: "" };

// The server's short reasons, said the way the rest of the app talks.
const PLAIN = {
  "SMTP host is not set": "Add your mail server's address first.",
  "Sender address is not set": "Add the address the email is sent from first.",
  "No recipient address is set": "Add the address the summary goes to first, in the box above.",
  "The email password has to be typed again": "Type your email password again first.",
  "Login was rejected": "The mail server didn't accept that username and password.",
  "TLS handshake failed": "Couldn't set up a secure connection. Try a different connection security or port.",
  "Input should be less than or equal to 65535": "Use a port between 1 and 65535.",
  "Input should be greater than or equal to 1": "Use a port between 1 and 65535.",
  "Invalid characters": "This can't contain line breaks.",
  "tls_mode must be none, starttls, or ssl": "Choose one of the listed options.",
};

// Server-written text, translated; `form` supplies the values the server bakes in.
export function serverMessage(text, form = {}, to = "") {
  if (!text) return text;
  if (PLAIN[text]) return t(PLAIN[text]);
  const port = Number.parseInt(form.port, 10);
  const host = (form.host || "").trim();
  return tServer(text, { where: host && Number.isInteger(port) ? `${host}:${port}` : "", host, to });
}

// Why an email could not be sent and what to try next, or "" when the server gave no
// reason we know. Said beside the button, with the server's details further down the page.
const NEXT_STEPS = [
  [/^(Couldn't connect to|Couldn't find mail server|Timed out connecting to|The mail server at) /, "Check the server address and port below."],
  [/^Login was rejected$/, "Check them below."],
  [/^The mail server doesn't support /, "Choose another connection security below."],
  [/^The mail server rejected /, "Check both addresses."],
  [/^(The mail server returned an error|Couldn't send the email)$/, "Try again in a moment."],
  [/^(TLS handshake failed$|Couldn't send the digest email)/, ""],
];

export function sendProblem(raw) {
  const known = NEXT_STEPS.find(([reason]) => reason.test(raw));
  if (!known) return "";
  return `${endSentence(serverMessage(raw))} ${known[1] && t(known[1])}`.trim();
}

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function toForm(view = {}) {
  return {
    host: view.host || "",
    port: view.port ? String(view.port) : EMPTY.port,
    tls_mode: view.tls_mode || EMPTY.tls_mode,
    username: view.username || "",
    from: view.from || "",
  };
}

function formatWhen(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return dateTimeLabel(date, { weekday: "short", year: "numeric", month: "short", day: "numeric" });
}

function statusLabel(status) {
  if (!status) return t("Not scheduled");
  if (status === "idle") return t("Waiting for the next scheduled time");
  if (status === "disabled") return t("Turned off");
  if (status === "sent") return t("Last email sent");
  if (status === "failed") return t("Last email failed");
  if (status.startsWith("skipped")) {
    const reason = status.replace(/^skipped:?\s*/, "");
    return t("Not sent: {reason}", { reason: reason ? serverMessage(reason) : t("email is not set up") });
  }
  return status;
}

const zoneLabel = (zone) => String(zone).replaceAll("_", " ");

// `recipient` is the saved "Send the summary to" address; when it changes the effective
// recipient is read again from the server (an environment default can also supply one).
export function EmailSettings({ recipient }) {
  const [form, setForm] = useState(EMPTY);
  const [password, setPassword] = useState("");
  const [passwordSet, setPasswordSet] = useState(false);
  const [passwordNeeded, setPasswordNeeded] = useState(false); // lost when a backup was restored
  const [to, setTo] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const [busy, setBusy] = useState(null); // "save" | "test" | "clear" | "schedule"
  const [notice, setNotice] = useState(null);
  const [testResult, setTestResult] = useState(null);
  const [schedule, setSchedule] = useState(null);
  const [draft, setDraft] = useState({ enabled: false, day: 0, time: "08:00" });
  const [scheduleNotice, setScheduleNotice] = useState(null);

  const applyView = (view) => {
    setForm(toForm(view || {}));
    setPasswordSet(Boolean(view?.password_set));
    setPasswordNeeded(Boolean(view?.password_needed));
    setTo(view?.to || "");
    setPassword("");
  };
  const applySchedule = (value) => {
    setSchedule(value || {});
    setDraft({ enabled: Boolean(value?.enabled), day: Number.isInteger(value?.day) ? value.day : 0, time: value?.time || "08:00" });
  };

  useEffect(() => {
    let alive = true;
    api("/settings/email").then((view) => { if (alive) applyView(view); }).catch((err) => { if (alive) setNotice({ tone: "warn", text: t("Couldn't load the email settings."), detail: err.message }); });
    api("/settings/digest-schedule").then((value) => { if (alive) applySchedule(value); }).catch((err) => { if (alive) setScheduleNotice({ tone: "warn", text: t("Couldn't load the schedule."), detail: err.message }); });
    return () => { alive = false; };
  }, []);
  // The address was saved in the box above: refresh only who the email goes to, so
  // anything being typed in this form is left alone.
  const firstRecipient = useRef(recipient);
  useEffect(() => {
    if (recipient === firstRecipient.current) return undefined;
    firstRecipient.current = recipient;
    let alive = true;
    api("/settings/email").then((view) => { if (alive) setTo(view?.to || ""); }).catch(() => {});
    return () => { alive = false; };
  }, [recipient]);

  const setField = (key, value) => setForm((current) => ({ ...current, [key]: value }));

  // Body shared by Save and the test send; the password only travels when typed.
  const payload = () => {
    const body = { host: form.host.trim(), tls_mode: form.tls_mode, username: form.username, from: form.from.trim() };
    const port = Number.parseInt(form.port, 10);
    if (Number.isInteger(port)) body.port = port;
    if (password) body.password = password;
    return body;
  };

  const fail = (err, setter) => {
    // The server's own words: serverMessage() gives them this form's plainer wording.
    const fields = err.rawFields || err.fields || {};
    setFieldErrors(fields);
    setter({ tone: "warn", text: Object.keys(fields).length ? t("Fix the highlighted fields, then try again.") : (serverMessage(rawMessage(err), form, to) || t("Something went wrong.")) });
  };

  const save = async (event) => {
    event.preventDefault();
    setBusy("save");
    setNotice(null);
    setFieldErrors({});
    try {
      const view = await api("/settings/email", { method: "PUT", body: JSON.stringify(payload()) });
      applyView(view);
      setNotice(view?.password_dropped
        ? { tone: "warn", text: t("Saved. The mail server changed, so type the email password again and save.") }
        : { tone: "good", text: t("Email settings saved.") });
    } catch (err) {
      fail(err, setNotice);
    } finally {
      setBusy(null);
    }
  };

  const clearPassword = async () => {
    setBusy("clear");
    setNotice(null);
    try {
      const view = await api("/settings/email", { method: "PUT", body: JSON.stringify({ password: "" }) });
      setPasswordSet(Boolean(view?.password_set));
      setPasswordNeeded(Boolean(view?.password_needed));
      setPassword("");
      setNotice({ tone: "good", text: t("Saved password removed.") });
    } catch (err) {
      fail(err, setNotice);
    } finally {
      setBusy(null);
    }
  };

  const sendTest = async () => {
    setBusy("test");
    setTestResult(null);
    setFieldErrors({});
    try {
      const result = await api("/settings/email/test", { method: "POST", body: JSON.stringify(payload()) });
      setTestResult({ tone: result?.ok ? "good" : "warn", text: serverMessage(result?.message, form, to) || (result?.ok ? t("Test email sent.") : t("The test email could not be sent.")) });
    } catch (err) {
      fail(err, setTestResult);
    } finally {
      setBusy(null);
    }
  };

  const saveSchedule = async (event) => {
    event.preventDefault();
    setBusy("schedule");
    setScheduleNotice(null);
    try {
      applySchedule(await api("/settings/digest-schedule", { method: "PUT", body: JSON.stringify({ enabled: draft.enabled, day: draft.day, time: draft.time }) }));
      setScheduleNotice({ tone: "good", text: t("Schedule saved.") });
    } catch (err) {
      setScheduleNotice({ tone: "warn", text: serverMessage(rawMessage(err)) || t("Something went wrong.") });
    } finally {
      setBusy(null);
    }
  };

  const error = (key, id) => fieldErrors[key] && <small id={id} className="field-error">{serverMessage(fieldErrors[key], form, to)}</small>;
  const invalid = (key, id, hint) => ({ "aria-invalid": !!fieldErrors[key], "aria-describedby": [hint, fieldErrors[key] && id].filter(Boolean).join(" ") || undefined });

  return <div className="email-settings">
    <form className="settings-form" onSubmit={save} aria-label={t("Email server")}>
      <div><b>{t("Email server")}</b><p className="subtle">{t("Home Radar sends email through your own mail provider (SMTP). Your provider's help pages list these details.")}</p>
        <p className="subtle" data-testid="email-recipient">{to ? t("Emails go to {address}.", { address: to }) : t("No address to send to yet. Add one in the box above.")}</p></div>
      {passwordNeeded && <Notice tone="warn" text={`${t("Backups never contain your email password, so Home Radar lost it when a backup was restored.")} ${t("Type it again below so it can send email.")}${schedule?.enabled ? ` ${t("Your weekly email is paused until then.")}` : ""}`} />}
      <label className="field"><span>{t("Server address")}</span><input type="text" autoComplete="off" spellCheck={false} placeholder="smtp.example.com" value={form.host} onChange={(e) => setField("host", e.target.value)} {...invalid("host", "smtp-host-error")} />{error("host", "smtp-host-error")}</label>
      <label className="field"><span>{t("Port")}</span><input type="number" min="1" max="65535" inputMode="numeric" value={form.port} onChange={(e) => setField("port", e.target.value)} {...invalid("port", "smtp-port-error")} />{error("port", "smtp-port-error")}</label>
      <label className="field"><span>{t("Connection security")}</span><select value={form.tls_mode} onChange={(e) => setField("tls_mode", e.target.value)} {...invalid("tls_mode", "smtp-tls-error")}>
        <option value="none">{t("None (not encrypted)")}</option>
        <option value="starttls">STARTTLS</option>
        <option value="ssl">SSL/TLS</option>
      </select>{error("tls_mode", "smtp-tls-error")}</label>
      <label className="field"><span>{t("Username")}</span><input type="text" autoComplete="off" spellCheck={false} value={form.username} onChange={(e) => setField("username", e.target.value)} {...invalid("username", "smtp-username-error")} />{error("username", "smtp-username-error")}</label>
      <label className="field"><span>{t("Password")}</span><input type="password" autoComplete="new-password" value={password} placeholder={passwordSet ? t("Leave blank to keep the saved password") : ""} onChange={(e) => setPassword(e.target.value)} {...invalid("password", "smtp-password-error", passwordNeeded && "smtp-password-hint")} />
        {passwordNeeded && <small id="smtp-password-hint" className="warn-text">{t("Type it again here, then save.")}</small>}
        {passwordSet && <small className="subtle" data-testid="password-saved">{t("A password is saved. It is never shown here.")}</small>}
        {error("password", "smtp-password-error")}</label>
      {passwordSet && <div><button type="button" className="link-button" onClick={clearPassword} disabled={!!busy}>{t("Remove saved password")}</button></div>}
      <label className="field"><span>{t("Send from")}</span><input type="email" placeholder="homeradar@example.com" value={form.from} onChange={(e) => setField("from", e.target.value)} {...invalid("from", "smtp-from-error")} />{error("from", "smtp-from-error")}</label>
      <div className="row-end"><div className="button-pair">
        <button type="button" onClick={sendTest} disabled={!!busy}>{busy === "test" ? t("Sending test…") : t("Send test email")}</button>
        <button type="submit" disabled={!!busy}>{busy === "save" ? t("Saving…") : t("Save email settings")}</button>
      </div></div>
      <Notice {...(notice || {})} />
      <Notice {...(testResult || {})} />
    </form>

    <form className="settings-form" onSubmit={saveSchedule} aria-label={t("Weekly schedule")}>
      <div><b>{t("Weekly schedule")}</b><p className="subtle">{t("Choose when the weekly summary is emailed.")}</p></div>
      <label className="check-row"><input type="checkbox" checked={draft.enabled} onChange={(e) => setDraft((d) => ({ ...d, enabled: e.target.checked }))} /> <span>{t("Send the weekly summary automatically")}</span></label>
      <label className="field"><span>{t("Day of the week")}</span><select value={draft.day} disabled={!draft.enabled} onChange={(e) => setDraft((d) => ({ ...d, day: Number(e.target.value) }))}>
        {DAYS.map((name, index) => <option key={name} value={index}>{t(name)}</option>)}
      </select></label>
      <label className="field"><span>{t("Time")}</span><input type="time" value={draft.time} disabled={!draft.enabled} onChange={(e) => setDraft((d) => ({ ...d, time: e.target.value }))} /></label>
      {schedule && <dl className="email-schedule-status">
        <div><dt>{t("Next email")}</dt><dd>{formatWhen(schedule.next_send_at) || t("Not scheduled")}</dd></div>
        <div><dt>{t("Last sent")}</dt><dd>{formatWhen(schedule.last_sent_at) || t("Never")}</dd></div>
        <div><dt>{t("Status")}</dt><dd>{statusLabel(schedule.status)}</dd></div>
        {schedule.last_error && <div><dt>{t("Last problem")}</dt><dd>{serverMessage(schedule.last_error, form, to)}{schedule.last_error_at ? ` (${formatWhen(schedule.last_error_at)})` : ""}</dd></div>}
        {schedule.timezone && <div><dt>{t("Time zone")}</dt><dd>{zoneLabel(schedule.timezone)} <small className="subtle">{t("Change it under Household clock.")}</small></dd></div>}
      </dl>}
      <div className="row-end"><button type="submit" disabled={!!busy || !draft.time}>{busy === "schedule" ? t("Saving…") : t("Save schedule")}</button></div>
      <Notice {...(scheduleNotice || {})} />
    </form>
  </div>;
}
