import React from "react";
import { Icon } from "../icons";
import { t } from "../lib/i18n";
import { bedtimeBroken, bedtimeNights, bedtimeNow } from "../lib/bedtime";
import { entryName } from "../insights";

export function BedtimeCard({ bedtime, failed = false, onOpenDevice }) {
  const devices = bedtime?.devices;
  return <article className="panel bedtime-card" data-testid="bedtime-card">
    <header><h2>{t("Bedtime")}</h2></header>
    {!bedtime && <p className="empty">{failed ? t("We couldn't load the bedtimes right now.") : t("Checking schedules…")}</p>}
    {devices && !devices.length && <p className="empty">{t("No bedtimes yet. Open a device to give it one, like 9:00 PM to 7:00 AM for a kid's tablet.")}</p>}
    {devices?.map((entry) => { const now = bedtimeNow(entry); return <button key={entry.device_id} className="bedtime-row" onClick={() => onOpenDevice?.(entry.device_id)}>
      <span className={`bedtime-icon${entry.active_now ? " active" : ""}`}><Icon name="moon" /></span>
      <span>
        <strong>{entryName(entry)}</strong>
        {now && (entry.active_now ? <span className="status pending">{now}</span> : <small className={bedtimeBroken(entry) ? "warn-text" : undefined}>{now}</small>)}
        {!bedtimeBroken(entry) && bedtimeNights(entry).map((line) => <small key={line}>{line}</small>)}
      </span>
    </button>; })}
  </article>;
}
