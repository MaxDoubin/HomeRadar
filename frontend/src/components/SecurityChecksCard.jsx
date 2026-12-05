import React, { useState } from "react";
import { api } from "../api";
import { Icon } from "../icons";
import { friendlyError, plural, vulnerabilitySummary } from "../insights";
import { catalogDate } from "../lib/format";

export function SecurityChecksCard({ vulnerabilities, onRefresh }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const update = async () => {
    setBusy(true);
    setError("");
    try {
      await api("/threat-intel/cisa-kev/update", { method: "POST" });
      await onRefresh?.();
    } catch (err) {
      setError(err.message || friendlyError("", "update"));
    } finally {
      setBusy(false);
    }
  };
  const data = vulnerabilities;
  const matches = (data?.devices || []).filter((entry) => entry.status === "catalog_matches" && entry.kev_count > 0);
  return <article className="panel security-card" data-testid="security-checks">
    <header><h2>Security checks</h2></header>
    {!data && <p className="empty">Checking…</p>}
    {data?.status === "catalog_empty" && <>
      <p className="subtle">{data.message}</p>
      <div className="row-start"><button onClick={update} disabled={busy}>{busy ? "Updating…" : "Update catalog"}</button></div>
    </>}
    {data?.status === "ok" && <>
      <p className="subtle">
        {data.catalog_is_sample
          ? `Checked ${plural(data.devices?.length || 0, "device")} against a demo sample of ${plural(Number(data.catalog_size || 0), "entry", "entries")} from CISA's list of actively exploited vulnerabilities.`
          : `Checked ${plural(data.devices?.length || 0, "device")} against CISA's list of ${Number(data.catalog_size || 0).toLocaleString()} actively exploited vulnerabilities${catalogDate(data.catalog_updated_at) ? `, updated ${catalogDate(data.catalog_updated_at)}` : ""}.`}
      </p>
      {matches.map((entry) => <div className="vuln-row" key={entry.device_id}>
        <i className="sev warn" aria-hidden="true" />
        <span><strong>{entry.name}</strong><small>{vulnerabilitySummary(entry)} Keep its software up to date.</small></span>
      </div>)}
      {!matches.length && <p className="good-text check-line"><Icon name="check" />No matches for the makers Home Radar recognized.</p>}
      {data.catalog_is_sample && <div className="row-start"><button onClick={update} disabled={busy}>{busy ? "Updating…" : "Download the full catalog"}</button></div>}
    </>}
    {error && <p className="inline-error">{error}</p>}
  </article>;
}
