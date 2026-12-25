import React, { useEffect, useState } from "react";
import { api } from "../api";
import { t } from "../lib/i18n";
import { bedtimeNights, bedtimeNow } from "../lib/bedtime";
import { clockRange, endSentence } from "../lib/clock";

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
      setMessage(next.block_start ? endSentence(t("Bedtime saved: {window}.", { window: clockRange(next.block_start, next.block_end) })) : t("Bedtime turned off."));
    } catch (err) {
      setError(err.fields?.block_start || err.fields?.block_end || err.message || t("Couldn't save the bedtime."));
    } finally {
      setBusy(false);
    }
  };
  const current = clockRange(policy?.block_start, policy?.block_end);
  // A person's bedtimes (Family page) win over the one set here. When they cover every
  // night, a bedtime saved here would do nothing, so the form isn't offered.
  const personal = (prefix) => Boolean(policy?.[`${prefix}_start`] && policy?.[`${prefix}_end`]);
  const everyNight = personal("school") && personal("weekend");
  // The nights this device's own bedtime is really for: the ones the person's leave free.
  const [free] = bedtimeNights({ nights: [{ when: personal("school") ? "weekend" : personal("weekend") ? "school" : "every", start: policy?.block_start, end: policy?.block_end }] });
  const fromFamily = bedtimeNights({ nights: ["school", "weekend"].filter(personal).map((when) => ({ when, start: policy[`${when}_start`], end: policy[`${when}_end`] })) });
  const now = bedtimeNow(status);
  return <section className="device-bedtime" data-testid="device-bedtime">
    <h4>{t("Bedtime")}</h4>
    {fromFamily.length > 0 && <>
      <p className="subtle">{t("Set for the whole person on the Family page:")}</p>
      <ul className="plain-list">{fromFamily.map((line) => <li key={line}>{line}</li>)}</ul>
    </>}
    {!everyNight && <p className="subtle">{free ? endSentence(free) : fromFamily.length > 0 ? t("You can add a bedtime for this device on the other nights.") : t("Stop websites and most apps on this device every night.")}</p>}
    {now && <p className="subtle">{now}</p>}
    <p className="subtle">{t("Websites you always allow still open at bedtime.")}</p>
    {!everyNight && <><div className="policy-times">
      <label><span>{t("Bedtime starts")}</span><input type="time" value={start} onChange={(e) => setStart(e.target.value)} /></label>
      <label><span>{t("Bedtime ends")}</span><input type="time" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
    </div>
    <div className="button-pair">
      <button onClick={() => { setStart(BEDTIME_PRESET.block_start); setEnd(BEDTIME_PRESET.block_end); }}>{t("9 PM to 7 AM")}</button>
      <button className="primary" disabled={busy || !start || !end} onClick={() => save({ block_start: start, block_end: end })}>{busy ? t("Saving…") : t("Save bedtime")}</button>
      {current && <button disabled={busy} onClick={() => save({ block_start: null, block_end: null })}>{t("Turn off")}</button>}
    </div></>}
    {message && <p className="good-text small-note">{message}</p>}
    {error && <p className="inline-error">{error}</p>}
  </section>;
}
