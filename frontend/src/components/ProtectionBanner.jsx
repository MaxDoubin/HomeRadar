import React, { useEffect, useState } from "react";
import { Icon } from "../icons";
import { t } from "../lib/i18n";
import { addressMoved, addressWaiting, getProtectionStatus, macHoldsBack } from "../lib/protectionApi";
import { tServer } from "../lib/backendText";

// Something is wrong with Home Radar itself, so the count of devices would miss the point:
// the filter isn't running, the network is gone, or no device has found the new address yet.
const broken = (status) => status.level !== "off" && Boolean(status.headline)
  && (status.dns?.listening === false || status.address?.state === "no_network" || Boolean(addressWaiting(status)));

export function bannerMessage(status) {
  if (macHoldsBack(status)) return tServer(status.headline);
  if (addressMoved(status)) return status.address.other_network
    ? t("Home Radar is on a different network than before.")
    : t("Home Radar's address changed, so websites may not open at home.");
  if (broken(status)) return tServer(status.headline);
  const total = status.total_devices || 0;
  const covered = status.protected_devices || 0;
  if (status.level === "off") return t("Protection is turned off, so Home Radar isn't blocking anything.");
  if (total > 0 && covered < total) {
    const missing = total - covered;
    const vars = { covered, total, missing };
    const first = total === 1 ? t("{covered} of {total}\u00a0device is protected.", vars)
      : covered === 1 ? t("{covered} of {total}\u00a0devices is protected.", vars)
      : t("{covered} of {total}\u00a0devices are protected.", vars);
    return `${first} ${missing === 1 ? t("1 device isn't protected yet.") : t("{missing} devices aren't protected yet.", vars)}`;
  }
  return t("Home Radar isn't protecting your devices yet.");
}

// Compact notice for Home. Shows nothing while loading, on error, or when everything is protected.
// Pass `status` (even null or undefined-while-loading via `controlled`) to share one
// GET /protection/status answer with the rest of the page instead of fetching it again.
export function ProtectionBanner({ onNavigate, status: provided, controlled = provided !== undefined }) {
  const [fetched, setFetched] = useState(null);
  useEffect(() => {
    if (controlled) return undefined;
    let cancelled = false;
    getProtectionStatus().then((result) => { if (!cancelled) setFetched(result); }).catch(() => {});
    return () => { cancelled = true; };
  }, [controlled]);
  const status = controlled ? provided : fetched;
  if (!status || !["off", "unprotected", "partial"].includes(status.level)) return null;
  const moved = addressMoved(status);
  const held = macHoldsBack(status);
  const fix = held || moved || addressWaiting(status)?.overdue;
  const urgent = held ? status.lan_access.in_use : moved && !status.address.other_network;
  return <aside className={`protection-banner ${urgent ? "moved" : status.level}`} aria-label={t("Protection status")} data-testid="protection-banner">
    <Icon name="shield" />
    <p>{bannerMessage(status)}</p>
    <button className="primary" onClick={() => onNavigate?.("Protection")}>{fix ? t("See how to fix it") : status.level === "off" || broken(status) ? t("Review protection") : t("Finish setup")}</button>
  </aside>;
}
