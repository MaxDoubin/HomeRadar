import React, { useEffect, useState } from "react";
import { Icon } from "../icons";
import { plural } from "../insights";
import { getProtectionStatus } from "../lib/protectionApi";

export function bannerMessage(status) {
  const total = status.total_devices || 0;
  const covered = status.protected_devices || 0;
  if (status.level === "off") return "Protection is turned off, so Home Radar isn't blocking anything.";
  if (total > 0 && covered < total) {
    const missing = total - covered;
    return `${covered} of ${plural(total, "device")} ${covered === 1 ? "is" : "are"} protected. ${missing === 1 ? "1 device isn't" : `${missing} devices aren't`} protected yet.`;
  }
  return "Home Radar isn't protecting your devices yet.";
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
  return <aside className={`protection-banner ${status.level}`} aria-label="Protection status" data-testid="protection-banner">
    <Icon name="shield" />
    <p>{bannerMessage(status)}</p>
    <button className="primary" onClick={() => onNavigate?.("Protection")}>{status.level === "off" ? "Review protection" : "Finish setup"}</button>
  </aside>;
}
