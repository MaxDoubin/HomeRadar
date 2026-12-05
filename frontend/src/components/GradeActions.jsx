import React from "react";
import { t } from "../lib/i18n";

// "How to raise your grade" card for Home.
//
// The dashboard may one day send its own list (data.household.actions, data.grade.actions
// or a data.household.breakdown of where points were lost). Until then, and whenever those
// fields are missing or malformed, the card works out simple steps from what is on screen.

const SCREENS = {
  devices: "Devices", device: "Devices",
  alerts: "Alerts", alert: "Alerts", threats: "Alerts",
  protection: "Protection", dns: "Protection", blocking: "Protection",
  privacy: "Privacy", settings: "Settings", live: "Live", timeline: "Timeline",
};
const BUTTON_LABELS = {
  Devices: "Go to Devices", Alerts: "Go to Alerts", Protection: "Go to Protection",
  Privacy: "Go to Privacy", Settings: "Go to Settings", Live: "Go to Live", Timeline: "Go to Timeline",
};

const text = (value) => (typeof value === "string" && value.trim() ? value.trim() : "");
const number = (value) => (Number.isFinite(Number(value)) && value !== null && value !== "" && typeof value !== "boolean" ? Number(value) : null);
const screenFor = (value) => SCREENS[text(value).toLowerCase()] || null;
const list = (value) => {
  if (Array.isArray(value)) return value;
  if (value && typeof value === "object") return Object.entries(value).map(([key, item]) => (item && typeof item === "object" ? { key, ...item } : { key, points: item }));
  return [];
};

function fromServerAction(item, index) {
  if (typeof item === "string") return text(item) ? { id: `a${index}`, label: text(item), points: null, screen: null } : null;
  if (!item || typeof item !== "object") return null;
  if (item.done === true || item.completed === true) return null;
  const label = text(item.label) || text(item.title) || text(item.text) || text(item.action) || text(item.description);
  if (!label) return null;
  const points = number(item.points ?? item.gain ?? item.value);
  return {
    id: text(item.id) || text(item.key) || `a${index}`,
    label,
    detail: label === text(item.description) ? "" : text(item.description) || text(item.detail),
    points: points === null ? null : Math.abs(points),
    screen: screenFor(item.screen ?? item.target ?? item.page ?? item.view ?? item.key ?? item.id),
  };
}

// A breakdown row is only an action when it shows points that could be won back.
function fromBreakdown(item, index) {
  if (!item || typeof item !== "object") return null;
  const label = text(item.action) || text(item.label) || text(item.title) || text(item.name) || text(item.key);
  if (!label) return null;
  const points = number(item.points ?? item.score);
  const max = number(item.max ?? item.max_points ?? item.out_of);
  let lost = number(item.lost ?? item.penalty ?? item.deduction);
  if (lost === null && points !== null && max !== null) lost = max - points;
  if (lost === null && points !== null && points < 0) lost = -points;
  lost = lost === null ? 0 : Math.abs(lost);
  if (lost <= 0) return null;
  return { id: text(item.id) || text(item.key) || `b${index}`, label, detail: text(item.detail) || text(item.description), points: lost, screen: screenFor(item.screen ?? item.target ?? item.key ?? item.id ?? item.name) };
}

function derived(data) {
  const devices = Array.isArray(data.devices) ? data.devices : [];
  const alerts = Array.isArray(data.alerts) ? data.alerts : [];
  const actions = [];
  const threats = alerts.filter((alert) => alert && (alert.severity === "critical" || alert.severity === "danger")).length;
  const others = alerts.length - threats;
  if (threats > 0) actions.push({ id: "threats", label: threats === 1 ? t("Deal with {count}\u00a0threat alert", { count: 1 }) : t("Deal with {count}\u00a0threat alerts", { count: threats }), points: null, screen: "Alerts" });
  else if (others > 0) actions.push({ id: "alerts", label: others === 1 ? t("Review {count}\u00a0open alert", { count: 1 }) : t("Review {count}\u00a0open alerts", { count: others }), points: null, screen: "Alerts" });
  const pending = devices.filter((device) => device && device.is_authorized !== 1 && device.is_authorized !== 2).length;
  if (pending > 0) actions.push({ id: "devices", label: pending === 1 ? t("Review {count}\u00a0new device", { count: 1 }) : t("Review {count}\u00a0new devices", { count: pending }), points: null, screen: "Devices" });
  const level = text(data.protection?.level) || text(data.status?.protection_level) || text(data.household?.protection_level);
  if (level.toLowerCase() === "off" || data.protection?.enabled === false) actions.push({ id: "protection", label: t("Turn protection back on"), points: null, screen: "Protection" });
  return actions;
}

export function gradeActions(data) {
  const safe = data && typeof data === "object" ? data : {};
  const provided = [safe.household?.actions, safe.grade?.actions, safe.status?.grade_actions].find((value) => list(value).length > 0);
  let actions = list(provided).map(fromServerAction).filter(Boolean);
  if (!actions.length) actions = list(safe.household?.breakdown ?? safe.grade?.breakdown).map(fromBreakdown).filter(Boolean);
  if (actions.length) return actions.sort((a, b) => (b.points || 0) - (a.points || 0));
  return derived(safe);
}

export function GradeActions({ data, onNavigate, limit = 4 }) {
  const actions = gradeActions(data).slice(0, limit);
  if (!actions.length) return null;
  return <article className="panel grade-actions" data-testid="grade-actions">
    <header><h2>{t("How to raise your grade")}</h2></header>
    <ul className="grade-actions-list">
      {actions.map((action) => <li key={action.id} className="grade-action">
        <span><strong>{t(action.label)}</strong>{action.detail && <small>{t(action.detail)}</small>}</span>
        {action.points > 0 && <em className="grade-action-points">{action.points === 1 ? t("+{count}\u00a0point", { count: 1 }) : t("+{count}\u00a0points", { count: action.points })}</em>}
        {action.screen && onNavigate && <button className="text-button" onClick={() => onNavigate(action.screen)}>{t(BUTTON_LABELS[action.screen])}</button>}
      </li>)}
    </ul>
  </article>;
}
