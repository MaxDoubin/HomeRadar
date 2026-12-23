import React, { useEffect, useState } from "react";
import { api } from "../api";
import { deviceName } from "../insights";
import { t } from "../lib/i18n";
import { translateBackend } from "../lib/backendText";

// "How to raise your grade" card for Home.
//
// The steps come from GET /scores/household, the same calculation that produces the
// grade: each action carries { id, title, detail, points_gain, target: { screen,
// device_id } } and the gains add up to the points the home is missing. The appliance
// writes its titles in English, so the known action ids are re-worded here in plain,
// translatable language; an id this version doesn't know is shown as the appliance sent it.

const MAX_SHOWN = 4;

// "Resolve 2 critical alerts" -> 2. The count is only sent inside the title.
const countIn = (text) => { const match = /\d+/.exec(text || ""); return match ? Number(match[0]) : 1; };
const pick = (count, one, many) => t(count === 1 ? one : many, { count });

function wording(action, device) {
  const id = String(action.id || "");
  const count = countIn(action.title);
  // The appliance's own name for the device is the fallback when we don't have its row.
  const sentName = String(action.title || "").replace(/^(Review|Update)\s+/, "");
  const name = device ? deviceName(device) : sentName;
  if (id.startsWith("review-device-")) return [t("Review {name}", { name }), t("Approve it if it's yours, or block it if you don't recognize it.")];
  if (id.startsWith("update-device-")) return [t("Update {name}", { name }), t("Its maker has security holes that attackers are using. Install its latest software update.")];
  switch (id) {
    case "check-attention-devices": return [pick(count, "Check {count}\u00a0device that needs attention", "Check {count}\u00a0devices that need attention"), t("Open each one and follow its advice.")];
    case "resolve-critical-alerts": return [pick(count, "Deal with {count}\u00a0urgent alert", "Deal with {count}\u00a0urgent alerts"), t("Open Alerts to see what happened and what to do.")];
    case "resolve-warning-alerts": return [pick(count, "Go through {count}\u00a0alert", "Go through {count}\u00a0alerts"), t("Check each one and mark the ones you expected as handled.")];
    case "fix-critical-findings": return [pick(count, "Fix {count}\u00a0serious security problem", "Fix {count}\u00a0serious security problems"), t("Open the device to see what to fix.")];
    case "fix-warning-findings": return [pick(count, "Fix {count}\u00a0security warning", "Fix {count}\u00a0security warnings"), t("Open the device and follow the advice shown there.")];
    case "update-cisa-catalog": return [t("Refresh the list of known security holes"), t("The list is more than 30 days old. Refresh it under Security checks.")];
    case "enable-dns": return [t("Turn on website protection"), t("Home Radar can't block dangerous websites while protection is off.")];
    case "point-dns": return [t("Send your devices through Home Radar"), t("Some devices aren't using Home Radar to check websites yet. One change on your router covers nearly all of them.")];
    case "free-mac-then-point-dns": return [t("Let Home Radar through on your Mac, then send your devices through it"), t("Your Mac is holding Home Radar back. Follow the steps under Protection before you change your router.")];
    case "download-blocklists": return [t("Download the blocklists"), t("Home Radar needs its lists of dangerous websites before it can block them.")];
    case "update-blocklists": return [t("Update the blocklists"), t("The lists of dangerous websites are more than 14 days old.")];
    case "more-improvements": return [pick(count, "{count}\u00a0more small improvement", "{count}\u00a0more small improvements"), ""];
    default: return [translateBackend(String(action.title || "")), translateBackend(String(action.detail || ""))];
  }
}

// Where the button takes you. target.screen is one of: devices, alerts, findings,
// vulnerabilities, dns, blocklists, settings. A step about one device opens that device.
function destination(action, device) {
  const screen = action.target?.screen;
  if (device && ["devices", "findings", "vulnerabilities"].includes(screen)) return { device, label: t("Open device") };
  if (action.id === "more-improvements") return null;
  if (screen === "devices" || screen === "findings") return { page: "Devices", label: t("Go to Devices") };
  if (screen === "alerts") return { page: "Alerts", label: t("Go to Alerts") };
  // Protection is where a household sees why filtering is off and finds the router steps.
  // (Appliances before 2.0 sent "settings" for enable-dns.)
  if (screen === "dns" || action.id === "enable-dns") return { page: "Protection", label: t("Go to Protection") };
  if (screen === "blocklists" || screen === "settings") return { page: "Settings", label: t("Go to Settings") };
  // Refreshing the list is done on Home itself, in a card behind a closed line.
  if (action.id === "update-cisa-catalog") return { page: "Overview", section: "security-checks", label: t("Go to Security checks") };
  return null;
}

// Turns the /scores/household answer into rows to show; safe on missing or odd data.
export function gradeActions(grade, devices = []) {
  const list = Array.isArray(grade?.actions) ? grade.actions : [];
  const byId = new Map((Array.isArray(devices) ? devices : []).map((device) => [device?.id, device]));
  return list
    .filter((action) => action && typeof action === "object" && Number(action.points_gain) > 0 && (action.title || action.id))
    .map((action, index) => {
      const deviceId = action.target?.device_id;
      const device = deviceId === null || deviceId === undefined ? null : byId.get(deviceId) || null;
      const [title, detail] = wording(action, device);
      return { id: String(action.id || `action-${index}`), title, detail, points: Number(action.points_gain), go: destination(action, device) };
    })
    .filter((action) => action.title);
}

// `refreshKey` changes whenever the dashboard data that feeds the grade changes, so
// the steps are fetched again after the household acts on one.
export function GradeActions({ devices = [], onNavigate, onSelect, refreshKey, limit = MAX_SHOWN }) {
  const [grade, setGrade] = useState(null);
  useEffect(() => {
    let live = true;
    api("/scores/household").then((result) => { if (live) setGrade(result || null); }).catch(() => { if (live) setGrade(null); });
    return () => { live = false; };
  }, [refreshKey]);

  const all = gradeActions(grade, devices);
  if (!all.length) return null; // loading, unreachable, or nothing left to improve
  const shown = all.slice(0, limit);
  const hidden = all.slice(limit);
  const hiddenPoints = hidden.reduce((sum, action) => sum + action.points, 0);
  const points = (value) => (value === 1 ? t("+{count}\u00a0point", { count: 1 }) : t("+{count}\u00a0points", { count: value }));
  const go = (target) => (target.device ? onSelect?.(target.device) : onNavigate?.(target.page, target.section));
  return <article className="panel grade-actions" data-testid="grade-actions" aria-labelledby="grade-actions-title">
    <header><h2 id="grade-actions-title">{t("How to raise your grade")}</h2></header>
    <p className="subtle">{grade?.state === "getting_started"
      ? t("Start with these steps to get your first grade.")
      : t("Each step adds points to your security score. The biggest gains come first.")}</p>
    <ul className="grade-actions-list">
      {shown.map((action) => <li key={action.id} className="grade-action">
        <em className="grade-action-points">{points(action.points)}</em>
        <span><strong>{action.title}</strong>{action.detail && <small>{action.detail}</small>}
          {action.go && <button className="text-button" onClick={() => go(action.go)} aria-label={`${action.go.label}: ${action.title}`}>{action.go.label}</button>}</span>
      </li>)}
    </ul>
    {hidden.length > 0 && <p className="more-note">{hidden.length === 1
      ? t("{count}\u00a0more step is worth {points} in total.", { count: 1, points: points(hiddenPoints) })
      : t("{count}\u00a0more steps are worth {points} in total.", { count: hidden.length, points: points(hiddenPoints) })}</p>}
  </article>;
}
