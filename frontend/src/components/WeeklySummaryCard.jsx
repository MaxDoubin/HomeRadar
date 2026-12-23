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

// What the appliance's highlight sentences already say. A number told there isn't shown a
// second time as a chip, and the headline (made of the same numbers) steps aside.
const TOLD_BY = {
  threats_stopped: /lookups? of (a )?dangerous websites?\b/i,
  trackers_blocked: /tracking requests? (was|were) blocked/i,
  new_devices: /new devices? joined/i,
  alerts_raised: /alerts? raised/i,
  pauses: /internet was paused/i,
};

export function WeeklySummaryCard({ onNavigate }) {
  const [summary, setSummary] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    fetchWeeklySummary().then((data) => { if (live) setSummary(data || {}); }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, []);

  const counts = summary?.counts || {};
  const highlights = Array.isArray(summary?.highlights) ? summary.highlights.filter(Boolean).slice(0, 5) : [];
  const told = (key) => Boolean(TOLD_BY[key]) && highlights.some((line) => TOLD_BY[key].test(line));
  const counted = STATS.filter(([key]) => Number(counts[key]) > 0);
  const stats = counted.filter(([key]) => !told(key));
  const showHeadline = Boolean(summary?.headline) && !counted.some(([key]) => told(key));

  return <section className="panel weekly-summary" aria-labelledby="weekly-summary-title">
    <header><h2 id="weekly-summary-title">{t("Weekly summary")}</h2>{onNavigate && <button className="text-button" onClick={() => onNavigate("Timeline")}>{t("See what happened")}</button>}</header>
    {!summary && !failed && <p className="subtle" role="status">{t("Loading…")}</p>}
    {failed && <p className="subtle" role="status">{t("We couldn't load this week's summary right now.")}</p>}
    {summary && <>
      {showHeadline && <p className="weekly-headline">{translateBackend(summary.headline)}</p>}
      {highlights.length > 0 && <ul className="weekly-highlights">{highlights.map((line, index) => <li key={`${index}-${line}`}>{translateBackend(line, summary.devices)}</li>)}</ul>}
      {stats.length > 0 ? <ul className="weekly-stats">
        {stats.map(([key, one, many]) => <li key={key}>{t(Number(counts[key]) === 1 ? one : many, { count: Number(counts[key]) })}</li>)}
      </ul> : counted.length === 0 && !summary.headline && <p className="subtle">{t("A quiet week. Nothing needed your attention.")}</p>}
    </>}
  </section>;
}
