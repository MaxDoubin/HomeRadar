import React, { useEffect, useState } from "react";
import { api } from "../../api";

export function HouseholdSection() {
  const [form, setForm] = useState({});
  const [message, setMessage] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  useEffect(() => { api("/settings").then(setForm).catch(() => {}); }, []);
  const save = async (event) => {
    event.preventDefault();
    if (form.notifications_enabled && "Notification" in window && Notification.permission === "default") {
      await Notification.requestPermission();
    }
    setMessage("");
    setFieldErrors({});
    setFormError("");
    try {
      setForm(await api("/settings", { method: "PATCH", body: JSON.stringify(form) }));
      setMessage("Saved");
    } catch (err) {
      const fields = err.fields || {};
      setFieldErrors(fields);
      setFormError(Object.keys(fields).length ? "Fix the highlighted fields, then save again." : (err.message || "Couldn't save. Try again."));
    }
  };
  return <div className="settings-group">
    <h2>Household</h2>
    <form className="panel settings-form" onSubmit={save}>
      <label className="field"><span>Household name</span><input aria-invalid={!!fieldErrors.household_name} value={form.household_name || ""} onChange={(e) => setForm({ ...form, household_name: e.target.value })} />{fieldErrors.household_name && <small className="field-error">{fieldErrors.household_name}</small>}</label>
      <label className="field"><span>Weekly summary email</span><input type="email" aria-invalid={!!fieldErrors.digest_email} value={form.digest_email || ""} onChange={(e) => setForm({ ...form, digest_email: e.target.value })} placeholder="family@example.com" />{fieldErrors.digest_email && <small className="field-error">{fieldErrors.digest_email}</small>}</label>
      <label className="field"><span>Upstream DNS</span><input aria-invalid={!!fieldErrors.dns_upstream} value={form.dns_upstream || ""} onChange={(e) => setForm({ ...form, dns_upstream: e.target.value })} />{fieldErrors.dns_upstream && <small className="field-error">{fieldErrors.dns_upstream}</small>}</label>
      <label className="toggle-row"><span><b>Browser notifications</b><small>Show alerts while this page is open.</small></span><input type="checkbox" checked={!!form.notifications_enabled} onChange={(e) => setForm({ ...form, notifications_enabled: e.target.checked })} /></label>
      <details className="advanced"><summary>Advanced: custom DNS records</summary>
        <label className="field"><span>Names Home Radar should answer itself (JSON)</span><textarea className="mono" aria-invalid={!!fieldErrors.custom_dns_records} value={form.custom_dns_records || "{}"} onChange={(e) => setForm({ ...form, custom_dns_records: e.target.value })} placeholder='{"printer.lan": "192.168.1.20"}' />{fieldErrors.custom_dns_records && <small className="field-error">{fieldErrors.custom_dns_records}</small>}</label>
      </details>
      <div className="row-end">{formError ? <span className="danger-text" role="alert">{formError}</span> : <span className="good-text">{message}</span>}<button className="primary">Save settings</button></div>
    </form>
  </div>;
}
