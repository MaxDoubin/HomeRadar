import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { DeviceIcon, Icon } from "../icons";
import { deviceName, deviceSubtitle, hasCustomName } from "../insights";
import { translateBackend } from "../lib/backendText";
import { blockedText } from "../lib/dnsApi";
import { t } from "../lib/i18n";
import { identificationLabel, signedPoints, stateLabel, trustFactors, trustScore, trustStatus } from "../lib/status";
import { timeAgo } from "../lib/time";
import { DeviceBedtime } from "../components/DeviceBedtime";
import { DevicePrivacy } from "../components/DevicePrivacy";
import { DeviceVulnerabilities } from "../components/DeviceVulnerabilities";
import { HabitProfile } from "../components/HabitProfile";
import { Modal } from "../components/Modal";
import { Slot } from "../components/Slot";
import { TrustBand } from "../components/TrustBand";
import { DeviceCategories } from "../components/DeviceCategories";
import { DeviceProtection } from "../components/DeviceProtection";

// Loads one per-device resource. The drawer body is keyed by device id, so state never
// carries over between devices; the cancelled flag drops a response that lands after
// the drawer has moved on or closed.
function useDeviceResource(deviceId, suffix, transform = (value) => value) {
  const [state, setState] = useState({ value: null, status: "loading" });
  useEffect(() => {
    let cancelled = false;
    setState({ value: null, status: "loading" });
    api(`/devices/${deviceId}/${suffix}`)
      .then((result) => { if (!cancelled) setState({ value: transform(result), status: "ready" }); })
      .catch(() => { if (!cancelled) setState({ value: null, status: "error" }); });
    return () => { cancelled = true; };
  }, [deviceId, suffix]);
  const setValue = (value) => setState({ value, status: "ready" });
  return [state.value, state.status, setValue];
}

function Group({ id, title, children }) {
  return <section className="drawer-group" aria-labelledby={`drawer-${id}`}><h3 className="drawer-group-title" id={`drawer-${id}`}>{title}</h3>{children}</section>;
}

// "Why this trust score": the stored breakdown, starting point first, then the total, so
// the numbers add up. `device.trust` holds exactly what the backend stored for the score.
export function TrustBreakdown({ device, reasons = [], loading }) {
  const factors = trustFactors(device);
  const score = trustScore(device);
  if (!factors) {
    // Older payloads only carry plain reasons.
    if (!reasons.length) return <p className="subtle">{loading ? t("Calculating…") : t("No notable signals yet.")}</p>;
    return <ul className="reasons">{reasons.map((reason) => <li key={reason}>{translateBackend(reason)}</li>)}</ul>;
  }
  const sum = factors.reduce((total, factor) => total + factor.points, 0);
  const total = score ?? Math.max(0, Math.min(100, sum));
  const clean = factors.every((factor) => factor.kind === "base");
  const action = trustStatus(device) === "unreviewed" ? (device.trust?.status_action || "Review this device and tap Trust if it is yours") : "";
  return <>
    <ul className="trust-breakdown">
      {factors.map((factor) => <li key={factor.label} className={`trust-factor ${factor.kind}`}>
        <span className="trust-line"><span>{translateBackend(factor.label)}</span><b>{factor.kind === "base" ? factor.points : signedPoints(factor.points)}</b></span>
        {factor.detail && <small>{translateBackend(factor.detail)}</small>}
        {factor.kind !== "base" && factor.action && <small className="trust-action"><b>{t("What to do:")}</b> {translateBackend(factor.action)}</small>}
      </li>)}
      {clean && <li className="trust-factor"><span className="trust-line"><span>{t("No problems seen, so nothing was taken off")}</span><b>0</b></span></li>}
      {sum !== total && <li className="trust-factor"><small>{t("Scores stay between 0 and 100")}</small></li>}
      <li className="trust-total"><span className="trust-line"><span>{t("Trust score")}</span><b>{t("{score} / 100", { score: total })}</b></span></li>
    </ul>
    {action && <p className="subtle small-note">{t("The score only counts problems Home Radar has seen. It can't tell whose device this is.")} {translateBackend(action)}.</p>}
  </>;
}

const MAX_DEVICE_NAME = 40; // the backend's limit for a family-chosen name

