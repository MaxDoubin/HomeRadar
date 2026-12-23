import React, { useCallback, useEffect, useState } from "react";
import { t } from "../lib/i18n";
import { rawMessage } from "../lib/format";
import {
  allowDomain, deviceLabel, DURATIONS, formatRemaining, getSafeSearch, isMissing, listAllowed, looksLikeDomain,
  removeAllowed, resetDeviceSafeSearch, setDeviceSafeSearch,
} from "../lib/dnsApi";
import { api } from "../api";
import { Notice } from "./Notice";
import { useToast } from "./Toast";

function remainingText(entry) {
  const left = formatRemaining(entry.remaining_seconds);
  if (!left) return t("Allowed for good");
  if (left.unit === "minutes") return t("{n} minutes left", { n: left.n });
  if (left.unit === "hours") return t("{n} hours left", { n: left.n });
  return t("{n} days left", { n: left.n });
}

// "Always allowed websites". With a deviceId it manages that device's own list; without
// one it manages the household list and shows device-specific entries read-only-ish
// (they can still be removed). Hides itself when the backend has no allow list.
export function AllowedWebsites({ deviceId = null, devices: devicesProp, onMissing }) {
  const toast = useToast();
  const [fetchedDevices, setFetchedDevices] = useState([]);
  const devices = devicesProp || fetchedDevices;
  useEffect(() => {
    if (deviceId != null || devicesProp) return;
    api("/devices").then((list) => setFetchedDevices(Array.isArray(list) ? list : [])).catch(() => {});
  }, [deviceId, devicesProp]);
  const [entries, setEntries] = useState(null);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState("");
  const [domain, setDomain] = useState("");
  const [minutes, setMinutes] = useState("");
  const [domainError, setDomainError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await listAllowed();
      setEntries([
        ...(deviceId == null ? (data.household || []) : []),
        ...(deviceId == null ? (data.devices || []) : (data.devices || []).filter((e) => Number(e.device_id) === Number(deviceId))),
      ]);
      setError("");
    } catch (err) {
      if (isMissing(err)) { setMissing(true); onMissing?.(); }
      else setError(err.message || t("Couldn't load your allowed websites."));
    }
  }, [deviceId]);
  useEffect(() => { load(); }, [load]);

  const add = async (event) => {
    event.preventDefault();
    if (!looksLikeDomain(domain)) {
      setDomainError(t("That doesn't look like a website address. Try something like example.com."));
      return;
    }
    setDomainError(""); setBusy(true); setError("");
    try {
      await allowDomain({ domain: domain.trim(), scope: deviceId == null ? "household" : "device", deviceId, minutes: minutes ? Number(minutes) : null, confirmThreat: false });
      toast.success(t("{domain} will always be allowed.", { domain: domain.trim() }));
      setDomain(""); setMinutes("");
      await load();
    } catch (err) {
      const text = err.status === 409 && /malware|phishing|scam/i.test(rawMessage(err))
        ? t("That website is on a list of known dangerous sites. Use \"Check a website\" on the Protection page to review it and confirm.")
        : err.message || t("Couldn't allow that website. Try again.");
      setError(text); toast.error(text);
    } finally {
      setBusy(false);
    }
  };
  const remove = async (entry) => {
    setError("");
    try {
      await removeAllowed({ domain: entry.domain, scope: entry.scope, deviceId: entry.device_id });
      toast.success(t("{domain} is no longer on the allowed list.", { domain: entry.domain }));
      await load();
    } catch (err) {
      const text = err.message || t("Couldn't remove that website. Try again.");
      setError(text); toast.error(text);
    }
  };
  const scopeText = (entry) => {
    if (entry.scope === "household") return t("Whole household");
    const device = devices.find((item) => Number(item.id) === Number(entry.device_id));
    return device ? deviceLabel(device) : t("One device");
  };

  if (missing) return null;
  const idBase = deviceId == null ? "household" : `device-${deviceId}`;
  return <div className="allowed-websites">
    <p className="subtle">{deviceId == null
      ? t("Websites here open even at bedtime or when another rule would block them. They stay closed on a device that is paused, blocked or waiting for your approval. A site on the dangerous list stays blocked unless you confirmed the warning.")
      : t("On this device, websites here open even at bedtime or when another rule would block them. They stay closed while the device is paused, blocked or waiting for your approval. A site on the dangerous list stays blocked unless you confirmed the warning.")}</p>
    <form className="inline-form" onSubmit={add} noValidate>
      <input id={`allow-domain-${idBase}`} type="text" inputMode="url" autoCapitalize="off" autoCorrect="off" spellCheck="false" value={domain} onChange={(e) => { setDomain(e.target.value); setDomainError(""); }} placeholder={t("example.com")} aria-label={t("Website to always allow")} aria-invalid={domainError ? "true" : undefined} aria-describedby={domainError ? `allow-err-${idBase}` : undefined} />
      <select value={minutes} onChange={(e) => setMinutes(e.target.value)} aria-label={t("For how long")}>
        {DURATIONS.map((item) => <option key={item.value} value={item.value}>{t(item.label)}</option>)}
      </select>
      <button type="submit" disabled={busy || !domain.trim()}>{busy ? t("Adding…") : t("Always allow")}</button>
    </form>
    {domainError && <p id={`allow-err-${idBase}`} className="field-error" role="alert">{domainError}</p>}
    {error && <Notice tone="warn" text={error} />}
    {entries && entries.length === 0 && <p className="empty">{t("No websites on the list yet.")}</p>}
    {entries && entries.length > 0 && <ul className="allowed-list">
      {entries.map((entry) => <li key={entry.id ?? `${entry.scope}-${entry.device_id}-${entry.domain}`}>
        <span><b className="mono">{entry.domain}</b><small>{deviceId == null ? `${scopeText(entry)} · ` : ""}{remainingText(entry)}{entry.threat_confirmed ? ` · ${t("You confirmed it despite a warning")}` : ""}</small>{entry.blocked_as_dangerous && <small className="warn-text">{t("Still blocked: it is on the dangerous list now. If you are sure it is safe, check it under “Check a website” on the Protection page.")}</small>}</span>
        <button type="button" onClick={() => remove(entry)} aria-label={t("Remove {domain}", { domain: entry.domain })}>{t("Remove")}</button>
      </li>)}
    </ul>}
  </div>;
}

