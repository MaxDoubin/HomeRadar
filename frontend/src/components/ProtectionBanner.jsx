import React, { useEffect, useState } from "react";
import { Icon } from "../icons";
import { t } from "../lib/i18n";
import { getProtectionStatus } from "../lib/protectionApi";

export function bannerMessage(status) {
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
  return <aside className={`protection-banner ${status.level}`} aria-label={t("Protection status")} data-testid="protection-banner">
    <Icon name="shield" />
    <p>{bannerMessage(status)}</p>
    <button className="primary" onClick={() => onNavigate?.("Protection")}>{status.level === "off" ? t("Review protection") : t("Finish setup")}</button>
  </aside>;
}
