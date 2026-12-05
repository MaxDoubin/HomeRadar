import React from "react";
import { getLanguage, t } from "../lib/i18n";

export function hourLabel(hour) {
  if (getLanguage() !== "en") return new Date(2000, 0, 1, hour).toLocaleTimeString("es-US", { hour: "numeric" });
  if (hour === 0) return "12 AM";
  if (hour === 12) return "12 PM";
  return hour < 12 ? `${hour} AM` : `${hour - 12} PM`;
}

export function HabitProfile({ hours = [], highlightHour = null }) {
  const values = hours.length === 24 ? hours : Array(24).fill(0);
  const max = Math.max(1e-9, ...values);
  return <div className="habit-profile">
    <div className="habit-bars" role="img" aria-label={highlightHour != null ? t("Typical activity by hour of day. This event happened at {hour}.", { hour: hourLabel(highlightHour) }) : t("Typical activity by hour of day")}>
      {values.map((value, hour) => <span key={hour} className={hour === highlightHour ? "now" : ""} style={{ height: `${Math.max(4, (value / max) * 100)}%` }} title={hourLabel(hour)} />)}
    </div>
    <div className="habit-axis">{[0, 6, 12, 18, 0].map((hour, index) => <span key={index}>{hourLabel(hour)}</span>)}</div>
  </div>;
}
