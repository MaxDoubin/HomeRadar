import React, { useEffect, useState } from "react";
import { Icon } from "../icons";
import { plural } from "../insights";
import { t } from "../lib/i18n";
import { getProtectionStatus } from "../lib/protectionApi";

export function bannerMessage(status) {
  const total = status.total_devices || 0;
  const covered = status.protected_devices || 0;
  if (status.level === "off") return t("Protection is turned off, so Home Radar isn't blocking anything.");
  if (total > 0 && covered < total) {
    const missing = total - covered;
    const devices = plural(total, "device");
    const first = covered === 1 ? t("{covered} of {devices} is protected.", { covered, devices }) : t("{covered} of {devices} are protected.", { covered, devices });
    const second = missing === 1 ? t("1 device isn't protected yet.") : t("{missing} devices aren't protected yet.", { missing });
    return `${first} ${second}`;
  }
  return t("Home Radar isn't protecting your devices yet.");
}

// Compact notice for Home. Shows nothing while loading, on error, or when everything is protected.
export function ProtectionBanner({ onNavigate, status: provided }) {
  const [status, setStatus] = useState(provided || null);
  useEffect(() => {
    if (provided) { setStatus(provided); return undefined; }
    let cancelled = false;
    getProtectionStatus().then((result) => { if (!cancelled) setStatus(result); }).catch(() => {});
    return () => { cancelled = true; };
  }, [provided]);
  if (!status || !["off", "unprotected", "partial"].includes(status.level)) return null;
  return <aside className={`protection-banner ${status.level}`} aria-label={t("Protection status")} data-testid="protection-banner">
    <Icon name="shield" />
    <p>{bannerMessage(status)}</p>
    <button className="primary" onClick={() => onNavigate?.("Protection")}>{status.level === "off" ? t("Review protection") : t("Finish setup")}</button>
  </aside>;
}
