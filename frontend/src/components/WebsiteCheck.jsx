import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { t } from "../lib/i18n";
import { tServer } from "../lib/serverText";
import { allowDomain, categoryWords, checkDomain, deviceLabel, DURATIONS, isMissing, looksLikeDomain } from "../lib/dnsApi";
import { Notice } from "./Notice";
import { useToast } from "./Toast";

// "Check a website": would Home Radar block this, why, and can it be allowed?
// Props: deviceId (check as this device and allow only for it), initialDomain + autoCheck
// (used by the Allow buttons on the Traffic page), compact (no heading), onAllowed.
export function WebsiteCheck({ deviceId = null, initialDomain = "", autoCheck = false, compact = false, wasBlocked = false, onAllowed }) {
  const toast = useToast();
  const [domain, setDomain] = useState(initialDomain);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [missing, setMissing] = useState(false);
  const [devices, setDevices] = useState(null);
  const [scope, setScope] = useState(deviceId != null ? String(deviceId) : "household");
  const [minutes, setMinutes] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [understood, setUnderstood] = useState(false);
  const [allowing, setAllowing] = useState(false);
  const [allowed, setAllowed] = useState(false);
  const inputRef = useRef(null);
  const warningRef = useRef(null);
  useEffect(() => { if (confirming) warningRef.current?.focus(); }, [confirming]);

  const run = async (value) => {
    const text = value.trim();
    setResult(null); setError(""); setConfirming(false); setUnderstood(false); setAllowed(false);
    if (!looksLikeDomain(text)) {
      setError(t("That doesn't look like a website address. Try something like example.com."));
      inputRef.current?.focus();
      return;
    }
    setBusy(true);
    try {
      setResult(await checkDomain(text, deviceId));
    } catch (err) {
      if (isMissing(err) && !/device/i.test(err.message || "")) setMissing(true);
      else setError(err.message || t("Couldn't check that website just now. Try again in a moment."));
    } finally {
      setBusy(false);
    }
  };
  const submit = (event) => { event.preventDefault(); run(domain); };
  useEffect(() => { if (autoCheck && initialDomain) run(initialDomain); }, []);

  // Only fetch the device list when the person might choose one device.
  const canAllow = result?.blocked && result.overridable;
  useEffect(() => {
    if (!canAllow || deviceId != null || devices) return;
    api("/devices").then((list) => setDevices(Array.isArray(list) ? list : [])).catch(() => setDevices([]));
  }, [canAllow, deviceId, devices]);

  const doAllow = async (confirmThreat) => {
    setAllowing(true); setError("");
    try {
      await allowDomain({
        domain: result.domain,
        scope: scope === "household" ? "household" : "device",
        deviceId: scope === "household" ? null : Number(scope),
        minutes: minutes ? Number(minutes) : null,
        confirmThreat,
      });
      setAllowed(true); setConfirming(false);
      toast.success(t("{domain} is now allowed.", { domain: result.domain }));
      onAllowed?.(result.domain);
    } catch (err) {
      if (err.status === 409 && /malware|phishing|scam/i.test(err.message || "")) setConfirming(true);
      else setError(err.message || t("Couldn't allow that website. Try again."));
    } finally {
      setAllowing(false);
    }
  };
  const clickAllow = () => (result.needs_confirm ? setConfirming(true) : doAllow(false));

  if (missing) return null;
  const input = <form className="inline-form website-check-form" onSubmit={submit}>
    <input ref={inputRef} type="text" inputMode="url" autoCapitalize="off" autoCorrect="off" spellCheck="false" value={domain} onChange={(e) => setDomain(e.target.value)} placeholder={t("example.com")} aria-label={t("Website to check")} aria-invalid={error && !result ? "true" : undefined} />
    <button type="submit" disabled={busy || !domain.trim()}>{busy ? t("Checking…") : t("Check")}</button>
  </form>;
  return <article className={`panel website-check${compact ? " compact" : ""}`} aria-label={t("Check a website")}>
    {!compact && <header><h2>{t("Check a website")}</h2></header>}
    {!compact && <p className="subtle">{t("Wondering why a site won't open, or whether it's safe? Type its address to see what Home Radar would do.")}</p>}
    {!autoCheck && input}
    {error && <Notice tone="warn" text={error} />}
    {result && <div className="website-result" role="status">
      <p className={`website-verdict ${result.blocked ? "blocked" : "ok"}`}>
        <b>{result.domain}</b> {result.blocked ? t("would be blocked") : t("is not blocked")}
      </p>
      {result.blocked && <p>{explainBlock(result)}</p>}
      {result.blocked && result.matched_rule && <p className="subtle">{t("Matched rule: {rule}", { rule: result.matched_rule })}</p>}
      {!result.blocked && result.allowed_by && <p className="subtle">{t("It is on your always-allowed list.")}</p>}
      {!result.blocked && !result.allowed_by && wasBlocked && <p className="subtle">{t("It was blocked earlier, but a rule has changed since, so nothing is blocking it right now.")}</p>}
      {!result.blocked && !result.allowed_by && <p className="subtle">{t("Nothing in Home Radar stops it right now. If it still won't open, the problem is probably the website itself or your internet connection.")}</p>}
      {result.blocked && result.redirects_to && <p className="subtle">{t("It sends visitors on to {target}, and that address is what gets blocked.", { target: result.redirects_to })}</p>}
      {result.safe_version && <p className="subtle">{result.safe_version === "youtube" ? t("It opens in YouTube Restricted Mode.") : t("It opens with safe search on.")}</p>}
      {result.explanation && <p className="subtle">{tServer(result.explanation)}</p>}
      {result.protection_on === false && <p className="subtle"><b>{t("Protection isn't running, so nothing is being blocked right now. This is what would happen once it is on.")}</b></p>}
      {result.blocked && !result.overridable && !result.explanation && <p className="subtle">{t("This block can't be overridden with an allow rule.")}</p>}
      {canAllow && !allowed && !confirming && <div className="allow-controls">
        {deviceId == null && <label className="field"><span>{t("Allow for")}</span>
          <select value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="household">{t("The whole household")}</option>
            {(devices || []).map((device) => <option key={device.id} value={String(device.id)}>{deviceLabel(device)}</option>)}
          </select></label>}
        <label className="field"><span>{t("For how long")}</span>
          <select value={minutes} onChange={(e) => setMinutes(e.target.value)}>
            {DURATIONS.map((item) => <option key={item.value} value={item.value}>{t(item.label)}</option>)}
          </select></label>
        <button type="button" className="primary" onClick={clickAllow} disabled={allowing}>{allowing ? t("Allowing…") : t("Allow this website")}</button>
      </div>}
      {confirming && <div className="threat-warning" role="alertdialog" tabIndex={-1} ref={warningRef} aria-labelledby={`tw-${result.domain}`}>
        <b id={`tw-${result.domain}`}>{t("Careful: this site may be dangerous")}</b>
        <p>{t("{domain} is on a list of known malware, phishing or scam sites. Allowing it could put your family's devices and passwords at risk. Only continue if you are sure it is safe.", { domain: result.domain })}</p>
        <label className="check-line"><input type="checkbox" checked={understood} onChange={(e) => setUnderstood(e.target.checked)} /> {t("I understand the risk and want to allow it anyway")}</label>
        <div className="row-end">
          <button type="button" onClick={() => { setConfirming(false); setUnderstood(false); }}>{t("Keep it blocked")}</button>
          <button type="button" className="danger-button" disabled={!understood || allowing} onClick={() => doAllow(true)}>{allowing ? t("Allowing…") : t("Allow anyway")}</button>
        </div>
      </div>}
      {allowed && <Notice tone="good" text={t("Allowed. It may take a moment for devices to notice.")} />}
    </div>}
  </article>;
}

function explainBlock(result) {
  const why = categoryWords(result.category);
  if (result.category === "threat") return t("It's on {why}, so Home Radar stops devices from reaching it to keep your family safe.", { why });
  return t("It's blocked because of {why}.", { why });
}

// A small "Allow" button used beside blocked domains; expands the same check-and-allow flow.
export function AllowButton({ domain, deviceId = null }) {
  const [open, setOpen] = useState(false);
  if (open) return <div className="allow-inline"><WebsiteCheck compact autoCheck wasBlocked initialDomain={domain} deviceId={deviceId} /><button type="button" className="link-button" onClick={() => setOpen(false)}>{t("Close")}</button></div>;
  return <button type="button" className="small-button" onClick={() => setOpen(true)} aria-label={t("Allow {domain}", { domain })}>{t("Allow")}</button>;
}
