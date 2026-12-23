import React, { useEffect, useState } from "react";
import { translateBackend } from "../lib/backendText";
import { t } from "../lib/i18n";
import { fetchWeeklySummary } from "../lib/timelineApi";

// Counts worth showing, in order; zero counts are left out so the card stays calm.
const STATS = [
  ["threats_stopped", "{count} threat stopped", "{count} threats stopped"],
  ["trackers_blocked", "{count} tracker blocked", "{count} trackers blocked"],
  ["new_devices", "{count} new device", "{count} new devices"],
  ["alerts_raised", "{count} alert", "{count} alerts"],
  ["alerts_resolved", "{count} alert handled", "{count} alerts handled"],
  ["pauses", "{count} pause", "{count} pauses"],
];

export function WeeklySummaryCard({ onNavigate }) {
  const [summary, setSummary] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    fetchWeeklySummary().then((data) => { if (live) setSummary(data || {}); }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, []);

  const counts = summary?.counts || {};
  const stats = STATS.filter(([key]) => Number(counts[key]) > 0);
  const highlights = Array.isArray(summary?.highlights) ? summary.highlights.filter(Boolean).slice(0, 3) : [];

  return <section className="panel weekly-summary" aria-labelledby="weekly-summary-title">
    <header><h2 id="weekly-summary-title">{t("This week")}</h2>{onNavigate && <button className="text-button" onClick={() => onNavigate("Timeline")}>{t("See what happened")}</button>}</header>
    {!summary && !failed && <p className="subtle" role="status">{t("Loading…")}</p>}
    {failed && <p className="subtle" role="status">{t("We couldn't load this week's summary right now.")}</p>}
    {summary && <>
      {summary.headline && <p className="weekly-headline">{translateBackend(summary.headline)}</p>}
      {stats.length > 0 ? <ul className="weekly-stats">
        {stats.map(([key, one, many]) => <li key={key}>{t(Number(counts[key]) === 1 ? one : many, { count: Number(counts[key]) })}</li>)}
      </ul> : !summary.headline && <p className="subtle">{t("A quiet week. Nothing needed your attention.")}</p>}
      {highlights.length > 0 && <ul className="weekly-highlights">{highlights.map((line, index) => <li key={`${index}-${line}`}>{translateBackend(line, summary.devices)}</li>)}</ul>}
    </>}
  </section>;
}
