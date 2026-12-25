import { api } from "../api";

// Thin wrappers over the activity timeline endpoints so pages and cards share one set of URLs.
export function fetchTimeline({ kind, before, limit = 30 } = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (kind && kind !== "all") params.set("kind", kind);
  if (before) params.set("before", before);
  return api(`/timeline?${params.toString()}`);
}

export const fetchWeeklySummary = () => api("/timeline/weekly-summary");
export const fetchImpact = () => api("/impact");
