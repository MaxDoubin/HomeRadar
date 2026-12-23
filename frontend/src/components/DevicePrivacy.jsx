import React, { useEffect, useState } from "react";
import { api } from "../api";
import { translateBackend } from "../lib/backendText";
import { t } from "../lib/i18n";

export function DevicePrivacy({ deviceId }) {
  const [result, setResult] = useState(null);
  useEffect(() => {
    let cancelled = false;
    setResult(null);
    api(`/devices/${deviceId}/privacy?hours=24`).then((value) => { if (!cancelled) setResult(value); }).catch(() => { if (!cancelled) setResult({ error: true }); });
    return () => { cancelled = true; };
  }, [deviceId]);
  return <section data-testid="device-privacy">
    <h3>{t("Tracking")}</h3>
    {!result && <p className="subtle">{t("Checking…")}</p>}
    {result?.error && <p className="subtle">{t("Couldn't load tracking data right now.")}</p>}
    {result && !result.error && !result.tracker_requests && <p className="subtle">{result.dns_queries ? t("No tracking companies contacted in the last 24 hours.") : t("No website lookups recorded yet.")}</p>}
    {result?.tracker_requests > 0 && <>
      <p className="subtle">{t("{tracked} of {total} website lookups in the last 24 hours went to tracking companies.", { tracked: Number(result.tracker_requests).toLocaleString(), total: Number(result.dns_queries).toLocaleString() })}</p>
      <ol className="ranking">{(result.companies || []).slice(0, 4).map((company) => <li key={company.company}><span>{company.company} <small className="subtle">· {translateBackend(company.category)}</small></span><b>{company.requests}</b></li>)}</ol>
    </>}
  </section>;
}
