import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { distinctNames } from "../insights";
import { translateBackend } from "../lib/backendText";
import { categoryInline, reasonFor } from "../lib/categories";
import { rawMessage } from "../lib/format";
import { t } from "../lib/i18n";
import { allowDomain, blockReason, checkDomain, deviceLabel, DURATIONS, isMissing, looksLikeDomain } from "../lib/dnsApi";
import { DecisionSteps } from "./DecisionSteps";
import { Notice } from "./Notice";
import { useToast } from "./Toast";

// "Check a website": would Home Radar block this, why, and can it be allowed?
// Props: deviceId (check as this device and allow only for it), initialDomain + autoCheck
// (used by the Allow buttons under Website lookups), compact (no heading), onAllowed,
// devices (the dashboard's list; fetched when it is needed and not given), onNavigate, here
// (this is the card on the Protection page) with onSetUp (goes to the setup steps below it),
// simulated (the household is a demo).
//
// Rules differ per device, so without a fixed device the person can choose one, and an
// answer about the whole home always names the devices it does not hold for.
export function WebsiteCheck({ deviceId = null, initialDomain = "", autoCheck = false, compact = false, wasBlocked = false, devices: given, here = false, onSetUp, onNavigate, onAllowed, simulated = false }) {
  const toast = useToast();
  const [domain, setDomain] = useState(initialDomain);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [missing, setMissing] = useState(false);
  const [fetched, setFetched] = useState(null);
  const devices = given || fetched;
  const labels = distinctNames(devices, deviceLabel);
  const [checkFor, setCheckFor] = useState(deviceId != null ? String(deviceId) : "");
  const [scope, setScope] = useState(deviceId != null ? String(deviceId) : "household");
  const [minutes, setMinutes] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [understood, setUnderstood] = useState(false);
  const [allowing, setAllowing] = useState(false);
  const [allowed, setAllowed] = useState(false);
  const inputRef = useRef(null);
  const latest = useRef(0); // a slow answer to an earlier question is not shown
  const verdictRef = useRef(null);
  const toVerdict = useRef(false);
  const warningRef = useRef(null);
  // A device button that was pressed is gone once the new answer is here.
  useEffect(() => { if (result && toVerdict.current) { toVerdict.current = false; verdictRef.current?.focus(); } }, [result]);
  useEffect(() => { if (confirming) warningRef.current?.focus(); }, [confirming]);

  // The appliance's own reason, never in English on a Spanish page.
  const explain = (err, fallback) => setError(reasonFor(err, fallback) || fallback);

  const run = async (value, forDevice = checkFor) => {
    const text = value.trim();
    setResult(null); setError(""); setConfirming(false); setUnderstood(false); setAllowed(false);
    if (!looksLikeDomain(text)) {
      setError(t("That doesn't look like a website address. Try something like example.com."));
      inputRef.current?.focus();
      return;
    }
    const ask = ++latest.current;
    setBusy(true);
    try {
      const answer = await checkDomain(text, forDevice === "" ? null : Number(forDevice));
      if (ask !== latest.current) return;
      setResult(answer);
      // Whoever asked about one device most likely wants to allow it there, not for everybody.
      setScope(forDevice === "" ? "household" : forDevice);
    } catch (err) {
      if (ask !== latest.current) return;
      if (isMissing(err) && !/device/i.test(rawMessage(err))) setMissing(true);
      else explain(err, t("Couldn't check that website just now. Try again in a moment."));
    } finally {
      if (ask === latest.current) setBusy(false);
    }
  };
  const submit = (event) => { event.preventDefault(); run(domain); };
  useEffect(() => { if (autoCheck && initialDomain) run(initialDomain); }, []);
  const pickDevice = (id) => {
    setCheckFor(String(id));
    toVerdict.current = true;
    run(result.domain, String(id));
  };

  const canAllow = result?.blocked && result.overridable;
  // The device list is only needed once there is an answer to look at for one device.
  useEffect(() => {
    if (!result || deviceId != null || devices) return;
    api("/devices").then((list) => setFetched(Array.isArray(list) ? list : [])).catch(() => setFetched([]));
  }, [result, deviceId, devices]);

  const nameOf = (id, entry) => {
    const index = (devices || []).findIndex((item) => Number(item.id) === Number(id));
    if (index !== -1) return labels[index];
    return deviceLabel(entry.display_name ? entry : { display_name: entry.name });
  };
  const checkedDevice = result?.device_id != null && deviceId == null ? nameOf(result.device_id, { name: t("One device") }) : "";
  // Asked about the home: devices with a rule about this site, devices where hardly any site
  // opens, and devices that may open it although the home blocks it.
  const elsewhere = result?.blocked_on || [];
  const ruled = elsewhere.filter((item) => !item.all_websites);
  const closed = elsewhere.filter((item) => item.all_websites);
  const openOn = result?.open_on || [];
  const deviceButtons = (list) => <div className="button-row">{list.map((item) => <button key={item.device_id} type="button" className="small-button" disabled={busy} onClick={() => pickDevice(item.device_id)}>{nameOf(item.device_id, item)}</button>)}</div>;
  const off = result?.protection_on === false;
  const wayOn = here ? onSetUp && { label: t("Go to the setup steps"), go: onSetUp } : onNavigate && { label: t("See Protection"), go: () => onNavigate("Protection") };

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
  const input = <form className="inline-form website-check-form" onSubmit={submit}>
    <input ref={inputRef} type="text" inputMode="url" autoCapitalize="off" autoCorrect="off" spellCheck="false" value={domain} onChange={(e) => setDomain(e.target.value)} placeholder={t("example.com")} aria-label={t("Website to check")} aria-invalid={error && !result ? "true" : undefined} />
    {deviceId == null && devices?.length > 0 && <select className="website-check-for" aria-label={t("Check for")} value={checkFor} onChange={(e) => { setCheckFor(e.target.value); setResult(null); latest.current += 1; setBusy(false); }}>
      <option value="">{t("Any device")}</option>
      {devices.map((device, index) => <option key={device.id} value={String(device.id)}>{labels[index]}</option>)}
    </select>}
    <button type="submit" disabled={busy || !domain.trim()}>{busy ? t("Checking…") : t("Check")}</button>
  </form>;
  return <article className={`panel website-check${compact ? " compact" : ""}`} aria-label={t("Check a website")}>
    {!compact && <header><h2 id="website-check-title">{t("Check a website")}</h2></header>}
    {!compact && <p className="subtle">{t("Wondering why a site won't open, or whether it's safe? Type its address to see what Home Radar would do.")}</p>}
    {!autoCheck && input}
    {error && <Notice tone="warn" text={error} />}
    {result && <div className="website-result" role="status">
      <p className={`website-verdict ${off ? "" : result.blocked || elsewhere.length ? "blocked" : "ok"}`} tabIndex={-1} ref={verdictRef}>
        <b>{result.domain}</b>{off ? "" : ` ${verdict(result, checkedDevice, { ruled, closed, openOn })}`}
      </p>
      {off && <div className="website-off"><p><b>{t("Protection isn't running, so nothing is being blocked right now.")}</b>{wayOn && <> <button type="button" className="link-button" onClick={wayOn.go}>{wayOn.label}</button></>}</p>
        <p>{onceItIsOn(result, checkedDevice, { elsewhere, openOn })}</p></div>}
      {result.blocked && blockReason(result) && <p>{blockReason(result)}</p>}
      {result.blocked && changeHint(result, here) && <p className="subtle">{changeHint(result, here)}</p>}
      {!result.blocked && exemptText(result) && <p>{exemptText(result)}</p>}
      {result.blocked && result.matched_rule && <p className="subtle">{t("Matched rule: {rule}", { rule: result.matched_rule })}</p>}
      {!result.blocked && result.allowed_by && <p className="subtle">{allowedText(result.allowed_by)}</p>}
      {ruled.length > 0 && <div className="website-devices"><p>{t("No rule for the whole home blocks it, but these devices have their own. Choose one to see why:")}</p>
        {deviceButtons(ruled)}</div>}
      {closed.length > 0 && <div className="website-devices"><p>{off
        ? t("Almost no website would open on these devices right now, this one included. It can be because of a bedtime, a pause or a block, or because the device is waiting for your approval. Choose one to see which:")
        : t("Almost no website opens on these devices right now, this one included. It can be because of a bedtime, a pause or a block, or because the device is waiting for your approval. Choose one to see which:")}</p>
        {deviceButtons(closed)}</div>}
      {openOn.length > 0 && <div className="website-devices"><p>{t("These devices are an exception: they have a rule of their own that lets it through. Choose one to see why:")}</p>
        {deviceButtons(openOn)}</div>}
      {elsewhere.length > 0 && !off && <p className="subtle">{t("On any other device, Home Radar doesn't stop it. If it still won't open there, the problem is probably the website itself or your internet connection.")}</p>}
      {!result.blocked && !result.allowed_by && !off && !elsewhere.length && <p className="subtle">{nothingBlocksIt(result, wasBlocked)}</p>}
      {result.blocked && result.redirects_to && <p className="subtle">{t("It sends visitors on to {target}, and that address is what gets blocked.", { target: result.redirects_to })}</p>}
      {result.safe_version && <p className="subtle">{result.safe_version === "youtube" ? t("It opens in YouTube Restricted Mode.") : t("It opens with safe search on.")}</p>}
      {result.explanation && <p className="subtle">{translateBackend(result.explanation)}</p>}
      {result.blocked && !result.overridable && !result.explanation && <p className="subtle">{t("This block can't be overridden with an allow rule.")}</p>}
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
      {autoCheck && deviceId == null && checkFor !== "" && <button type="button" className="link-button website-back" disabled={busy} onClick={() => pickDevice("")}>{t("Back to all devices")}</button>}
    </div>}
    {result && !allowed && <DecisionSteps result={result} here={here} simulated={simulated} onNavigate={onNavigate} />}
  </article>;
}

