import React, { useState } from "react";
import { Icon } from "../icons";
import { plural } from "../insights";
import { DeviceRow } from "../components/DeviceRow";

export function Devices({ devices, onSelect, onScan, busy }) {
  const [query, setQuery] = useState("");
  const filtered = devices.filter((d) => JSON.stringify(d).toLowerCase().includes(query.toLowerCase()));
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
      {!filtered.length && <p className="empty">No devices match “{query}”.</p>}
    </article>
  </section>;
}
