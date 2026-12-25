import { useEffect, useRef, useState } from "react";
import { translateBackend } from "../lib/backendText";
import { t } from "../lib/i18n";

export const FRESH_MS = 8000;

// Watches the alert list and reports what is genuinely new since the page loaded:
// - freshAlertIds: ids highlighted for FRESH_MS each. Every id has its own timer held in
//   a ref, so the ~3s websocket snapshots (which re-run the effect) never cancel an expiry.
// - announcement: text for a persistent aria-live region ("New alert: ...").
// - one browser notification per burst (not one per alert), only when the household
//   turned notifications on.
export function useAlertTracking(alerts, notificationsEnabled) {
  const [freshAlertIds, setFreshAlertIds] = useState(() => new Set());
  const [announcement, setAnnouncement] = useState("");
  const seen = useRef(new Set());
  const initialized = useRef(false);
  const timers = useRef(new Map());
  const enabled = useRef(notificationsEnabled);
  useEffect(() => { enabled.current = notificationsEnabled; });

  useEffect(() => {
    const pending = timers.current;
    return () => { pending.forEach(clearTimeout); pending.clear(); };
  }, []);

  useEffect(() => {
    if (!alerts) return; // still the pre-fetch placeholder, not real data yet
    const fresh = [];
    for (const alert of alerts) {
      if (initialized.current && !seen.current.has(alert.id)) fresh.push(alert);
      seen.current.add(alert.id);
    }
    initialized.current = true;
    if (!fresh.length) return;

    setFreshAlertIds((current) => new Set([...current, ...fresh.map((alert) => alert.id)]));
    const titles = fresh.map((alert) => translateBackend(alert.title, alert.device));
    const several = { count: fresh.length, titles: titles.slice(0, 3).join(", ") };
    setAnnouncement(fresh.length === 1 ? t("New alert: {title}", { title: titles[0] })
      : fresh.length > 3 ? t("{count} new alerts: {titles}, and more", several)
      : t("{count} new alerts: {titles}", several));
    for (const alert of fresh) {
      const timer = setTimeout(() => {
        timers.current.delete(alert.id);
        setFreshAlertIds((current) => {
          const next = new Set(current);
          next.delete(alert.id);
          return next;
        });
        if (!timers.current.size) setAnnouncement("");
      }, FRESH_MS);
      timers.current.set(alert.id, timer);
    }

    if (enabled.current && typeof Notification !== "undefined" && Notification.permission === "granted") {
      try {
        if (fresh.length === 1) {
          new Notification(`Home Radar: ${titles[0]}`, { body: translateBackend(fresh[0].description, fresh[0].device) || t("Open the dashboard for details."), tag: "homeradar-alerts" });
        } else {
          new Notification(t("Home Radar: {count} new alerts", { count: fresh.length }), { body: titles.slice(0, 3).join("\n"), tag: "homeradar-alerts" });
        }
      } catch {
        // Some webviews expose Notification but refuse to construct it.
      }
    }
  }, [alerts]);

  return { freshAlertIds, announcement };
}
