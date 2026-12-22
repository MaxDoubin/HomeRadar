import React, { useState } from "react";
import { api } from "../api";
import { Icon } from "../icons";
import { friendlyError, vulnerabilitySummary } from "../insights";
import { catalogDate } from "../lib/format";
import { t } from "../lib/i18n";
import { translateBackend, translateName } from "../lib/backendText";
import { deviceCount, entryCount } from "./counts";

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
    <header><h2>{t("Security checks")}</h2></header>
    {!data && <p className="empty">{t("Checking…")}</p>}
    {data?.status === "catalog_empty" && <>
      <p className="subtle">{translateBackend(data.message)}</p>
      <div className="row-start"><button onClick={update} disabled={busy}>{busy ? t("Updating…") : t("Update catalog")}</button></div>
    </>}
    {data?.status === "ok" && <>
      <p className="subtle">
        {data.catalog_is_sample
          ? t("Checked {devices} against a demo sample of {entries} from CISA's list of actively exploited vulnerabilities.", { devices: deviceCount(data.devices?.length || 0), entries: entryCount(Number(data.catalog_size || 0)) })
          : catalogDate(data.catalog_updated_at)
            ? t("Checked {devices} against CISA's list of {size} actively exploited vulnerabilities, updated {date}.", { devices: deviceCount(data.devices?.length || 0), size: Number(data.catalog_size || 0).toLocaleString(), date: catalogDate(data.catalog_updated_at) })
            : t("Checked {devices} against CISA's list of {size} actively exploited vulnerabilities.", { devices: deviceCount(data.devices?.length || 0), size: Number(data.catalog_size || 0).toLocaleString() })}
      </p>
      {matches.map((entry) => <div className="vuln-row" key={entry.device_id}>
        <i className="sev warn" aria-hidden="true" />
        <span><strong>{translateName(entry.name)}</strong><small>{vulnerabilitySummary(entry)} {t("Keep its software up to date.")}</small></span>
      </div>)}
      {!matches.length && <p className="good-text check-line"><Icon name="check" />{t("No matches for the makers Home Radar recognized.")}</p>}
      {data.catalog_is_sample && <div className="row-start"><button onClick={update} disabled={busy}>{busy ? t("Updating…") : t("Download the full catalog")}</button></div>}
    </>}
    {error && <p className="inline-error">{error}</p>}
  </article>;
}
