import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { categoryInline, reasonFor } from "../lib/categories";
import { formatClock } from "../insights";
import { t } from "../lib/i18n";
import { translateBackend } from "../lib/backendText";
import { rawMessage } from "../lib/format";
import { allowDomain, categoryWords, checkDomain, deviceLabel, DURATIONS, isMissing, looksLikeDomain } from "../lib/dnsApi";
import { distinctNames } from "../insights";
import { Notice } from "./Notice";
import { useToast } from "./Toast";

// Why a name stays open whatever this home's rules say, by the source /dns/check gives.
const whyOpen = (source) => ({
  "always reachable": t("This is always reachable, even during a pause or bedtime. Home Radar does not write visits down, but the browser's own history can still show them."),
  "connection test": t("Phones use this name to test your Wi-Fi. It keeps working during a pause or bedtime, so that the phone doesn't take your Wi-Fi for broken and switch to mobile data. Everything else stays closed."),
})[source] || t("It is on your always-allowed list.");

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
  const [checkAs, setCheckAs] = useState(null); // the device the last answer was for
  const [confirming, setConfirming] = useState(false);
  const [understood, setUnderstood] = useState(false);
  const [allowing, setAllowing] = useState(false);
  const [allowed, setAllowed] = useState(false);
  const labels = distinctNames(devices, deviceLabel);
  const inputRef = useRef(null);
  const latest = useRef(0);
  const warningRef = useRef(null);
  useEffect(() => { if (confirming) warningRef.current?.focus(); }, [confirming]);

  // The appliance's own reason, never in English under a Spanish page.
  const explain = (err, fallback) => setError(reasonFor(err, fallback) || fallback);

  const run = async (value, forDevice = null, again = false) => {
    const text = value.trim();
    if (!again) setResult(null); // asking again for another device keeps the answer (and the menu) in place
    setError(""); setConfirming(false); setUnderstood(false); setAllowed(false);
    if (!looksLikeDomain(text)) {
      setError(t("That doesn't look like a website address. Try something like example.com."));
      inputRef.current?.focus();
      return;
    }
    const ask = ++latest.current;
    setBusy(true);
    setCheckAs(forDevice);
    if (deviceId == null) setScope(forDevice == null ? "household" : String(forDevice));
    try {
      const answer = await checkDomain(text, deviceId ?? forDevice);
      if (ask === latest.current) setResult(answer);
    } catch (err) {
      if (ask !== latest.current) return;
      setResult(null);
      if (isMissing(err) && !/device/i.test(rawMessage(err))) setMissing(true);
      else explain(err, t("Couldn't check that website just now. Try again in a moment."));
    } finally {
      if (ask === latest.current) setBusy(false);
    }
  };
  const submit = (event) => { event.preventDefault(); run(domain); };
  useEffect(() => { if (autoCheck && initialDomain) run(initialDomain); }, []);

  // The device list is only needed once there is an answer to look at for one device.
  const canAllow = result?.blocked && result.overridable;
  useEffect(() => {
    if (!result || deviceId != null || devices) return;
    api("/devices").then((list) => setDevices(Array.isArray(list) ? list : [])).catch(() => setDevices([]));
  }, [result, deviceId, devices]);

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
      if (err.status === 409 && /malware|phishing|scam/i.test(rawMessage(err))) setConfirming(true);
      else explain(err, t("Couldn't allow that website. Try again."));
    } finally {
      setAllowing(false);
    }
  };
  const clickAllow = () => (result.needs_confirm ? setConfirming(true) : doAllow(false));

  if (missing) return null;
  // Asked about the home, but the block may belong to one person or device.
  const notForEveryone = Boolean(result && !result.blocked && !result.allowed_by && wasBlocked && deviceId == null && checkAs == null);
  const input = <form className="inline-form website-check-form" onSubmit={submit}>
    <input ref={inputRef} type="text" inputMode="url" autoCapitalize="off" autoCorrect="off" spellCheck="false" value={domain} onChange={(e) => setDomain(e.target.value)} placeholder={t("example.com")} aria-label={t("Website to check")} aria-invalid={error && !result ? "true" : undefined} />
    <button type="submit" disabled={busy || !domain.trim()}>{busy ? t("Checking…") : t("Check")}</button>
  </form>;
  return <article className={`panel website-check${compact ? " compact" : ""}`} aria-label={t("Check a website")}>
    {!compact && <header><h2 id="website-check-title">{t("Check a website")}</h2></header>}
    {!compact && <p className="subtle">{t("Wondering why a site won't open, or whether it's safe? Type its address to see what Home Radar would do.")}</p>}
    {!autoCheck && input}
    {error && <Notice tone="warn" text={error} />}
    {result && <div className="website-result" role="status">
      <p className={`website-verdict ${result.blocked ? "blocked" : "ok"}`}>
        <b>{result.domain}</b> {result.blocked ? t("would be blocked") : t("is not blocked")}
      </p>
      {result.blocked && <p>{explainBlock(result)}</p>}
      {result.blocked && changeHint(result) && <p className="subtle">{changeHint(result)}</p>}
      {!result.blocked && exemptText(result) && <p>{exemptText(result)}</p>}
      {result.protection_on === false && <p className="subtle">{t("Protection isn't running, so this is what would happen once it is on.")}</p>}
      {result.blocked && result.matched_rule && <p className="subtle">{t("Matched rule: {rule}", { rule: result.matched_rule })}</p>}
      {!result.blocked && result.allowed_by && <p className="subtle">{whyOpen(result.allowed_by)}</p>}
      {notForEveryone && <p className="subtle">{t("It isn't blocked for everyone at home. It was blocked earlier, so it may be blocked for just one person or device, or a rule has changed since.")}</p>}
      {!result.blocked && !result.allowed_by && wasBlocked && !notForEveryone && <p className="subtle">{t("It was blocked earlier, but a rule has changed since, so nothing is blocking it right now.")}</p>}
      {!result.blocked && !result.allowed_by && !notForEveryone && <p className="subtle">{t("Nothing in Home Radar stops it right now. If it still won't open, the problem is probably the website itself or your internet connection.")}</p>}
      {result.explanation && <p className="subtle">{translateBackend(result.explanation)}</p>}
      {result.blocked && !result.overridable && !result.explanation && <p className="subtle">{t("This block can't be overridden with an allow rule.")}</p>}
      {deviceId == null && devices?.length > 0 && <label className="field check-as"><span>{t("Check it for")}</span>
        <select value={checkAs ?? ""} aria-busy={busy || undefined} onChange={(e) => run(result.domain, e.target.value ? Number(e.target.value) : null, true)}>
          <option value="">{t("Everyone at home")}</option>
          {devices.map((device, index) => <option key={device.id} value={String(device.id)}>{labels[index]}</option>)}
        </select></label>}
      {canAllow && !allowed && !confirming && <div className="allow-controls">
        {deviceId == null && <label className="field"><span>{t("Allow for")}</span>
          <select value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="household">{t("The whole household")}</option>
            {(devices || []).map((device, index) => <option key={device.id} value={String(device.id)}>{labels[index]}</option>)}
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

// The rules of one device that /dns/check names in `reason` (backend/dns/decision.py).
const POLICY_RULES = {
  "internet paused for device": "The internet is paused on this device.",
  "device blocked by household": "This device is blocked from using the internet.",
  "custom device domain rule": "It's on this device's own list of blocked websites.",
};

// Names the kind of website and whose choice it was: the home, a person or this device.
function explainBlock(result) {
  const why = t(categoryWords(result.category));
  const by = result.decided_by;
  const vars = { category: categoryInline(result.category), name: by?.person_name };
  if (by?.scope === "home") return t("It's on the {category} list, which is blocked for everyone at home.", vars);
  if (by?.scope === "person") return t("It's on the {category} list, which is blocked for {name}.", vars);
  if (by?.scope === "device") return t("It's on the {category} list, which is blocked for this device only.", vars);
  if (result.category === "threat") return t("It's on {why}, so Home Radar stops devices from reaching it to keep your family safe.", { why });
  if (result.category === "quarantine") return t("This device is waiting for your approval, so it can't open websites yet.");
  if (result.category === "policy") {
    const until = formatClock(result.bedtime_until);
    if (until) return t("It's bedtime on this device (until {time}).", { time: until });
    const rule = POLICY_RULES[result.reason];
    if (rule) return t(rule);
  }
  return t("It's blocked because of {why}.", { why });
}

// Where that choice can be changed, for a block that is somebody's choice.
function changeHint(result) {
  const scope = result.decided_by?.scope;
  if (scope === "home") return t("You can change this under \"What to block\" on the Protection page.");
  if (scope === "person") return t("You can change this under \"What to block\" on the Family page.");
  if (scope === "device") return t("You can change this under \"What to block\" in the device's own page.");
  return "";
}

// The home or this device's owner is blocked from it, but this device may visit it.
function exemptText(result) {
  if (!result.exempt) return "";
  const by = result.exempt.decided_by;
  const vars = { category: categoryInline(result.exempt.category), name: by?.person_name };
  const owner = result.exempt.blocked_for;
  if (owner?.scope === "person") return t("It's on the {category} list, which is blocked for {name} but allowed on this device.", { ...vars, name: owner.person_name });
  return by?.scope === "person"
    ? t("It's on the {category} list, which is blocked at home but allowed for {name}.", vars)
    : t("It's on the {category} list, which is blocked at home but allowed for this device.", vars);
}

// A small "Allow" button used beside blocked domains; expands the same check-and-allow flow.
export function AllowButton({ domain, deviceId = null }) {
  const [open, setOpen] = useState(false);
  if (open) return <div className="allow-inline"><WebsiteCheck compact autoCheck wasBlocked initialDomain={domain} deviceId={deviceId} /><button type="button" className="link-button" onClick={() => setOpen(false)}>{t("Close")}</button></div>;
  return <button type="button" className="small-button" onClick={() => setOpen(true)} aria-label={t("Allow {domain}", { domain })}>{t("Allow")}</button>;
}
