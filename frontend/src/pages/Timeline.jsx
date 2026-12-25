import React, { useCallback, useEffect, useRef, useState } from "react";
import { Icon } from "../icons";
import { t, getLanguage } from "../lib/i18n";
import { clockTime, localeFor } from "../lib/clock";
import { parseTimestamp } from "../lib/time";
import { SimulatedTag } from "../components/AlertGuide";
import { above, below, Slot } from "../components/Slot";
import { translateBackend } from "../lib/backendText";
import { entryName, explainAlert } from "../insights";
import { fetchTimeline } from "../lib/timelineApi";

// Filter chips map to the backend's kind groups.
const FILTERS = [
  { id: "all", label: "Everything" },
  { id: "devices", label: "New devices" },
  { id: "access", label: "Approvals and blocks" },
  { id: "alerts", label: "Alerts" },
  { id: "threats", label: "Threats stopped" },
  { id: "protection", label: "Protection changes" },
  { id: "pauses", label: "Pauses and bedtime" },
  { id: "scores", label: "Score changes" },
];

const ICONS = {
  new_device: "devices",
  approval: "check",
  block: "stop",
  pending: "devices",
  alert_raised: "alerts",
  alert_resolved: "check",
  protection_change: "settings",
  pause: "moon",
  threat_blocked: "shield",
  score_change: "traffic",
};

