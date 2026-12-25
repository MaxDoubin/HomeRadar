import React, { useEffect, useState } from "react";
import { api } from "../api";
import { Icon } from "../icons";
import { deviceName, deviceTypeLabel } from "../insights";
import { t, tc } from "../lib/i18n";
import { deviceCount, resultCount } from "../components/counts";
import { stateLabel, trustRank } from "../lib/status";
import { DeviceRow } from "../components/DeviceRow";
import { MacHidesDevices } from "../components/MacHoldsBack";

const bare = (value) => String(value).toLowerCase().replace(/[^a-f0-9]/g, "");

// Only what a person sees on a device row is searchable: never raw JSON keys or unrelated fields.
export function deviceSearchFields(device) {
  const state = stateLabel(device);
  return [deviceName(device), device.display_name, device.hostname, device.ip, device.mac, device.vendor, device.vendor_name, device.device_type, deviceTypeLabel(device.device_type), state.key, state.label]
    .filter((value) => value != null && value !== "")
    .map(String);
}

export function filterDevices(devices, query) {
  const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!tokens.length) return devices;
  return devices.filter((device) => {
    const fields = deviceSearchFields(device).map((field) => field.toLowerCase());
    const mac = bare(device.mac || "");
    // Every word must match some field. A separator-free MAC ("aabbcc") also finds AA:BB:CC.
    return tokens.every((token) => fields.some((field) => field.includes(token)) || (/^[a-f0-9:-]{4,}$/.test(token) && bare(token).length >= 3 && mac.includes(bare(token))));
  });
}

export const ONLINE_WINDOW_MS = 15 * 60 * 1000;
export const DEVICE_VIEW_KEY = "homeradar-devices-view";

export function isOnline(device, now = Date.now()) {
  const seen = Date.parse(device.last_seen);
  return Number.isFinite(seen) && now - seen <= ONLINE_WINDOW_MS;
}

// Labels are wrapped in t() at render time so they follow the interface language.
export const DEVICE_FILTERS = [
  { key: "all", label: "All", test: () => true },
  { key: "pending", label: "Needs review", test: (device) => stateLabel(device).key === "pending" },
  { key: "trusted", label: "Trusted", test: (device) => stateLabel(device).key === "trusted" },
  { key: "blocked", label: "Blocked", test: (device) => stateLabel(device).key === "blocked" },
  { key: "online", label: "Online now", test: isOnline },
];

const text = (a, b) => String(a).localeCompare(String(b), undefined, { sensitivity: "base", numeric: true });
const byName = (a, b) => text(deviceName(a), deviceName(b));
const seenAt = (device) => Date.parse(device.last_seen) || 0;
export const DEVICE_SORTS = [
  { key: "name", label: "Name", compare: byName },
  { key: "last_seen", label: "Last seen", compare: (a, b) => seenAt(b) - seenAt(a) || byName(a, b) },
  // The devices most worth a look first: problems, then unapproved ones, then the healthy trusted ones.
  { key: "trust", label: "Trust", compare: (a, b) => trustRank(a) - trustRank(b) || byName(a, b) },
  { key: "type", label: "Type", compare: (a, b) => text(deviceTypeLabel(a.device_type), deviceTypeLabel(b.device_type)) || byName(a, b) },
];

export function filterCounts(devices, now = Date.now()) {
  return Object.fromEntries(DEVICE_FILTERS.map((filter) => [filter.key, devices.filter((device) => filter.test(device, now)).length]));
}

export function applyDeviceView(devices, { query = "", filter = "all", sort = "name" } = {}, now = Date.now()) {
  const chosen = DEVICE_FILTERS.find((item) => item.key === filter) || DEVICE_FILTERS[0];
  const order = DEVICE_SORTS.find((item) => item.key === sort) || DEVICE_SORTS[0];
  return filterDevices(devices, query).filter((device) => chosen.test(device, now)).sort(order.compare);
}

