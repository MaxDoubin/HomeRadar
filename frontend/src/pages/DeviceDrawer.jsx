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

export function DeviceDrawer({ device, onClose, onUpdate }) {
  const [trust, setTrust] = useState(null);
  const [traffic, setTraffic] = useState([]);
  const [policy, setPolicy] = useState(null);
  const [findings, setFindings] = useState([]);
  const [saved, setSaved] = useState("");
  const [policyError, setPolicyError] = useState("");
  const [habits, setHabits] = useState(null);
  useEffect(() => {
    if (!device) return;
    setSaved("");
    setPolicyError("");
    setHabits(null);
    api(`/devices/${device.id}/habits`).then((result) => setHabits(result?.status ? result : null)).catch(() => setHabits(null));
    api(`/devices/${device.id}/trust`).then(setTrust).catch(() => {});
    api(`/devices/${device.id}/traffic?limit=30`).then(setTraffic).catch(() => {});
    api(`/devices/${device.id}/policy`).then(setPolicy).catch(() => {});
    api(`/devices/${device.id}/findings`).then(setFindings).catch(() => {});
  }, [device]);
  if (!device) return null;
  const state = stateLabel(device);
  const changeState = async (next) => {
    const updated = await api(`/devices/${device.id}/authorization`, { method: "PATCH", body: JSON.stringify({ state: next }) });
    onUpdate(updated);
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
  return <div className="drawer-backdrop" onClick={onClose}><aside className="drawer" role="dialog" aria-modal="true" aria-label={deviceName(device)} onClick={(e) => e.stopPropagation()}>
    <button className="close" onClick={onClose} aria-label="Close"><Icon name="close" /></button>
    <div className="drawer-head">
      <span className={`device-avatar large ${state.key}`}><DeviceIcon type={device.device_type} /></span>
      <div><h2>{deviceName(device)}</h2><p className="subtle">{deviceTypeLabel(device.device_type)} · {device.vendor || "Unknown maker"}{device.model ? ` ${device.model}` : ""}</p></div>
    </div>
    <dl className="facts">
      <div><dt>Status</dt><dd><span className={`status ${state.key}`}>{state.label}</span></dd></div>
      <div><dt>Trust score</dt><dd className={`${tone(device.trust_score)}-text`}>{device.trust_score} / 100</dd></div>
      <div><dt>IP address</dt><dd className="mono">{device.ip}</dd></div>
      <div><dt>Hardware address</dt><dd className="mono">{device.mac}</dd></div>
      <div><dt>Identification</dt><dd>{Math.round((device.fingerprint_confidence || 0) * 100)}% confident</dd></div>
      <div><dt>First seen</dt><dd>{timeAgo(device.first_seen)}</dd></div>
    </dl>
    <div className="drawer-actions"><button className="primary" onClick={() => changeState(1)}>Authorize</button><button className="danger-button" onClick={() => changeState(2)}>Block</button><button onClick={() => changeState(0)}>Reset</button></div>
    {habits && <section className="habits"><h3>Learned habits</h3>
      {habits.status === "ready"
        ? <><HabitProfile hours={habits.typical_active_hours} /><p className="subtle">{habits.last_explanation || "Home Radar knows when this device is usually active and will flag anything unusual."}</p></>
        : <p className="subtle">Still learning: {habits.samples ?? 0} of {habits.samples_needed ?? 48} hours observed. Home Radar learns each device's normal routine before judging it.</p>}
    </section>}
    <section><h3>Why this trust score</h3>{trust?.reasons?.length ? <ul className="reasons">{trust.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul> : <p className="subtle">{trust ? "No notable signals yet." : "Calculating…"}</p>}</section>
    {policy && <DeviceBedtime device={device} policy={policy} onPolicySaved={setPolicy} />}
    {policy && <section><h3>Internet access</h3>
      <label className="toggle-row"><span><b>Allow internet</b><small>Turn off to pause this device's internet lookups.</small></span><input type="checkbox" checked={policy.internet_enabled} onChange={(e) => setPolicy({ ...policy, internet_enabled: e.target.checked })} /></label>
      <label className="field"><span>Blocked websites, separated by commas</span><input value={(policy.blocked_domains || []).join(", ")} onChange={(e) => setPolicy({ ...policy, blocked_domains: e.target.value.split(",").map((v) => v.trim()).filter(Boolean) })} placeholder="example.com, social.example" /></label>
      {policyError && <p className="inline-error">{policyError}</p>}
      <div className="row-end"><span className="good-text">{saved}</span><button onClick={savePolicy}>Save</button></div>
    </section>}
    <DeviceVulnerabilities deviceId={device.id} />
    <DevicePrivacy deviceId={device.id} />
    <section><h3>Exposure check</h3>{findings.map((finding) => <div className={`finding ${finding.severity}`} key={finding.id}><b>{finding.title}</b><p>{finding.description}</p><small>{finding.recommendation}</small></div>)}{!findings.length && <p className="subtle">Nothing risky found on this device.</p>}</section>
    <section><h3>Recent websites</h3>{traffic.slice(0, 8).map((item) => <p className="traffic-line" key={item.id}><span className="mono">{item.domain || item.dest_ip}</span><b className={item.was_blocked ? "danger-text" : "subtle"}>{item.was_blocked ? "Blocked" : "Allowed"}</b></p>)}{!traffic.length && <p className="subtle">No activity recorded yet.</p>}</section>
  </aside></div>;
}
