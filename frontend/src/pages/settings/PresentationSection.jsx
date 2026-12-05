import React, { useState } from "react";
import { api } from "../../api";
import { Icon } from "../../icons";
import { formatClock, plural } from "../../insights";
import { Notice } from "../../components/Notice";
import { SettingsGroup } from "./SettingsGroup";

export function PresentationSection({ onRefreshDashboard, onPlayDemoStory, demoStory }) {
  const [demoBusy, setDemoBusy] = useState("");
  const [demoMsg, setDemoMsg] = useState("");
  const loadHouseholdActivity = async () => {
    setDemoBusy("household");
    setDemoMsg("");
    try {
      const result = await api("/demo/household-activity", { method: "POST" });
      const bedtimeDevice = (result?.devices || []).find((item) => item.device_id === result?.bedtime?.device_id);
      const parts = [
        plural(result?.devices?.length || 0, "device"),
        `${Number(result?.dns_queries || 0).toLocaleString()} website lookups`,
      ];
      if (bedtimeDevice) parts.push(`a ${formatClock(result.bedtime.block_start)} bedtime for ${bedtimeDevice.name}`);
      setDemoMsg(`Added simulated activity: ${parts.join(", ")}. Everything added is labeled as simulated.`);
      await onRefreshDashboard?.();
    } catch (err) {
      setDemoMsg(
        err.status === 404
          ? "Demo mode isn't enabled on this appliance. Set HOMERADAR_DEMO_MODE=true to turn it on."
          : `Error: ${err.message}`,
      );
    } finally {
      setDemoBusy("");
    }
  };
  const simulateAttack = async (kind) => {
    setDemoBusy(kind);
    setDemoMsg("");
    try {
      await api("/demo/simulate-attack", { method: "POST", body: JSON.stringify({ kind }) });
      setDemoMsg("Alert triggered. Check Home or Alerts.");
      await onRefreshDashboard?.();
    } catch (err) {
      setDemoMsg(
        err.status === 404
          ? "Demo mode isn't enabled on this appliance. Set HOMERADAR_DEMO_MODE=true to turn it on."
          : `Error: ${err.message}`,
      );
    } finally {
      setDemoBusy("");
    }
  };
  return <SettingsGroup id="presentation" title="Presentation mode" intro="For showing Home Radar to others. These buttons add clearly labeled pretend activity, never real attacks.">
    <div className="panel">
      <div className="setting-row stacked">
        <div><b>Demo scenarios</b><p className="subtle">Show how Home Radar reacts without real attack traffic. Every simulated event is labeled as simulated.</p></div>
        <div className="demo-actions">
          <button className="primary" onClick={() => onPlayDemoStory?.()} disabled={!!demoBusy || demoStory.running}><Icon name="play" />{demoStory.running ? "Demo story playing…" : "Play demo story"}</button>
          <button onClick={() => simulateAttack("deauth")} disabled={!!demoBusy}>{demoBusy === "deauth" ? "Triggering…" : "Simulate Wi-Fi deauth attack"}</button>
          <button onClick={() => simulateAttack("malicious_dns")} disabled={!!demoBusy}>{demoBusy === "malicious_dns" ? "Triggering…" : "Simulate malicious connection"}</button>
          <button onClick={loadHouseholdActivity} disabled={!!demoBusy}>{demoBusy === "household" ? "Loading…" : "Load sample household activity"}</button>
        </div>
        <p className="subtle small-note">The demo story opens Live view: a new device joins, then it contacts a malware server, then a Wi-Fi attack starts. Sample household activity fills the Privacy page, bedtimes, and security checks with labeled simulated data.</p>
        {demoMsg && <Notice tone={demoMsg.startsWith("Error") || demoMsg.startsWith("Demo mode") ? "warn" : "good"} text={demoMsg} />}
        {demoStory.message && <Notice tone="warn" text={demoStory.message} />}
      </div>
    </div>
  </SettingsGroup>;
}