function verdict(result, device, { ruled, closed, openOn }) {
  if (result.blocked && openOn.length) return t("would be blocked, but not on every device");
  if (result.blocked) return device ? t("would be blocked on {device}", { device }) : t("would be blocked");
  if (ruled.length) return t("is blocked on some devices");
  if (closed.length) return t("is closed on some devices right now");
  return device ? t("is not blocked on {device}", { device }) : t("is not blocked");
}

function allowedText(by) {
  if (by === "always reachable") return t("This is always reachable, even during a pause or bedtime. Home Radar does not write visits down, but the browser's own history can still show them.");
  if (by === "connection test") return t("Phones use this name to test your Wi-Fi. It keeps working during a pause or bedtime, so that the phone doesn't take your Wi-Fi for broken and switch to mobile data. Everything else stays closed.");
  return by === "device allowlist" ? t("It is on this device's always-allowed list.") : t("It is on your always-allowed list.");
}

// Where a choice can be changed, for a block that is somebody's choice.
function changeHint(result, here) {
  const scope = result.decided_by?.scope;
  if (scope === "home") return here ? t("You can change this under “What to block”, further down on this page.") : t("You can change this under \"What to block\" on the Protection page.");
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

// Protection is off: what would happen with it.
function onceItIsOn(result, device, { elsewhere, openOn }) {
  if (result.blocked && openOn.length) return t("Once it is on, this site would be blocked, but not on every device.");
  if (result.blocked) return device ? t("Once it is on, this site would be blocked on {device}.", { device }) : t("Once it is on, this site would be blocked.");
  if (elsewhere.length) return t("Once it is on, this site would be blocked on some devices.");
  return device ? t("Once it is on, this site would open on {device}.", { device }) : t("Once it is on, this site would open.");
}

function nothingBlocksIt(result, wasBlocked) {
  // An answer about the home that does not say which devices were looked at promises less.
  if (result.device_id == null && !result.blocked_on) return t("No household rule blocks it. One device may still have its own rule, a bedtime or a pause. Choose the device to be sure.");
  if (wasBlocked) return t("It was blocked earlier, but nothing in Home Radar blocks it now.");
  return t("Nothing in Home Radar stops it right now. If it still won't open, the problem is probably the website itself or your internet connection.");
}

// A small "Allow" button used beside blocked domains; expands the same check-and-allow flow.
export function AllowButton({ domain, deviceId = null, devices, onNavigate, simulated = false }) {
  const [open, setOpen] = useState(false);
  if (open) return <div className="allow-inline"><WebsiteCheck compact autoCheck wasBlocked initialDomain={domain} deviceId={deviceId} devices={devices} onNavigate={onNavigate} simulated={simulated} /><button type="button" className="link-button" onClick={() => setOpen(false)}>{t("Close")}</button></div>;
  return <button type="button" className="small-button" onClick={() => setOpen(true)} aria-label={t("Allow {domain}", { domain })}>{t("Allow")}</button>;
}
