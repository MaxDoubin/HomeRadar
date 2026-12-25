import React, { useState } from "react";
import { api } from "../../api";
import { friendlyError, plural } from "../../insights";
import { Notice } from "../../components/Notice";
import { InfoTip } from "../../components/InfoTip";
import { SettingsGroup } from "./SettingsGroup";
import { DnsSettings } from "./DnsSettings";
import { SafeSearchSettings, BypassSettings } from "./ProtectionControls";
import { Fold } from "../../components/Fold";
import { QuarantineControls } from "../../components/QuarantineControls";
import { t } from "../../lib/i18n";
import { formatNumber } from "../../lib/clock";
import { translateBackend } from "../../lib/backendText";
import { rawMessage } from "../../lib/format";

// `blocklists` lives in Settings because its system refresh reloads it too.
export function ProtectionSection({ blocklists, setBlocklists, settings, setSettings }) {
  const [blocklistBusy, setBlocklistBusy] = useState(false);
  const [blocklistError, setBlocklistError] = useState(null);
  const [cisaQuery, setCisaQuery] = useState("");
  const [cisaResults, setCisaResults] = useState(null);
  const [cisaBusy, setCisaBusy] = useState(false);
  const [cisaUpdateBusy, setCisaUpdateBusy] = useState(false);
  const [cisaNotice, setCisaNotice] = useState(null);
  const [blocklistNotice, setBlocklistNotice] = useState(null);

  const updateBlocklists = async () => {
    setBlocklistBusy(true);
    setBlocklistError(null);
    setBlocklistNotice(null);
    try {
      const result = await api("/blocklists/update", { method: "POST" });
      setBlocklists((current) => ({ ...current, ...result }));
      if (result?.message) {
        const failures = (result.sources || []).filter((source) => source.ok === false);
        setBlocklistNotice({
          tone: result.ok === false ? "warn" : "good",
          text: translateBackend(result.message),
          detail: failures.map((source) => `${source.url || source.source}: ${translateBackend(source.error_friendly) || source.error_detail || source.error}`).join("\n") || undefined,
        });
      }
    } catch (err) {
      setBlocklistError({ raw: rawMessage(err), text: err.message || t("Update failed") });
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
      setCisaNotice({ tone: "warn", text: t("Couldn't search the list just now. Try again in a moment."), detail: err.message });
    } finally {
      setCisaBusy(false);
    }
  };
  const updateCisa = async () => {
    setCisaUpdateBusy(true);
    setCisaNotice(null);
    try {
      const result = await api("/threat-intel/cisa-kev/update", { method: "POST" });
      setCisaNotice({ tone: "good", text: t("Updated: {count} known vulnerabilities on file.", { count: formatNumber(result.records) }) });
    } catch (err) {
      setCisaNotice({ tone: "warn", text: friendlyError(rawMessage(err), "update"), detail: err.message });
    } finally {
      setCisaUpdateBusy(false);
    }
  };
  const domainCount = blocklists?.domain_count || 0;
  return <SettingsGroup id="protection" title={t("Protection")} intro={t("What Home Radar blocks, and which outside services it relies on.")}>
    <div className="panel">
      <div className="setting-row">
        <div><b>{t("Dangerous website blocklists")} <InfoTip term="blocklist" /></b><p className="subtle">{domainCount ? (blocklists?.sources?.length ? t("{count} known malware, phishing and tracking websites on the lists, from {sources}. They are blocked on devices that use Home Radar.", { count: formatNumber(domainCount), sources: plural(blocklists.sources.length, "source") }) : t("{count} known malware, phishing and tracking websites on the lists. They are blocked on devices that use Home Radar.", { count: formatNumber(domainCount) })) : t("Blocklists haven't downloaded yet.")}</p></div>
        <button onClick={updateBlocklists} disabled={blocklistBusy}>{blocklistBusy ? t("Updating…") : t("Update now")}</button>
      </div>
      {blocklistError && <Notice tone="warn" text={friendlyError(blocklistError.raw, "update")} detail={blocklistError.text} />}
      {blocklistNotice && <Notice {...blocklistNotice} />}
    </div>
    <SafeSearchSettings />
    <BypassSettings />
    <QuarantineControls />
    <Fold as="h3" title={t("Advanced")} hint={t("The outside DNS server, names of your own and a search for known flaws. Most families never need them.")}>
      <DnsSettings settings={settings} setSettings={setSettings} />
      <div className="panel">
        <div className="setting-row stacked">
          <div><b>{t("Known exploited vulnerabilities")} <InfoTip term="cisa" /></b><p className="subtle">{t("Search the U.S. government's list of security flaws attackers are actively using, to check a brand or product you own.")} <InfoTip term="cve" /></p></div>
          <form className="inline-form" onSubmit={searchCisa}>
            <input type="text" value={cisaQuery} onChange={(e) => setCisaQuery(e.target.value)} placeholder={t("Search a brand, product, or CVE")} aria-label={t("Search known vulnerabilities")} />
            <button type="submit" disabled={cisaBusy}>{cisaBusy ? t("Searching…") : t("Search")}</button>
            <button type="button" onClick={updateCisa} disabled={cisaUpdateBusy}>{cisaUpdateBusy ? t("Updating…") : t("Update list")}</button>
          </form>
          {cisaNotice && <Notice {...cisaNotice} />}
          {cisaResults && <ul className="cve-list">{cisaResults.length === 0 ? <li className="subtle">{t("No matches.")}</li> : cisaResults.map((result) => <li key={result.cve_id}><b className="mono">{result.cve_id}</b><span>{result.vendor_project} {result.product}</span><small>{result.vulnerability_name}</small></li>)}</ul>}
        </div>
      </div>
    </Fold>
  </SettingsGroup>;
}
