import React, { useEffect, useState } from "react";
import { api } from "../api";
import { getLanguage, t } from "../lib/i18n";
import { Notice } from "./Notice";

// SMTP settings, test-send and the weekly digest schedule (backend/api/email_routes.py).
// The password is write-only: the backend only tells us whether one is saved.

const EMPTY = { host: "", port: "587", tls_mode: "starttls", username: "", from: "", to: "" };
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function toForm(view = {}) {
  return {
    host: view.host || "",
    port: view.port ? String(view.port) : EMPTY.port,
    tls_mode: view.tls_mode || EMPTY.tls_mode,
    username: view.username || "",
    from: view.from || "",
    to: view.to || "",
  };
}

function formatWhen(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(getLanguage(), { weekday: "short", year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function statusLabel(status) {
  if (!status) return t("Not scheduled");
  if (status === "idle") return t("Waiting for the next scheduled time");
  if (status === "disabled") return t("Turned off");
  if (status === "sent") return t("Last email sent");
  if (status === "failed") return t("Last email failed");
  if (status.startsWith("skipped")) return t("Skipped: {reason}", { reason: status.replace(/^skipped:?\s*/, "") || t("email is not set up") });
  return status;
}

export function EmailSettings() {
  const [form, setForm] = useState(EMPTY);
  const [password, setPassword] = useState("");
  const [passwordSet, setPasswordSet] = useState(false);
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

  const setField = (key, value) => setForm((current) => ({ ...current, [key]: value }));

  // Body shared by Save and the test send; the password only travels when typed.
  const payload = () => {
    const body = { host: form.host.trim(), tls_mode: form.tls_mode, username: form.username, from: form.from.trim(), to: form.to.trim() };
    const port = Number.parseInt(form.port, 10);
    if (Number.isInteger(port)) body.port = port;
    if (password) body.password = password;
    return body;
  };

  const fail = (err, setter) => {
    setFieldErrors(err.fields || {});
    setter({ tone: "warn", text: err.message || t("Something went wrong.") });
  };

  const save = async (event) => {
    event.preventDefault();
    setBusy("save");
    setNotice(null);
    setFieldErrors({});
    try {
      applyView(await api("/settings/email", { method: "PUT", body: JSON.stringify(payload()) }));
      setNotice({ tone: "good", text: t("Email settings saved.") });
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
      setTestResult({ tone: result?.ok ? "good" : "warn", text: result?.message || (result?.ok ? t("Test email sent.") : t("The test email could not be sent.")) });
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
      setScheduleNotice({ tone: "warn", text: err.message || t("Something went wrong.") });
    } finally {
      setBusy(null);
    }
  };

  const error = (key, id) => fieldErrors[key] && <small id={id} className="field-error">{fieldErrors[key]}</small>;
  const invalid = (key, id) => ({ "aria-invalid": !!fieldErrors[key], "aria-describedby": fieldErrors[key] ? id : undefined });

  return <div className="email-settings">
    <form className="settings-form" onSubmit={save} aria-label={t("Email server")}>
      <div><b>{t("Email server")}</b><p className="subtle">{t("Home Radar sends email through your own mail provider (SMTP). Your provider's help pages list these details.")}</p></div>
      <label className="field"><span>{t("Server address")}</span><input type="text" autoComplete="off" spellCheck={false} placeholder="smtp.example.com" value={form.host} onChange={(e) => setField("host", e.target.value)} {...invalid("host", "smtp-host-error")} />{error("host", "smtp-host-error")}</label>
      <label className="field"><span>{t("Port")}</span><input type="number" min="1" max="65535" inputMode="numeric" value={form.port} onChange={(e) => setField("port", e.target.value)} {...invalid("port", "smtp-port-error")} />{error("port", "smtp-port-error")}</label>
      <label className="field"><span>{t("Connection security")}</span><select value={form.tls_mode} onChange={(e) => setField("tls_mode", e.target.value)} {...invalid("tls_mode", "smtp-tls-error")}>
        <option value="none">{t("None (not encrypted)")}</option>
        <option value="starttls">STARTTLS</option>
        <option value="ssl">SSL/TLS</option>
      </select>{error("tls_mode", "smtp-tls-error")}</label>
      <label className="field"><span>{t("Username")}</span><input type="text" autoComplete="off" spellCheck={false} value={form.username} onChange={(e) => setField("username", e.target.value)} {...invalid("username", "smtp-username-error")} />{error("username", "smtp-username-error")}</label>
      <label className="field"><span>{t("Password")}</span><input type="password" autoComplete="new-password" value={password} placeholder={passwordSet ? t("Leave blank to keep the saved password") : ""} onChange={(e) => setPassword(e.target.value)} {...invalid("password", "smtp-password-error")} />
        {passwordSet && <small className="subtle" data-testid="password-saved">{t("A password is saved.")}</small>}
        {error("password", "smtp-password-error")}</label>
      {passwordSet && <div><button type="button" className="link-button" onClick={clearPassword} disabled={!!busy}>{t("Remove saved password")}</button></div>}
      <label className="field"><span>{t("Send from")}</span><input type="email" placeholder="homeradar@example.com" value={form.from} onChange={(e) => setField("from", e.target.value)} {...invalid("from", "smtp-from-error")} />{error("from", "smtp-from-error")}</label>
      <label className="field"><span>{t("Send to")}</span><input type="email" placeholder="family@example.com" value={form.to} onChange={(e) => setField("to", e.target.value)} {...invalid("to", "smtp-to-error")} />{error("to", "smtp-to-error")}</label>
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
        {schedule.last_error && <div><dt>{t("Last problem")}</dt><dd>{schedule.last_error}{schedule.last_error_at ? ` (${formatWhen(schedule.last_error_at)})` : ""}</dd></div>}
        {schedule.timezone && <div><dt>{t("Time zone")}</dt><dd>{schedule.timezone}</dd></div>}
      </dl>}
      <div className="row-end"><button type="submit" disabled={!!busy || !draft.time}>{busy === "schedule" ? t("Saving…") : t("Save schedule")}</button></div>
      <Notice {...(scheduleNotice || {})} />
    </form>
  </div>;
}
