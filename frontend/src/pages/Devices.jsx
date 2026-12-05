import React, { useState } from "react";
import { Icon } from "../icons";
import { deviceName, deviceTypeLabel, plural } from "../insights";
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
      <div><h1>Devices</h1><p className="subtle">{plural(devices.length, "device")} on your network{pending ? `, ${pending} waiting for your review` : ""}.</p></div>
      <button className="primary" onClick={onScan} disabled={busy}><Icon name="scan" />{busy ? "Scanning…" : "Scan network"}</button>
    </div>
    <div className="search"><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search name, IP, MAC, vendor, or type…" aria-label="Search devices" /><span>{plural(filtered.length, "result")}</span></div>
    <article className="panel devices-panel full">
      <div className="list-head wide"><span>Device</span><span>Status</span><span>Trust</span><span>Last seen</span><span>Data, 24h</span></div>
      {filtered.map((device) => <DeviceRow key={device.id} device={device} onSelect={onSelect} showBandwidth />)}
      {!filtered.length && <div className="empty search-empty" role="status"><p>No devices match “{query.trim()}”.</p><p className="small-note">You can search by name, IP address, MAC address, maker, type, or status such as “trusted”.</p><button onClick={() => setQuery("")}>Clear search</button></div>}
    </article>
  </section>;
}
