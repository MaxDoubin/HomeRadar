import React from "react";
import { Icon } from "../icons";
import { bedtimeWindow } from "../lib/format";

export function BedtimeCard({ bedtime, onOpenDevice }) {
  const devices = bedtime?.devices;
  return <article className="panel bedtime-card" data-testid="bedtime-card">
    <header><h2>Bedtime</h2></header>
    {!bedtime && <p className="empty">Checking schedules…</p>}
    {devices && !devices.length && <p className="empty">No bedtimes yet. Open a device to give it one, like 9:00 PM to 7:00 AM for a kid's tablet.</p>}
    {devices?.map((entry) => <button key={entry.device_id} className="bedtime-row" onClick={() => onOpenDevice?.(entry.device_id)}>
      <span className={`bedtime-icon${entry.active_now ? " active" : ""}`}><Icon name="moon" /></span>
      <span>
        <strong>{entry.name}</strong>
        <small className={entry.schedule_valid === false ? "warn-text" : ""}>{entry.summary}</small>
        {entry.internet_enabled !== false && entry.schedule_valid !== false && bedtimeWindow(entry.block_start, entry.block_end) && <small>Every night, {bedtimeWindow(entry.block_start, entry.block_end)}</small>}
      </span>
      {entry.active_now && <span className="status pending">Offline now</span>}
    </button>)}
  </article>;
}
