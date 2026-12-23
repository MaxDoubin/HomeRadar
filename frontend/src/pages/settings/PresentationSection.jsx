import React, { useState } from "react";
import { api } from "../../api";
import { Icon } from "../../icons";
import { formatClock } from "../../insights";
import { t } from "../../lib/i18n";
import { Notice } from "../../components/Notice";
import { SettingsGroup } from "./SettingsGroup";

export function PresentationSection({ onRefreshDashboard, onPlayDemoStory, demoStory }) {
  const [demoBusy, setDemoBusy] = useState("");
  const [demoMsg, setDemoMsg] = useState("");
  const [demoTone, setDemoTone] = useState("good");
  const say = (tone, text) => { setDemoTone(tone); setDemoMsg(text); };
  const demoError = (err) => say("warn", err.status === 404
    ? t("Demo mode isn't enabled on this appliance. Set HOMERADAR_DEMO_MODE=true to turn it on.")
    : t("Error: {message}", { message: err.message }));
  const loadHouseholdActivity = async () => {
    setDemoBusy("household");
    setDemoMsg("");
    try {
      const result = await api("/demo/household-activity", { method: "POST" });
      const bedtimeDevice = (result?.devices || []).find((item) => item.device_id === result?.bedtime?.device_id);
      const deviceCount = result?.devices?.length || 0;
      const parts = [
        deviceCount === 1 ? t("{total} device", { total: 1 }) : t("{total} devices", { total: deviceCount }),
        t("{count} website lookups", { count: Number(result?.dns_queries || 0).toLocaleString() }),
      ];
      if (bedtimeDevice) parts.push(t("a {time} bedtime for {name}", { time: formatClock(result.bedtime.block_start), name: bedtimeDevice.name }));
      say("good", t("Added simulated activity: {parts}. Everything added is labeled as simulated.", { parts: parts.join(", ") }));
      await onRefreshDashboard?.();
    } catch (err) {
      demoError(err);
    } finally {
      setDemoBusy("");
    }
  };
  const simulateAttack = async (kind) => {
    setDemoBusy(kind);
    setDemoMsg("");
    try {
      await api("/demo/simulate-attack", { method: "POST", body: JSON.stringify({ kind }) });
      say("good", t("Alert triggered. Check Home or Alerts."));
      await onRefreshDashboard?.();
    } catch (err) {
      demoError(err);
    } finally {
      setDemoBusy("");
    }
  };
  return <SettingsGroup id="presentation" title={t("Presentation mode")} intro={t("For showing Home Radar to others. These buttons add clearly labeled pretend activity, never real attacks.")}>
    <div className="panel">
      <div className="setting-row stacked">
        <div><b>{t("Demo scenarios")}</b><p className="subtle">{t("Show how Home Radar reacts without real attack traffic. Every simulated event is labeled as simulated.")}</p></div>
        <div className="demo-actions">
          <button className="primary" onClick={() => onPlayDemoStory?.()} disabled={!!demoBusy || demoStory.running}><Icon name="play" />{demoStory.running ? t("Demo story playing…") : t("Play demo story")}</button>
          <button onClick={() => simulateAttack("deauth")} disabled={!!demoBusy}>{demoBusy === "deauth" ? t("Triggering…") : t("Simulate Wi-Fi deauth attack")}</button>
          <button onClick={() => simulateAttack("malicious_dns")} disabled={!!demoBusy}>{demoBusy === "malicious_dns" ? t("Triggering…") : t("Simulate malicious connection")}</button>
          <button onClick={loadHouseholdActivity} disabled={!!demoBusy}>{demoBusy === "household" ? t("Loading…") : t("Load sample household activity")}</button>
        </div>
        <p className="subtle small-note">{t("The demo story opens Live view: a new device joins, then it tries to open a dangerous website, then a Wi-Fi attack starts. Sample household activity fills the Privacy page, bedtimes, and security checks with labeled simulated data.")}</p>
        {demoMsg && <Notice tone={demoTone} text={demoMsg} />}
        {demoStory.message && <Notice tone="warn" text={demoStory.message} />}
      </div>
    </div>
  </SettingsGroup>;
}
