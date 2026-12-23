import React from "react";
import { Icon } from "../icons";
import { translateBackend } from "../lib/backendText";
import { t } from "../lib/i18n";
import { entryName } from "../insights";
import { bedtimeRange } from "./clock";

export function BedtimeCard({ bedtime, onOpenDevice }) {
  const devices = bedtime?.devices;
  return <article className="panel bedtime-card" data-testid="bedtime-card">
    <header><h2>{t("Bedtime")}</h2></header>
    {!bedtime && <p className="empty">{t("Checking schedules…")}</p>}
    {devices && !devices.length && <p className="empty">{t("No bedtimes yet. Open a device to give it one, like 9:00 PM to 7:00 AM for a kid's tablet.")}</p>}
    {devices?.map((entry) => <button key={entry.device_id} className="bedtime-row" onClick={() => onOpenDevice?.(entry.device_id)}>
      <span className={`bedtime-icon${entry.active_now ? " active" : ""}`}><Icon name="moon" /></span>
      <span>
        <strong>{entryName(entry)}</strong>
        <small className={entry.schedule_valid === false ? "warn-text" : ""}>{translateBackend(entry.summary, entry)}</small>
        {entry.internet_enabled !== false && entry.schedule_valid !== false && bedtimeRange(entry.block_start, entry.block_end) && <small>{t("Every night, {window}", { window: bedtimeRange(entry.block_start, entry.block_end) })}</small>}
      </span>
      {entry.active_now && <span className="status pending">{entry.internet_enabled === false || entry.paused_until ? t("Paused now") : t("Bedtime now")}</span>}
    </button>)}
  </article>;
}
