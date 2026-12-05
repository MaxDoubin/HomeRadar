import React, { useState } from "react";
import { api } from "../../api";
import { friendlyError, plural } from "../../insights";
import { Notice } from "../../components/Notice";

// `blocklists` lives in Settings because its system refresh reloads it too.
export function ProtectionSection({ blocklists, setBlocklists }) {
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
    try {
      setCisaResults(await api(`/threat-intel/cisa-kev?query=${encodeURIComponent(cisaQuery)}`));
    } catch (err) {
      setCisaResults([]);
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
  return <div className="settings-group">
    <h2>Protection</h2>
    <div className="panel">
      <div className="setting-row">
        <div><b>Dangerous website blocklists</b><p className="subtle">{domainCount ? `Blocking ${domainCount.toLocaleString()} known malware, phishing, and tracking domains${blocklists?.sources?.length ? ` from ${plural(blocklists.sources.length, "source")}` : ""}.` : "Blocklists haven't downloaded yet."}</p></div>
        <button onClick={updateBlocklists} disabled={blocklistBusy}>{blocklistBusy ? "Updating…" : "Update now"}</button>
      </div>
      <Notice tone="warn" text={blocklistError && friendlyError(blocklistError, "update")} detail={blocklistError} />
      <Notice {...(blocklistNotice || {})} />
      <div className="setting-row stacked">
        <div><b>Known exploited vulnerabilities</b><p className="subtle">Search the U.S. government's CISA list of security flaws attackers are actively using.</p></div>
        <form className="inline-form" onSubmit={searchCisa}>
          <input type="text" value={cisaQuery} onChange={(e) => setCisaQuery(e.target.value)} placeholder="Search a brand, product, or CVE" aria-label="Search known vulnerabilities" />
          <button type="submit" disabled={cisaBusy}>{cisaBusy ? "Searching…" : "Search"}</button>
          <button type="button" onClick={updateCisa} disabled={cisaUpdateBusy}>{cisaUpdateBusy ? "Updating…" : "Update list"}</button>
        </form>
        <Notice {...(cisaNotice || {})} />
        {cisaResults && <ul className="cve-list">{cisaResults.length === 0 ? <li className="subtle">No matches.</li> : cisaResults.map((result) => <li key={result.cve_id}><b className="mono">{result.cve_id}</b><span>{result.vendor_project} {result.product}</span><small>{result.vulnerability_name}</small></li>)}</ul>}
      </div>
    </div>
  </div>;
}
