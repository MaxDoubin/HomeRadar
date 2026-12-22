import React, { useEffect, useState } from "react";
import { api } from "../api";
import { t } from "../lib/i18n";
import { sentence } from "../lib/format";
import { translateBackend } from "../lib/backendText";
import { bedtimeRange } from "./clock";

export const BEDTIME_PRESET = { block_start: "21:00", block_end: "07:00" };

export function DeviceBedtime({ device, policy, onPolicySaved }) {
  const [start, setStart] = useState(policy?.block_start || "");
  const [end, setEnd] = useState(policy?.block_end || "");
  const [status, setStatus] = useState(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setStart(policy?.block_start || "");
    setEnd(policy?.block_end || "");
  }, [policy?.block_start, policy?.block_end]);
  useEffect(() => {
    let cancelled = false;
    api("/bedtime").then((result) => {
      if (!cancelled) setStatus((result?.devices || []).find((entry) => entry.device_id === device.id) || null);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [device.id, policy?.block_start, policy?.block_end]);
  const save = async (next) => {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const saved = await api(`/devices/${device.id}/policy`, {
        method: "PUT",
        body: JSON.stringify({ ...policy, block_start: next.block_start || null, block_end: next.block_end || null }),
      });
      onPolicySaved?.(saved);
      setMessage(next.block_start ? t("Bedtime saved: {window}.", { window: bedtimeRange(next.block_start, next.block_end) }) : t("Bedtime turned off."));
    } catch (err) {
      setError(err.fields?.block_start || err.fields?.block_end || err.message || t("Couldn't save the bedtime."));
    } finally {
      setBusy(false);
    }
  };
  const current = bedtimeRange(policy?.block_start, policy?.block_end);
  return <section className="device-bedtime" data-testid="device-bedtime">
    <h3>{t("Bedtime")}</h3>
    <p className="subtle">{current ? t("Every night, {window}.", { window: current }) : t("Pause this device's internet every night, automatically.")}{status?.summary && current ? ` ${sentence(translateBackend(status.summary))}` : ""}</p>
    <div className="policy-times">
      <label><span>{t("Offline from")}</span><input type="time" aria-label={t("Bedtime starts")} value={start} onChange={(e) => setStart(e.target.value)} /></label>
      <label><span>{t("Back online at")}</span><input type="time" aria-label={t("Bedtime ends")} value={end} onChange={(e) => setEnd(e.target.value)} /></label>
    </div>
    <div className="button-pair">
      <button onClick={() => { setStart(BEDTIME_PRESET.block_start); setEnd(BEDTIME_PRESET.block_end); }}>{t("9 PM to 7 AM")}</button>
      <button className="primary" disabled={busy || !start || !end} onClick={() => save({ block_start: start, block_end: end })}>{busy ? t("Saving…") : t("Save bedtime")}</button>
      {current && <button disabled={busy} onClick={() => save({ block_start: null, block_end: null })}>{t("Turn off")}</button>}
    </div>
    {message && <p className="good-text small-note">{message}</p>}
    {error && <p className="inline-error">{error}</p>}
  </section>;
}
