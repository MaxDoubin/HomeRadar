import React, { useEffect, useState } from "react";
import { api } from "../api";
import { DeviceIcon, Icon } from "../icons";
import { deviceName, deviceTypeLabel } from "../insights";
import { t } from "../lib/i18n";
import { signedPoints, stateLabel, trustFactors, trustScore, TRUST_BASELINE } from "../lib/status";
import { timeAgo } from "../lib/time";
import { DeviceBedtime } from "../components/DeviceBedtime";
import { DevicePrivacy } from "../components/DevicePrivacy";
import { DeviceVulnerabilities } from "../components/DeviceVulnerabilities";
import { HabitProfile } from "../components/HabitProfile";
import { Modal } from "../components/Modal";
import { TrustBand } from "../components/TrustBand";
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

// "Why this trust score": the starting point, each factor, then the total, so the numbers add up.
// Uses the factors sent with the device when present, then the fetched ones, else the plain reasons.
export function TrustBreakdown({ device, trust, loading }) {
  const factors = trustFactors(device.trust) || trustFactors(trust);
  const reasons = factors ? [] : (device.trust?.reasons || trust?.reasons || []);
  if (!factors && !reasons.length && loading) return <p className="subtle">{t("Calculating…")}</p>;
  const explained = device.trust?.factors ? device.trust : trust;
  const fromFactors = factors ? TRUST_BASELINE + factors.reduce((sum, f) => sum + f.points, 0) : null;
  const reported = Number.isFinite(Number(explained?.score)) ? Number(explained.score) : trustScore(device);
  const total = reported ?? fromFactors;
  const capped = fromFactors !== null && total !== null && fromFactors !== total;
  return <ul className="reasons trust-breakdown">
    <li className="trust-start"><span>{t("Starting point")}</span><b>{TRUST_BASELINE}</b></li>
    {factors && factors.map((f) => <li key={f.label}><span>{f.label}</span><b>{signedPoints(f.points)}</b></li>)}
    {reasons.map((reason) => <li key={reason}><span>{reason}</span></li>)}
    {!factors && !reasons.length && <li className="subtle"><span>{t("No notable signals yet.")}</span></li>}
    {capped && <li className="subtle"><span>{t("Scores stay between 0 and 100")}</span></li>}
    {total !== null && <li className="trust-total"><span>{t("Trust score")}</span><b>{t("{score} / 100", { score: total })}</b></li>}
  </ul>;
}

