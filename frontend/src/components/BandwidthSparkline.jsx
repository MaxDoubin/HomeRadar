import React from "react";
import { t } from "../lib/i18n";

export function BandwidthSparkline({ buckets }) {
  if (!buckets) return <small className="subtle">…</small>;
  let totals = buckets.map((b) => (b.bytes_sent || 0) + (b.bytes_received || 0));
  if (!totals.some((value) => value > 0)) return <small className="subtle">{t("No traffic")}</small>;
  // A single hourly bucket can't draw a line on its own -- lead in from zero
  // so the one real data point still renders as a visible rise, not nothing.
  if (totals.length === 1) totals = [0, ...totals];
  const max = Math.max(1, ...totals);
  const points = totals.map((value, index) => `${index * (100 / Math.max(1, totals.length - 1))},${20 - (value / max) * 18}`).join(" ");
  return <svg className="sparkline" viewBox="0 0 100 20" preserveAspectRatio="none" aria-hidden="true">
    <line className="sparkline-base" x1="0" x2="100" y1="19.5" y2="19.5" vectorEffect="non-scaling-stroke" />
    <polyline points={points} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
  </svg>;
}