// Lets the family give a device a name they recognize. Saving an empty name goes back to
// the automatic one.
function RenameDevice({ device, onUpdate }) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const input = useRef(null);
  const opener = useRef(null);
  const wasEditing = useRef(false);
  useEffect(() => {
    if (editing) { input.current?.focus(); input.current?.select(); }
    else if (wasEditing.current) opener.current?.focus();
    wasEditing.current = editing;
  }, [editing]);
  const open = () => { setName(hasCustomName(device) ? device.custom_name : deviceName(device)); setError(""); setSaved(""); setEditing(true); };
  const save = async (next) => {
    setSaving(true);
    setError("");
    try {
      const updated = await api(`/devices/${device.id}/name`, { method: "PATCH", body: JSON.stringify({ name: next.trim() || null }) });
      onUpdate(updated);
      setSaved(next.trim() ? t("Name saved.") : t("Back to the automatic name."));
      setEditing(false);
    } catch (err) {
      setError(err?.status === 422 ? t("That name can't be used. Keep it under {max} characters.", { max: MAX_DEVICE_NAME }) : t("Couldn't save the name. Try again."));
    } finally {
      setSaving(false);
    }
  };
  if (!editing) {
    return <p className="rename-row"><button type="button" className="link-button" ref={opener} onClick={open}>{t("Rename")}</button><span className="good-text" role="status">{saved}</span></p>;
  }
  // Escape closes just this form, not the whole drawer.
  const onKeyDown = (event) => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); setEditing(false); } };
  return <form className="rename-form" onSubmit={(event) => { event.preventDefault(); save(name); }} onKeyDown={onKeyDown}>
    <label className="field"><span>{t("Device name")}</span>
      <input ref={input} value={name} maxLength={MAX_DEVICE_NAME} onChange={(event) => setName(event.target.value)} aria-describedby="rename-hint" autoComplete="off" /></label>
    <p className="subtle small-note" id="rename-hint">{t("Pick a name your family will recognize, like “Dad's phone”.")}</p>
    {error && <p className="inline-error" role="alert">{error}</p>}
    <div className="rename-actions">
      <button type="submit" className="primary" disabled={saving}>{saving ? t("Saving…") : t("Save name")}</button>
      {hasCustomName(device) && <button type="button" disabled={saving} onClick={() => save("")}>{t("Use the automatic name")}</button>}
      <button type="button" disabled={saving} onClick={() => setEditing(false)}>{t("Cancel")}</button>
    </div>
  </form>;
}

// Removes a device that is gone for good, after a second tap.
function ForgetDevice({ device, onForget }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const keep = useRef(null);
  const open = useRef(null);
  const wasAsking = useRef(false);
  // Each button gives way to the other, and focus goes along.
  useEffect(() => {
    if (asking) keep.current?.focus();
    else if (wasAsking.current) open.current?.focus();
    wasAsking.current = asking;
  }, [asking]);
  const forget = async () => {
    setBusy(true);
    setError("");
    try {
      await api(`/devices/${device.id}`, { method: "DELETE" });
      onForget(device);
    } catch {
      setError(t("Couldn't remove this device. Try again."));
      setBusy(false);
    }
  };
  return <section className="forget-device">
    {!asking && <button type="button" ref={open} className="link-button" onClick={() => setAsking(true)}>{t("Forget this device")}</button>}
    {asking && <div role="group" aria-label={t("Forget this device")}>
      <p>{t("Its name, rules, block and history are removed. If it connects again, it shows up as a new device.")}</p>
      <div className="rename-actions">
        <button type="button" className="danger-button" onClick={forget} disabled={busy}>{busy ? t("Removing…") : t("Forget it")}</button>
        <button type="button" ref={keep} onClick={() => setAsking(false)} disabled={busy}>{t("Keep it")}</button>
      </div>
    </div>}
    {error && <p className="inline-error" role="alert">{error}</p>}
  </section>;
}