function DrawerBody({ device, onClose, onUpdate }) {
  const [trust, trustStatus] = useDeviceResource(device.id, "trust");
  const [traffic, trafficStatus] = useDeviceResource(device.id, "traffic?limit=30");
  const [findings, findingsStatus] = useDeviceResource(device.id, "findings");
  const [habits] = useDeviceResource(device.id, "habits", (result) => (result?.status ? result : null));
  const [policy, policyStatus, setPolicy] = useDeviceResource(device.id, "policy");
  const [saved, setSaved] = useState("");
  const [policyError, setPolicyError] = useState("");
  const [decision, setDecision] = useState({ message: "", error: false });
  const state = stateLabel(device);
  const changeState = async (next, message) => {
    setDecision({ message: "", error: false });
    try {
      const updated = await api(`/devices/${device.id}/authorization`, { method: "PATCH", body: JSON.stringify({ state: next }) });
      onUpdate(updated);
      setDecision({ message, error: false });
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
  const loadError = (message) => <p className="subtle">{message}</p>;
  return <>
    <header className="drawer-top">
      <div className="drawer-head">
        <span className={`device-avatar large ${state.key}`}><DeviceIcon type={device.device_type} /></span>
        <div><h2 id="device-drawer-title" tabIndex={-1} data-modal-initial>{deviceName(device)}</h2><p className="subtle">{deviceTypeLabel(device.device_type)} · {device.vendor || t("Unknown maker")}{device.model ? ` ${device.model}` : ""}</p></div>
        <button className="close" onClick={onClose} aria-label={t("Close")}><Icon name="close" /></button>
      </div>
      <div className="drawer-summary">
        <span className={`status ${state.key}`}>{t(state.label)}</span>
        <TrustBand device={device} className="drawer-trust" />
      </div>
    </header>

    <section className="drawer-decision" aria-label={t("Decide about this device")}>
      <div className="drawer-actions">
        <button className="primary" onClick={() => changeState(1, t("Marked as trusted."))}>{t("Trust this device")}</button>
        <button className="danger-button" onClick={() => changeState(2, t("This device is blocked."))}>{t("Block this device")}</button>
        <button onClick={() => changeState(0, t("Decision reset. This device needs review again."))}>{t("Reset decision")}</button>
      </div>
      <p className="subtle small-note">{t("Trust it if it's yours. Block it to cut it off from the internet. Reset puts it back on your review list.")}</p>
      <p className={decision.error ? "inline-error" : "good-text"} role="status">{decision.message}</p>
    </section>

    <Group id="overview" title={t("Overview")}>
      <dl className="facts">
        <div><dt>{t("Status")}</dt><dd><span className={`status ${state.key}`}>{t(state.label)}</span></dd></div>
        <div><dt>{t("Trust score")}</dt><dd><TrustBand device={device} /></dd></div>
        <div><dt>{t("Identification")}</dt><dd>{t("{percent}% confident", { percent: Math.round((device.fingerprint_confidence || 0) * 100) })}</dd></div>
        <div><dt>{t("First seen")}</dt><dd>{timeAgo(device.first_seen)}</dd></div>
      </dl>
      <details className="tech-details">
        <summary>{t("Technical details")}</summary>
        <dl className="facts">
          <div><dt>{t("IP address")}</dt><dd className="mono">{device.ip}</dd></div>
          <div><dt>{t("Hardware address")}</dt><dd className="mono">{device.mac}</dd></div>
        </dl>
      </details>
      <h4>{t("Why this trust score")}</h4>
      {trustStatus === "error" ? loadError(t("Couldn't load the trust details right now."))
        : <TrustBreakdown device={device} trust={trust} loading={trustStatus === "loading"} />}
    </Group>

    <Group id="activity" title={t("Activity & habits")}>
      {habits && <div className="habits"><h4>{t("Learned habits")}</h4>
        {habits.status === "ready"
          ? <><HabitProfile hours={habits.typical_active_hours} /><p className="subtle">{habits.last_explanation || t("Home Radar knows when this device is usually active and will flag anything unusual.")}</p></>
          : <p className="subtle">{t("Still learning: {samples} of {needed} hours observed. Home Radar learns each device's normal routine before judging it.", { samples: habits.samples ?? 0, needed: habits.samples_needed ?? 48 })}</p>}
      </div>}
      <h4>{t("Recent websites")}</h4>
      {trafficStatus === "loading" && <p className="subtle">{t("Loading…")}</p>}
      {trafficStatus === "error" && loadError(t("Couldn't load recent websites right now."))}
      {trafficStatus === "ready" && <>
        {(traffic || []).slice(0, 8).map((item) => <p className="traffic-line" key={item.id}><span className="mono">{item.domain || item.dest_ip}</span><b className={item.was_blocked ? "danger-text" : "subtle"}>{item.was_blocked ? t("Blocked") : t("Allowed")}</b></p>)}
        {!traffic?.length && <p className="subtle">{t("No activity recorded yet.")}</p>}
      </>}
    </Group>

    <Group id="rules" title={t("Rules & bedtime")}>
      {policyStatus === "loading" && <p className="subtle">{t("Loading rules…")}</p>}
      {policyStatus === "error" && loadError(t("Couldn't load this device's rules right now."))}
      {policy && <>
        <DeviceBedtime device={device} policy={policy} onPolicySaved={setPolicy} /><DeviceProtection deviceId={device.id} />
        <section><h4>{t("Internet access")}</h4>
          <label className="toggle-row"><span><b>{t("Allow internet")}</b><small>{t("Turn off to pause this device's internet lookups.")}</small></span><input type="checkbox" checked={policy.internet_enabled} onChange={(e) => setPolicy({ ...policy, internet_enabled: e.target.checked })} /></label>
          <label className="field"><span>{t("Blocked websites, separated by commas")}</span><input value={(policy.blocked_domains || []).join(", ")} onChange={(e) => setPolicy({ ...policy, blocked_domains: e.target.value.split(",").map((v) => v.trim()).filter(Boolean) })} placeholder={t("example.com, social.example")} /></label>
          {policyError && <p className="inline-error">{policyError}</p>}
          <div className="row-end"><span className="good-text">{saved}</span><button onClick={savePolicy}>{t("Save")}</button></div>
        </section>
      </>}
    </Group>

    <Group id="security" title={t("Security checks")}>
      <DeviceVulnerabilities deviceId={device.id} />
      <section><h4>{t("Exposure check")}</h4>
        {findingsStatus === "loading" && <p className="subtle">{t("Checking…")}</p>}
        {findingsStatus === "error" && loadError(t("Couldn't load the exposure check right now."))}
        {findingsStatus === "ready" && <>
          {(findings || []).map((finding) => <div className={`finding ${finding.severity}`} key={finding.id}><b>{finding.title}</b><p>{finding.description}</p><small>{finding.recommendation}</small></div>)}
          {!findings?.length && <p className="subtle">{t("Nothing risky found on this device.")}</p>}
        </>}
      </section>
    </Group>

    <Group id="privacy" title={t("Privacy")}>
      <DevicePrivacy deviceId={device.id} />
    </Group>
  </>;
}

export function DeviceDrawer({ device, onClose, onUpdate }) {
  if (!device) return null;
  // The modal stays mounted while the device changes; only the body is keyed by device.
  return <Modal as="aside" className="drawer" backdropClassName="drawer-backdrop" labelledBy="device-drawer-title" onClose={onClose} closeOnBackdrop>
    <DrawerBody key={device.id} device={device} onClose={onClose} onUpdate={onUpdate} />
  </Modal>;
}
