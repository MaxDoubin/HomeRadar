import { formatClock } from "../insights";

export function bedtimeWindow(start, end) {
  const from = formatClock(start);
  const to = formatClock(end);
  return from && to ? `${from} to ${to}` : "";
}

export function catalogDate(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}
