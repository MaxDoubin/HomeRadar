import React from "react";
import { t } from "../lib/i18n";

export function ActivityChart({ timeline = [] }) {
  if (!timeline.length) return <p className="chart-empty">{t("No DNS activity yet. Home Radar starts counting once it's your network's DNS server.")}</p>;
  const max = Math.max(1, ...timeline.map((point) => point.queries || 0));
  const width = 100 / timeline.length;
  return <svg className="activity-chart" viewBox="0 0 100 40" preserveAspectRatio="none" role="img" aria-label={t("Requests per hour, with blocked requests highlighted")}>
    <line className="baseline" x1="0" x2="100" y1="40" y2="40" />
    {timeline.map((point, index) => {
      const total = ((point.queries || 0) / max) * 38;
      const blocked = ((point.blocked || 0) / max) * 38;
      return <g key={index}>
        <rect className="bar" x={index * width + width * 0.18} width={width * 0.64} y={40 - total} height={total} />
        {blocked > 0 && <rect className="bar blocked" x={index * width + width * 0.18} width={width * 0.64} y={40 - blocked} height={blocked} />}
      </g>;
    })}
  </svg>;
}
