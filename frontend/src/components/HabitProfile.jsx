import React from "react";

export function hourLabel(hour) {
  if (hour === 0) return "12 AM";
  if (hour === 12) return "12 PM";
  return hour < 12 ? `${hour} AM` : `${hour - 12} PM`;
}

export function HabitProfile({ hours = [], highlightHour = null }) {
  const values = hours.length === 24 ? hours : Array(24).fill(0);
  const max = Math.max(1e-9, ...values);
  return <div className="habit-profile">
    <div className="habit-bars" role="img" aria-label={highlightHour != null ? `Typical activity by hour of day. This event happened at ${hourLabel(highlightHour)}.` : "Typical activity by hour of day"}>
      {values.map((value, hour) => <span key={hour} className={hour === highlightHour ? "now" : ""} style={{ height: `${Math.max(4, (value / max) * 100)}%` }} title={hourLabel(hour)} />)}
    </div>
    <div className="habit-axis"><span>12 AM</span><span>6 AM</span><span>12 PM</span><span>6 PM</span><span>12 AM</span></div>
  </div>;
}
