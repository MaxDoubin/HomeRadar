import React, { useState } from "react";
import { api } from "../../api";
import { friendlyError, plural } from "../../insights";
import { Notice } from "../../components/Notice";
import { InfoTip } from "../../components/InfoTip";
import { SettingsGroup } from "./SettingsGroup";
import { DnsSettings } from "./DnsSettings";
import { SafeSearchSettings, BypassSettings } from "./ProtectionControls";
import { AllowedWebsites } from "../../components/DeviceProtection";
import { QuarantineControls } from "../../components/QuarantineControls";
import { t } from "../../lib/i18n";

// `blocklists` lives in Settings because its system refresh reloads it too.
export function ProtectionSection({ blocklists, setBlocklists, settings, setSettings }) {
  const [blocklistBusy, setBlocklistBusy] = useState(false);
  const [blocklistError, setBlocklistError] = useState("");
  const [cisaQuery, setCisaQuery] = useState("");
  const [cisaResults, setCisaResults] = useState(null);
  const [cisaBusy, setCisaBusy] = useState(false);
  const [cisaUpdateBusy, setCisaUpdateBusy] = useState(false);
  const [cisaNotice, setCisaNotice] = useState(null);
  const [blocklistNotice, setBlocklistNotice] = useState(null);

  const updateBlocklists = async () => {
    setBlocklistBusy(true);
    setBlocklistError("");
    setBlocklistNotice(null);
    try {
      const result = await api("/blocklists/update", { method: "POST" });
      setBlocklists((current) => ({ ...current, ...result }));
      if (result?.message) {
        const failures = (result.sources || []).filter((source) => source.ok === false);
        setBlocklistNotice({
          tone: result.ok === false ? "warn" : "good",
          text: result.message,
          detail: failures.map((source) => `${source.url || source.source}: ${source.error_detail || source.error || source.error_friendly}`).join("\n") || undefined,
        });
      }
    } catch (err) {
      setBlocklistError(err.message || "Update failed");
    } finally {
      setBlocklistBusy(false);
    }
  };
  const searchCisa = async (event) => {
    event.preventDefault();
    setCisaBusy(true);
    setCisaNotice(null);
    try {
      setCisaResults(await api(`/threat-intel/cisa-kev?query=${encodeURIComponent(cisaQuery)}`));
    } catch (err) {
      setCisaResults(null);
      setCisaNotice({ tone: "warn", text: "Couldn't search the list just now. Try again in a moment.", detail: err.message });
    } finally {
      setCisaBusy(false);
    }
  };
  const updateCisa = async () => {
    setCisaUpdateBusy(true);
    setCisaNotice(null);
    try {
      const result = await api("/threat-intel/cisa-kev/update", { method: "POST" });
      setCisaNotice({ tone: "good", text: `Updated: ${Number(result.records || 0).toLocaleString()} known vulnerabilities on file.` });
    } catch (err) {
      setCisaNotice({ tone: "warn", text: friendlyError(err.message, "update"), detail: err.message });
    } finally {
      setCisaUpdateBusy(false);
    }
  };
  const domainCount = blocklists?.domain_count || 0;
  return <SettingsGroup id="protection" title="Protection" intro="What Home Radar blocks, and which outside services it relies on.">
    <div className="panel">
      <div className="setting-row">
        <div><b>Dangerous website blocklists <InfoTip term="blocklist" /></b><p className="subtle">{domainCount ? `Blocking ${domainCount.toLocaleString()} known malware, phishing, and tracking domains${blocklists?.sources?.length ? ` from ${plural(blocklists.sources.length, "source")}` : ""}.` : "Blocklists haven't downloaded yet."}</p></div>
        <button onClick={updateBlocklists} disabled={blocklistBusy}>{blocklistBusy ? "Updating…" : "Update now"}</button>
      </div>
      {blocklistError && <Notice tone="warn" text={friendlyError(blocklistError, "update")} detail={blocklistError} />}
      {blocklistNotice && <Notice {...blocklistNotice} />}
      <div className="setting-row stacked">
        <div><b>Known exploited vulnerabilities <InfoTip term="cisa" /> <InfoTip term="cve" /></b><p className="subtle">Search the U.S. government's list of security flaws attackers are actively using, to check a brand or product you own.</p></div>
        <form className="inline-form" onSubmit={searchCisa}>
          <input type="text" value={cisaQuery} onChange={(e) => setCisaQuery(e.target.value)} placeholder="Search a brand, product, or CVE" aria-label="Search known vulnerabilities" />
          <button type="submit" disabled={cisaBusy}>{cisaBusy ? "Searching…" : "Search"}</button>
          <button type="button" onClick={updateCisa} disabled={cisaUpdateBusy}>{cisaUpdateBusy ? "Updating…" : "Update list"}</button>
        </form>
        {cisaNotice && <Notice {...cisaNotice} />}
        {cisaResults && <ul className="cve-list">{cisaResults.length === 0 ? <li className="subtle">No matches.</li> : cisaResults.map((result) => <li key={result.cve_id}><b className="mono">{result.cve_id}</b><span>{result.vendor_project} {result.product}</span><small>{result.vulnerability_name}</small></li>)}</ul>}
      </div>
    </div>
    <SafeSearchSettings />
    <BypassSettings />
    <div className="panel protection-controls">
      <header><h3>{t("Always allowed websites")}</h3></header>
      <AllowedWebsites />
    </div>
    <DnsSettings settings={settings} setSettings={setSettings} />
    <QuarantineControls />
  </SettingsGroup>;
}