const SS_VALUES = [["follow", "Same as the household"], ["on", "Always on"], ["off", "Off for this device"]];
const YT_VALUES = [["follow", "Same as the household"], ["off", "Off"], ["moderate", "Moderate"], ["strict", "Strict"]];
const toSs = (v) => (v === true ? "on" : v === false ? "off" : "follow");
const toYt = (v) => (v == null ? "follow" : v);

// Per-device SafeSearch / YouTube setting plus that device's allowed websites.
// Self-contained: give it a deviceId and it fetches and saves by itself.
export function DeviceProtection({ deviceId }) {
  const toast = useToast();
  const [state, setState] = useState(null);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [allowMissing, setAllowMissing] = useState(false);

  useEffect(() => {
    let live = true;
    setState(null); setMissing(false);
    getSafeSearch().then((data) => { if (live) setState(data); }).catch((err) => {
      if (!live) return;
      if (isMissing(err)) setMissing(true); else setError(err.message || t("Couldn't load these settings."));
    });
    return () => { live = false; };
  }, [deviceId]);

  const mine = (state?.devices || []).find((item) => Number(item.device_id) === Number(deviceId)) || {};
  const save = async (changes, okText) => {
    setBusy(true); setError("");
    try {
      const saved = await setDeviceSafeSearch(deviceId, changes);
      setState((current) => ({ ...current, devices: [...(current?.devices || []).filter((item) => Number(item.device_id) !== Number(deviceId)), saved] }));
      toast.success(okText);
    } catch (err) {
      const text = err.message || t("Couldn't save that. Try again.");
      setError(text); toast.error(text);
    } finally { setBusy(false); }
  };
  const reset = async () => {
    setBusy(true); setError("");
    try {
      await resetDeviceSafeSearch(deviceId);
      setState((current) => ({ ...current, devices: (current?.devices || []).filter((item) => Number(item.device_id) !== Number(deviceId)) }));
      toast.success(t("This device now follows the household settings."));
    } catch (err) {
      const text = err.message || t("Couldn't save that. Try again."); setError(text); toast.error(text);
    } finally { setBusy(false); }
  };
  const hasOverride = mine.safesearch != null || mine.youtube_restricted != null;
  const householdSs = state?.enabled ? t("on") : t("off");
  const householdYt = state ? t(state.youtube_restricted || "off") : "";
  if (missing && allowMissing) return null;
  return <section className="device-protection" aria-label={t("Protection for this device")}>
    <h4>{t("Protection")}</h4>
    {!missing && <>
      <label className="field"><span>{t("Safe search")}</span>
        <select value={toSs(mine.safesearch)} disabled={!state || busy} onChange={(e) => {
          const v = e.target.value;
          save({ safesearch: v === "follow" ? null : v === "on" }, t("Safe search updated for this device."));
        }}>
          {SS_VALUES.map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}
        </select>
        <small className="subtle">{state ? t("Hides adult results in Google, Bing and DuckDuckGo. Other search engines aren't changed. The household setting is {state}.", { state: householdSs }) : t("Hides adult results in Google, Bing and DuckDuckGo. Other search engines aren't changed.")}</small>
      </label>
      <label className="field"><span>{t("YouTube Restricted Mode")}</span>
        <select value={toYt(mine.youtube_restricted)} disabled={!state || busy} onChange={(e) => {
          const v = e.target.value;
          save({ youtube_restricted: v === "follow" ? null : v }, t("YouTube setting updated for this device."));
        }}>
          {YT_VALUES.map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}
        </select>
        <small className="subtle">{state ? t("Filters out videos meant for adults. The household setting is {state}.", { state: householdYt }) : t("Filters out videos meant for adults.")}</small>
      </label>
      {hasOverride && <button type="button" onClick={reset} disabled={busy}>{t("Use household settings")}</button>}
      {error && <Notice tone="warn" text={error} />}
    </>}
    {!allowMissing && <h4>{t("Always allowed websites")}</h4>}
    <AllowedWebsites deviceId={deviceId} onMissing={() => setAllowMissing(true)} />
  </section>;
}