function DrawerBody({ device, devices, onClose, onUpdate, onForget, onNavigate }) {
  const [trust, trustStatus] = useDeviceResource(device.id, "trust");
  const [traffic, trafficStatus] = useDeviceResource(device.id, "traffic?limit=30");
  const [findings, findingsStatus] = useDeviceResource(device.id, "findings");
  const [habits] = useDeviceResource(device.id, "habits", (result) => (result?.status ? result : null));
  const [policy, policyStatus, setPolicy] = useDeviceResource(device.id, "policy");
  const [saved, setSaved] = useState("");
  const [policyError, setPolicyError] = useState("");
  const [decision, setDecision] = useState({ message: "", error: false });
  const state = stateLabel(device);
  // The trust details are re-scored when the drawer opens, so they can be newer than the list's copy.
  const scored = trust?.trust ? { ...device, trust: trust.trust, trust_score: trust.trust.score } : device;
  const changeState = async (next, message) => {
    setDecision({ message: "", error: false });
    try {
      const updated = await api(`/devices/${device.id}/authorization`, { method: "PATCH", body: JSON.stringify({ state: next }) });
      onUpdate(updated);
      setDecision({ message: next === 2 ? blockedText(updated, message) : message, error: false });
    } catch (err) {
      setDecision({ message: err?.message || t("Couldn't update this device. Try again."), error: true });
    }
  };
  const savePolicy = async () => {
    setPolicyError("");
    try {
      setPolicy(await api(`/devices/${device.id}/policy`, { method: "PUT", body: JSON.stringify(policy) }));
      setSaved(t("Saved"));
    } catch (err) {
      setSaved("");
      setPolicyError(err.message || t("Couldn't save. Try again."));
    }
  };
  // What features add to the end of a group (slots/README.md).
  const added = (group) => <Slot name="drawer" only={(entry) => entry.group === group} device={device} onNavigate={onNavigate && ((...to) => { onClose(); onNavigate(...to); })} />;
  const loadError = (message) => <p className="subtle">{message}</p>;
  return <>
    <header className="drawer-top">
      <div className="drawer-head">
        <span className={`device-avatar large ${state.key}`}><DeviceIcon type={device.device_type} /></span>
        <div><h2 id="device-drawer-title" tabIndex={-1} data-modal-initial>{deviceName(device)}</h2><p className="subtle">{deviceSubtitle(device)}{device.model && device.model !== deviceName(device) ? ` ${device.model}` : ""}</p></div>
        <button className="close" onClick={onClose} aria-label={t("Close")}><Icon name="close" /></button>
      </div>
      <div className="drawer-summary">
        <span className={`status ${state.key}`}>{t(state.label)}</span>
        <TrustBand device={scored} className="drawer-trust" />
      </div>
      <RenameDevice device={device} onUpdate={onUpdate} />
    </header>

    <section className="drawer-decision" aria-label={t("Decide about this device")}>
      <div className="drawer-actions">
        <button className="primary" onClick={() => changeState(1, t("Marked as trusted."))}>{t("Trust this device")}</button>
        <button className="danger-button" onClick={() => changeState(2, t("This device is blocked."))}>{t("Block this device")}</button>
        <button onClick={() => changeState(0, t("Decision reset. This device needs review again."))}>{t("Reset decision")}</button>
      </div>
      <p className="subtle small-note">{t("Trust it if it's yours. Block it to stop websites and most apps on it, as long as it uses Home Radar. Reset puts it back on your review list.")}</p>
      <p className={decision.error ? "inline-error" : "good-text"} role="status">{decision.message}</p>
    </section>

    <Group id="overview" title={t("Overview")}>
      <dl className="facts">
        <div><dt>{t("Status")}</dt><dd><span className={`status ${state.key}`}>{t(state.label)}</span></dd></div>
        <div><dt>{t("Trust score")}</dt><dd><TrustBand device={scored} /></dd></div>
        <div><dt>{t("Identification")}</dt><dd>{identificationLabel(scored)}</dd></div>
        <div><dt>{t("First seen")}</dt><dd>{timeAgo(device.first_seen)}</dd></div>
      </dl>
      <details className="tech-details">
        <summary>{t("Technical details")}</summary>
        <dl className="facts">
          <div><dt>{t("IP address")}</dt>{device.ip ? <dd className="mono">{device.ip}</dd> : <dd>{t("Not known right now. Another device has its old address.")}</dd>}</div>
          <div><dt>{t("Hardware address")}</dt><dd className="mono">{device.mac}</dd></div>
        </dl>
      </details>
      <h4>{t("Why this trust score")}</h4>
      {trustStatus === "error" && !trustFactors(scored) ? loadError(t("Couldn't load the trust details right now."))
        : <TrustBreakdown device={scored} reasons={trust?.reasons} loading={trustStatus === "loading"} />}
      {added("overview")}
    </Group>

    <Group id="activity" title={t("Activity & habits")}>
      {habits && <div className="habits"><h4>{t("Learned habits")}</h4>
        {habits.status === "ready"
          ? <><HabitProfile hours={habits.typical_active_hours} /><p className="subtle">{translateBackend(habits.last_explanation, device) || t("Home Radar knows when this device is usually active and tells you when an hour looks very different.")}</p></>
          : <p className="subtle">{t("Still learning: {samples} of {needed} hours observed. Home Radar learns each device's normal routine before judging it.", { samples: habits.samples ?? 0, needed: habits.samples_needed ?? 48 })}</p>}
      </div>}
      <h4>{t("Recent websites")}</h4>
      {trafficStatus === "loading" && <p className="subtle">{t("Loading…")}</p>}
      {trafficStatus === "error" && loadError(t("Couldn't load recent websites right now."))}
      {trafficStatus === "ready" && <>
        {(traffic || []).slice(0, 8).map((item) => <p className="traffic-line" key={item.id}>{item.block_category === "not_kept" ? <span className="subtle">{t("Website not kept")}</span> : <span className="mono">{item.domain || item.dest_ip}</span>}<b className={item.was_blocked ? "danger-text" : "subtle"}>{item.was_blocked ? t("Blocked") : t("Allowed")}</b></p>)}
        {!traffic?.length && <p className="subtle">{t("No activity recorded yet.")}</p>}
      </>}
      {added("activity")}
    </Group>

    <Group id="rules" title={t("Rules & bedtime")}>
      {policyStatus === "loading" && <p className="subtle">{t("Loading rules…")}</p>}
      {policyStatus === "error" && loadError(t("Couldn't load this device's rules right now."))}
      {policy && <>
        <DeviceBedtime device={device} policy={policy} onPolicySaved={setPolicy} /><DeviceCategories deviceId={device.id} onSetUp={onNavigate && (() => { onClose(); onNavigate("Protection"); })} /><DeviceProtection deviceId={device.id} />
        <section><h4>{t("Internet access")}</h4>
          <label className="toggle-row"><span><b>{t("Allow internet")}</b><small>{t("Turn off to pause this device's internet lookups.")}</small></span><input type="checkbox" checked={policy.internet_enabled} onChange={(e) => setPolicy({ ...policy, internet_enabled: e.target.checked })} /></label>
          <label className="field"><span>{t("Blocked websites, separated by commas")}</span><input value={(policy.blocked_domains || []).join(", ")} onChange={(e) => setPolicy({ ...policy, blocked_domains: e.target.value.split(",").map((v) => v.trim()).filter(Boolean) })} placeholder={t("example.com, social.example")} aria-describedby={policyError ? "policy-error" : undefined} /></label>
          {policyError && <p className="inline-error" id="policy-error" role="alert">{policyError}</p>}
          <div className="row-end"><span className="good-text">{saved}</span><button onClick={savePolicy}>{t("Save")}</button></div>
        </section>
      </>}
      {added("rules")}
    </Group>

    <Group id="security" title={t("Security checks")}>
      <DeviceVulnerabilities deviceId={device.id} />
      <section><h4>{t("Exposure check")}</h4>
        {findingsStatus === "loading" && <p className="subtle">{t("Checking…")}</p>}
        {findingsStatus === "error" && loadError(t("Couldn't load the exposure check right now."))}
        {findingsStatus === "ready" && <>
          {(findings || []).map((finding) => <div className={`finding ${finding.severity}`} key={finding.id}><b>{translateBackend(finding.title, devices)}</b><p>{translateBackend(finding.description, devices)}</p><small>{translateBackend(finding.recommendation)}</small></div>)}
          {!findings?.length && <p className="subtle">{t("Nothing risky found on this device.")}</p>}
        </>}
      </section>
      {added("security")}
    </Group>

    <Group id="privacy" title={t("Privacy")}>
      <DevicePrivacy deviceId={device.id} />
      {added("privacy")}
    </Group>
    {onForget && <ForgetDevice device={device} onForget={onForget} />}
  </>;
}

// `devices`: everything on the network, because a finding on the router can name another device.
export function DeviceDrawer({ device, devices, onClose, onUpdate, onForget, onNavigate }) {
  if (!device) return null;
  // The modal stays mounted while the device changes; only the body is keyed by device.
  return <Modal className="drawer" backdropClassName="drawer-backdrop" labelledBy="device-drawer-title" onClose={onClose} closeOnBackdrop>
    <DrawerBody key={device.id} device={device} devices={devices} onClose={onClose} onUpdate={onUpdate} onForget={onForget} onNavigate={onNavigate} />
  </Modal>;
}
