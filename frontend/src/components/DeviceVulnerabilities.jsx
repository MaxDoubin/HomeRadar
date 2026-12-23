import React, { useEffect, useState } from "react";
import { api } from "../api";
import { vulnerabilitySummary } from "../insights";
import { t } from "../lib/i18n";
import { translateBackend } from "../lib/backendText";
import { catalogDate } from "../lib/format";

export function DeviceVulnerabilities({ deviceId }) {
  const [result, setResult] = useState(null);
  useEffect(() => {
    let cancelled = false;
    setResult(null);
    api(`/devices/${deviceId}/vulnerabilities`).then((value) => { if (!cancelled) setResult(value); }).catch(() => { if (!cancelled) setResult({ status: "error" }); });
    return () => { cancelled = true; };
  }, [deviceId]);
  const entry = result?.device;
  return <section data-testid="device-vulnerabilities">
    <h4>{t("Known vulnerabilities")}</h4>
    {!result && <p className="subtle">{t("Checking…")}</p>}
    {result?.status === "error" && <p className="subtle">{t("Couldn't run this check right now.")}</p>}
    {result?.status === "catalog_empty" && <p className="subtle">{translateBackend(result.message)}</p>}
    {entry && <>
      <p className={entry.kev_count ? "warn-text" : "subtle"}>{vulnerabilitySummary(entry)}</p>
      {entry.kev_count > 0 && <p className="subtle small-note">{t("That doesn't mean this device is affected. Keeping its software up to date is the fix.")}</p>}
      {entry.recent?.length > 0 && <ul className="cve-list compact">{entry.recent.map((item) => <li key={item.cve_id}>
        <b className="mono">{item.cve_id}</b>
        <span>{item.vulnerability_name}</span>
        <small>{t("Added to CISA's list {date}", { date: catalogDate(item.date_added) || t("recently") })}{item.known_ransomware_use ? ` · ${t("used in ransomware attacks")}` : ""}</small>
      </li>)}</ul>}
    </>}
  </section>;
}
