import React, { useEffect, useState } from "react";
import { api } from "../api";
import { DeviceIcon, Icon } from "../icons";
import { deviceName, deviceTypeLabel } from "../insights";
import { stateLabel, tone } from "../lib/status";
import { timeAgo } from "../lib/time";
import { DeviceBedtime } from "../components/DeviceBedtime";
import { DevicePrivacy } from "../components/DevicePrivacy";
import { DeviceVulnerabilities } from "../components/DeviceVulnerabilities";
import { HabitProfile } from "../components/HabitProfile";
import { Modal } from "../components/Modal";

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
      setDecision({ message: err?.message || "Couldn't update this device. Try again.", error: true });
    }
  };
  const savePolicy = async () => {
    setPolicyError("");
    try {
      setPolicy(await api(`/devices/${device.id}/policy`, { method: "PUT", body: JSON.stringify(policy) }));
      setSaved("Saved");
    } catch (err) {
      setSaved("");
      setPolicyError(err.message || "Couldn't save. Try again.");
    }
  };
  const loadError = (what) => <p className="subtle">Couldn't load {what} right now.</p>;
  return <>
    <header className="drawer-top">
      <div className="drawer-head">
        <span className={`device-avatar large ${state.key}`}><DeviceIcon type={device.device_type} /></span>
        <div><h2 id="device-drawer-title" tabIndex={-1} data-modal-initial>{deviceName(device)}</h2><p className="subtle">{deviceTypeLabel(device.device_type)} · {device.vendor || "Unknown maker"}{device.model ? ` ${device.model}` : ""}</p></div>
        <button className="close" onClick={onClose} aria-label="Close"><Icon name="close" /></button>
      </div>
      <div className="drawer-summary">
        <span className={`status ${state.key}`}>{state.label}</span>
        <span className={`drawer-trust ${tone(device.trust_score)}-text`}>Trust score {device.trust_score} / 100</span>
      </div>
    </header>

    <section className="drawer-decision" aria-label="Decide about this device">
      <div className="drawer-actions">
        <button className="primary" onClick={() => changeState(1, "Marked as trusted.")}>Trust this device</button>
        <button className="danger-button" onClick={() => changeState(2, "This device is blocked.")}>Block this device</button>
        <button onClick={() => changeState(0, "Decision reset. This device needs review again.")}>Reset decision</button>
      </div>
      <p className="subtle small-note">Trust it if it's yours. Block it to cut it off from the internet. Reset puts it back on your review list.</p>
      <p className={decision.error ? "inline-error" : "good-text"} role="status">{decision.message}</p>
    </section>

    <Group id="overview" title="Overview">
      <dl className="facts">
        <div><dt>Status</dt><dd><span className={`status ${state.key}`}>{state.label}</span></dd></div>
        <div><dt>Trust score</dt><dd className={`${tone(device.trust_score)}-text`}>{device.trust_score} / 100</dd></div>
        <div><dt>Identification</dt><dd>{Math.round((device.fingerprint_confidence || 0) * 100)}% confident</dd></div>
        <div><dt>First seen</dt><dd>{timeAgo(device.first_seen)}</dd></div>
      </dl>
      <details className="tech-details">
        <summary>Technical details</summary>
        <dl className="facts">
          <div><dt>IP address</dt><dd className="mono">{device.ip}</dd></div>
          <div><dt>Hardware address</dt><dd className="mono">{device.mac}</dd></div>
        </dl>
      </details>
      <h4>Why this trust score</h4>
      {trustStatus === "error" ? loadError("the trust details")
        : trust?.reasons?.length ? <ul className="reasons">{trust.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>
          : <p className="subtle">{trustStatus === "loading" ? "Calculating…" : "No notable signals yet."}</p>}
    </Group>

    <Group id="activity" title="Activity & habits">
      {habits && <div className="habits"><h4>Learned habits</h4>
        {habits.status === "ready"
          ? <><HabitProfile hours={habits.typical_active_hours} /><p className="subtle">{habits.last_explanation || "Home Radar knows when this device is usually active and will flag anything unusual."}</p></>
          : <p className="subtle">Still learning: {habits.samples ?? 0} of {habits.samples_needed ?? 48} hours observed. Home Radar learns each device's normal routine before judging it.</p>}
      </div>}
      <h4>Recent websites</h4>
      {trafficStatus === "loading" && <p className="subtle">Loading…</p>}
      {trafficStatus === "error" && loadError("recent websites")}
      {trafficStatus === "ready" && <>
        {(traffic || []).slice(0, 8).map((item) => <p className="traffic-line" key={item.id}><span className="mono">{item.domain || item.dest_ip}</span><b className={item.was_blocked ? "danger-text" : "subtle"}>{item.was_blocked ? "Blocked" : "Allowed"}</b></p>)}
        {!traffic?.length && <p className="subtle">No activity recorded yet.</p>}
      </>}
    </Group>

    <Group id="rules" title="Rules & bedtime">
      {policyStatus === "loading" && <p className="subtle">Loading rules…</p>}
      {policyStatus === "error" && loadError("this device's rules")}
      {policy && <>
        <DeviceBedtime device={device} policy={policy} onPolicySaved={setPolicy} />
        <section><h4>Internet access</h4>
          <label className="toggle-row"><span><b>Allow internet</b><small>Turn off to pause this device's internet lookups.</small></span><input type="checkbox" checked={policy.internet_enabled} onChange={(e) => setPolicy({ ...policy, internet_enabled: e.target.checked })} /></label>
          <label className="field"><span>Blocked websites, separated by commas</span><input value={(policy.blocked_domains || []).join(", ")} onChange={(e) => setPolicy({ ...policy, blocked_domains: e.target.value.split(",").map((v) => v.trim()).filter(Boolean) })} placeholder="example.com, social.example" /></label>
          {policyError && <p className="inline-error">{policyError}</p>}
          <div className="row-end"><span className="good-text">{saved}</span><button onClick={savePolicy}>Save</button></div>
        </section>
      </>}
    </Group>

    <Group id="security" title="Security checks">
      <DeviceVulnerabilities deviceId={device.id} />
      <section><h4>Exposure check</h4>
        {findingsStatus === "loading" && <p className="subtle">Checking…</p>}
        {findingsStatus === "error" && loadError("the exposure check")}
        {findingsStatus === "ready" && <>
          {(findings || []).map((finding) => <div className={`finding ${finding.severity}`} key={finding.id}><b>{finding.title}</b><p>{finding.description}</p><small>{finding.recommendation}</small></div>)}
          {!findings?.length && <p className="subtle">Nothing risky found on this device.</p>}
        </>}
      </section>
    </Group>

    <Group id="privacy" title="Privacy">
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