export function loadDeviceView() {
  const view = { filter: "all", sort: "name" };
  try {
    const saved = JSON.parse(window.sessionStorage.getItem(DEVICE_VIEW_KEY) || "{}");
    if (DEVICE_FILTERS.some((item) => item.key === saved.filter)) view.filter = saved.filter;
    if (DEVICE_SORTS.some((item) => item.key === saved.sort)) view.sort = saved.sort;
  } catch {
    // Storage blocked or corrupt: start from the defaults.
  }
  return view;
}

function saveDeviceView(view) {
  try {
    window.sessionStorage.setItem(DEVICE_VIEW_KEY, JSON.stringify(view));
  } catch {
    // The choice still applies for this visit.
  }
}

// `heldBack`: the Mac that Home Radar runs on keeps it from finding the devices at home.
export function Devices({ devices, onSelect, onScan, busy, heldBack = false, onNavigate }) {
  const [query, setQuery] = useState("");
  const [view, setView] = useState(loadDeviceView);
  const [people, setPeople] = useState({});
  const hasOwners = devices.some((device) => device.person_id != null);
  useEffect(() => {
    // Owners are optional: an older backend or a failed request just means no owner chips.
    if (!hasOwners) return;
    let cancelled = false;
    Promise.resolve(api("/people"))
      .then((result) => {
        const list = Array.isArray(result) ? result : result?.people;
        if (!cancelled && Array.isArray(list)) setPeople(Object.fromEntries(list.map((person) => [person.id, person])));
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [hasOwners]);
  const update = (change) => setView((old) => { const next = { ...old, ...change }; saveDeviceView(next); return next; });
  const now = Date.now();
  const searched = filterDevices(devices, query);
  const counts = filterCounts(searched, now);
  const filtered = applyDeviceView(devices, { query, ...view }, now);
  const activeFilter = DEVICE_FILTERS.find((item) => item.key === view.filter);
  const pending = devices.filter((device) => device.is_authorized === 0).length;
  return <section>
    <div className="page-heading">
      <div><h1>{t("Devices")}</h1><p className="subtle">{pending ? t("{devices} on your network, {pending} waiting for your review.", { devices: deviceCount(devices.length), pending }) : t("{devices} on your network.", { devices: deviceCount(devices.length) })}</p></div>
      <button className="primary" onClick={onScan} disabled={busy}><Icon name="scan" />{busy ? t("Scanning…") : t("Scan network")}</button>
    </div>
    {heldBack && <MacHidesDevices onNavigate={onNavigate} />}
    <div className="search"><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("Search name, IP, MAC, vendor, or type…")} aria-label={t("Search devices")} /><span>{resultCount(filtered.length)}</span></div>
    <div className="device-view">
      <div className="chips" role="group" aria-label={t("Filter devices")}>
        {DEVICE_FILTERS.map((item) => <button key={item.key} type="button" className="chip" aria-pressed={view.filter === item.key} onClick={() => update({ filter: item.key })}>{tc("devices", item.label)} <b>{counts[item.key]}</b></button>)}
      </div>
      <label className="device-sort">{t("Sort by")} <select value={view.sort} onChange={(e) => update({ sort: e.target.value })}>
        {DEVICE_SORTS.map((item) => <option key={item.key} value={item.key}>{t(item.label)}</option>)}
      </select></label>
    </div>
    <article className="panel devices-panel full">
      <div className="list-head wide"><span>{t("Device")}</span><span>{t("Status")}</span><span>{t("Trust")}</span><span>{t("Last seen")}</span><span>{t("Data, 24h")}</span></div>
      {filtered.map((device) => <DeviceRow key={device.id} device={device} onSelect={onSelect} showBandwidth owner={people[device.person_id]} />)}
      {!filtered.length && (query.trim()
        ? <div className="empty search-empty" role="status"><p>{t("No devices match “{query}”.", { query: query.trim() })}</p><p className="small-note">{t("You can search by name, IP address, MAC address, maker, type, or status such as “trusted”.")}</p><button onClick={() => setQuery("")}>{t("Clear search")}</button></div>
        : <div className="empty search-empty" role="status"><p>{t("No devices in “{filter}” right now.", { filter: tc("devices", activeFilter.label) })}</p>{view.filter !== "all" && <button onClick={() => update({ filter: "all" })}>{t("Show all devices")}</button>}</div>)}
    </article>
  </section>;
}