const dayKey = (date) => `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;

export function dayLabel(date, now = new Date()) {
  const yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
  if (dayKey(date) === dayKey(now)) return t("Today");
  if (dayKey(date) === dayKey(yesterday)) return t("Yesterday");
  const sameYear = date.getFullYear() === now.getFullYear();
  return date.toLocaleDateString(localeFor(), { weekday: "long", month: "long", day: "numeric", ...(sameYear ? {} : { year: "numeric" }) });
}

export const timeOfDay = clockTime;

// Items arrive newest first; keep that order and start a new group whenever the day changes.
export function groupByDay(items, now = new Date()) {
  const groups = [];
  for (const item of items) {
    const date = parseTimestamp(item.ts);
    const key = date ? dayKey(date) : "unknown";
    let group = groups[groups.length - 1];
    if (!group || group.key !== key) {
      group = { key, label: date ? dayLabel(date, now) : t("Earlier"), items: [] };
      groups.push(group);
    }
    group.items.push({ item, date });
  }
  return groups;
}

// Made up for a demonstration. The tag says so in the reader's language, so the word the
// appliance puts in front of such an entry is left out.
const isSimulated = (item) => Boolean(item.meta?.simulated) || (item.kind === "alert_raised" && explainAlert({ description: item.detail }).simulated);
const plain = (item, text) => (item.meta?.simulated ? String(text || "").replace(/^Simulated: /, "") : text);

// Alert descriptions are written case by case by the backend. When one has no
// translation, show the plain explanation the Alerts page uses rather than English.
function detailText(item) {
  const sent = plain(item, item.detail);
  const text = translateBackend(sent, item.device);
  if (text !== sent || getLanguage() === "en" || item.kind !== "alert_raised") return text;
  return explainAlert({ title: String(item.title || "").replace(/^New alert: /, "") }).meaning;
}

export function Timeline({ onOpenDevice, onNavigate, pageSize = 30 }) {
  const [filter, setFilter] = useState("all");
  const [items, setItems] = useState([]);
  const [cursor, setCursor] = useState(null);
  const [status, setStatus] = useState("loading"); // loading | ready | error
  const [moreStatus, setMoreStatus] = useState("idle"); // idle | loading | error
  const requestId = useRef(0);

  const load = useCallback(async (kind) => {
    const id = ++requestId.current;
    setStatus("loading");
    try {
      const data = await fetchTimeline({ kind, limit: pageSize });
      if (id !== requestId.current) return;
      setItems(Array.isArray(data?.items) ? data.items : []);
      setCursor(data?.has_more ? data.next_cursor || null : null);
      setMoreStatus("idle");
      setStatus("ready");
    } catch {
      if (id !== requestId.current) return;
      setStatus("error");
    }
  }, [pageSize]);

  useEffect(() => { load(filter); }, [filter, load]);

  const loadMore = async () => {
    const id = requestId.current;
    setMoreStatus("loading");
    try {
      const data = await fetchTimeline({ kind: filter, before: cursor, limit: pageSize });
      if (id !== requestId.current) return;
      const next = Array.isArray(data?.items) ? data.items : [];
      setItems((current) => {
        const seen = new Set(current.map((entry) => entry.id));
        return [...current, ...next.filter((entry) => !seen.has(entry.id))];
      });
      setCursor(data?.has_more ? data.next_cursor || null : null);
      setMoreStatus("idle");
    } catch {
      if (id === requestId.current) setMoreStatus("error");
    }
  };

  const groups = groupByDay(items);
  const active = FILTERS.find((entry) => entry.id === filter) || FILTERS[0];

  return <section className="timeline-page">
    <div className="page-heading"><div><h1>{t("What happened")}</h1><p className="subtle">{t("A simple log of the important things Home Radar noticed and did, newest first.")}</p></div></div>
    <Slot name="history" only={above} onNavigate={onNavigate} />
    <div className="chips timeline-filters" role="group" aria-label={t("Show only")}>
      {FILTERS.map((entry) => <button key={entry.id} className="chip" aria-pressed={filter === entry.id} onClick={() => setFilter(entry.id)}>{t(entry.label)}</button>)}
    </div>

    <div aria-live="polite" aria-busy={status === "loading"}>
      {status === "loading" && <p className="subtle timeline-status" role="status">{t("Loading activity…")}</p>}
      {status === "error" && <div className="panel empty-state" role="alert">
        <h2>{t("We couldn't load your activity")}</h2>
        <p className="subtle">{t("Check that Home Radar is running, then try again.")}</p>
        <button onClick={() => load(filter)}>{t("Try again")}</button>
      </div>}
      {status === "ready" && !items.length && (filter === "all"
        ? <div className="panel empty-state calm"><span className="calm-badge" aria-hidden="true"><Icon name="check" /></span><h2>{t("Nothing to report yet")}</h2><p className="subtle">{t("When devices join, alerts come up or protection changes, you'll see it here.")}</p></div>
        : <div className="panel empty-state"><h2>{t("Nothing in “{filter}”", { filter: t(active.label) })}</h2><p className="subtle">{t("Nothing like this has happened yet.")}</p><button onClick={() => setFilter("all")}>{t("Show everything")}</button></div>)}
    </div>

    {status === "ready" && groups.map((group) => <section key={group.key} className="timeline-day" aria-labelledby={`timeline-day-${group.key}`}>
      <h2 id={`timeline-day-${group.key}`} className="timeline-day-title">{group.label}</h2>
      <ol className="timeline-list">
        {group.items.map(({ item, date }) => <li key={item.id} className={`timeline-item ${item.severity || "info"}`}>
          <span className="timeline-icon" aria-hidden="true"><Icon name={ICONS[item.kind] || "live"} /></span>
          <div className="timeline-body">
            <p className="timeline-title">{translateBackend(plain(item, item.title), item.device)}<SimulatedTag simulated={isSimulated(item)} /></p>
            {item.detail && item.detail !== item.title && <p className="timeline-detail subtle">{detailText(item)}</p>}
            {item.device_id != null && onOpenDevice && <button className="text-button timeline-open" onClick={() => onOpenDevice(item.device_id)}>{item.device_name ? t("Open {name}", { name: entryName({ ...item.device, device_id: item.device_id, name: item.device_name }) }) : t("Open device")}</button>}
          </div>
          {date && <time className="timeline-time" dateTime={date.toISOString()}>{timeOfDay(date)}</time>}
        </li>)}
      </ol>
    </section>)}

    {status === "ready" && cursor && <div className="timeline-more">
      {moreStatus === "error" && <p className="subtle" role="alert">{t("We couldn't load more. Try again.")}</p>}
      <button onClick={() => moreStatus !== "loading" && loadMore()} aria-disabled={moreStatus === "loading"}>{moreStatus === "loading" ? t("Loading…") : t("Load more")}</button>
    </div>}
    <Slot name="history" only={below} onNavigate={onNavigate} />
  </section>;
}
