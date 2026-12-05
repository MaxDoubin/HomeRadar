import React, { useState } from "react";
import { Icon } from "../icons";
import { deviceName, deviceTypeLabel } from "../insights";
import { t } from "../lib/i18n";
import { deviceCount, resultCount } from "../components/counts";
import { stateLabel } from "../lib/status";
import { DeviceRow } from "../components/DeviceRow";

const bare = (value) => String(value).toLowerCase().replace(/[^a-f0-9]/g, "");

// Only what a person sees on a device row is searchable: never raw JSON keys or unrelated fields.
export function deviceSearchFields(device) {
  const state = stateLabel(device);
  return [deviceName(device), device.display_name, device.hostname, device.ip, device.mac, device.vendor, device.device_type, deviceTypeLabel(device.device_type), state.key, state.label]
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

export function Devices({ devices, onSelect, onScan, busy }) {
  const [query, setQuery] = useState("");
  const filtered = filterDevices(devices, query);
  const pending = devices.filter((device) => device.is_authorized === 0).length;
  return <section>
    <div className="page-heading">
      <div><h1>{t("Devices")}</h1><p className="subtle">{pending ? t("{devices} on your network, {pending} waiting for your review.", { devices: deviceCount(devices.length), pending }) : t("{devices} on your network.", { devices: deviceCount(devices.length) })}</p></div>
      <button className="primary" onClick={onScan} disabled={busy}><Icon name="scan" />{busy ? t("Scanning…") : t("Scan network")}</button>
    </div>
    <div className="search"><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("Search name, IP, MAC, vendor, or type…")} aria-label={t("Search devices")} /><span>{resultCount(filtered.length)}</span></div>
    <article className="panel devices-panel full">
      <div className="list-head wide"><span>{t("Device")}</span><span>{t("Status")}</span><span>{t("Trust")}</span><span>{t("Last seen")}</span><span>{t("Data, 24h")}</span></div>
      {filtered.map((device) => <DeviceRow key={device.id} device={device} onSelect={onSelect} showBandwidth />)}
      {!filtered.length && <div className="empty search-empty" role="status"><p>{t("No devices match “{query}”.", { query: query.trim() })}</p><p className="small-note">{t("You can search by name, IP address, MAC address, maker, type, or status such as “trusted”.")}</p><button onClick={() => setQuery("")}>{t("Clear search")}</button></div>}
    </article>
  </section>;
}
