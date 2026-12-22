import React, { useEffect, useState } from "react";
import { t, getLanguage } from "../lib/i18n";
import { fetchImpact } from "../lib/timelineApi";

// /impact counts every device Home Radar has seen and every day it has been running,
// whether or not protection was on, so those two are worded as "watched" and "with
// Home Radar" rather than "protected". Threats and trackers are lookups it really blocked.
const ITEMS = [
  ["threats_stopped", "threat stopped", "threats stopped", "Dangerous connections stopped before they reached your devices"],
  ["trackers_blocked", "tracker blocked", "trackers blocked", "Ad and tracking requests kept out to protect your privacy"],
  ["devices_protected", "device watched over", "devices watched over", "Devices Home Radar has seen on your network"],
  ["days_protected", "day with Home Radar", "days with Home Radar", "How long Home Radar has been looking after your network"],
];

const asNumber = (entry) => {
  const value = Number(entry && typeof entry === "object" ? entry.value : entry);
  return Number.isFinite(value) && value >= 0 ? value : 0;
};

// Everything /impact counted since the start, even after old lookups are cleared out.
// Older appliances don't send these two, and then nothing is said.
function lookupLine(impact, format) {
  const lookups = asNumber(impact.lookups_checked);
  const other = asNumber(impact.other_blocked);
  if (!lookups) return null;
  const checked = t(lookups === 1 ? "Home Radar checked {count}\u00a0website lookup in that time." : "Home Radar checked {count}\u00a0website lookups in that time.", { count: format.format(lookups) });
  if (!other) return checked;
  return `${checked} ${t(other === 1 ? "Your own rules, such as bedtime, blocked {count}\u00a0more." : "Your own rules, such as bedtime, blocked another {count}.", { count: format.format(other) })}`;
}

export function ImpactCard() {
  const [impact, setImpact] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    fetchImpact().then((data) => { if (live) setImpact(data || {}); }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, []);

  if (failed) return null; // optional extra; the rest of Home stays calm without it
  const format = new Intl.NumberFormat(getLanguage() === "es" ? "es-US" : undefined);

  return <section className="panel impact-card" aria-labelledby="impact-title">
    <header><h2 id="impact-title">{t("Your impact so far")}</h2></header>
    <p className="subtle">{t("Since Home Radar started looking after your network:")}</p>
    {!impact ? <p className="subtle" role="status">{t("Loading…")}</p> : <dl className="impact-grid">
      {ITEMS.map(([key, one, many, help]) => {
        const value = asNumber(impact[key]);
        return <div key={key} className="impact-item">
          <dt>{t(value === 1 ? one : many)}</dt>
          <dd className="impact-number">{format.format(value)}</dd>
          <dd className="impact-help subtle">{t(help)}</dd>
        </div>;
      })}
    </dl>}
    {impact && lookupLine(impact, format) && <p className="subtle impact-lookups">{lookupLine(impact, format)}</p>}
  </section>;
}
