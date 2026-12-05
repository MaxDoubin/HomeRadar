import { t } from "./i18n";
import { localeFor } from "./format";

const NAIVE_STAMP = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;
// Clock drift between the appliance and this device up to this long still reads "just now".
const SKEW_TOLERANCE_SECONDS = 300;
const WEEK_SECONDS = 7 * 86400;

// Parses a server timestamp. SQLite-style "YYYY-MM-DD HH:MM:SS" (no zone) is
// UTC and not every browser accepts the space, so normalise before parsing.
// Returns a Date, or null when the value cannot be read as a date.
export function parseTimestamp(value) {
  if (value == null || value === "") return null;
  let input = value;
  if (typeof input === "string") {
    input = input.trim();
    if (NAIVE_STAMP.test(input)) input = `${input.replace(" ", "T")}Z`;
  }
  const date = value instanceof Date ? value : new Date(input);
  return Number.isNaN(date.getTime()) ? null : date;
}

function span(seconds) {
  if (seconds < 3600) return t("{count}m", { count: Math.max(1, Math.floor(seconds / 60)) });
  if (seconds < 86400) return t("{count}h", { count: Math.floor(seconds / 3600) });
  return t("{count}d", { count: Math.floor(seconds / 86400) });
}

export function timeAgo(value, now = Date.now()) {
  if (value == null || value === "") return t("never");
  const date = parseTimestamp(value);
  if (!date) return t("unknown");
  const seconds = (now - date.getTime()) / 1000;
  if (seconds < -SKEW_TOLERANCE_SECONDS) {
    // Well in the future: the clocks disagree, so say so instead of pretending it just happened.
    return -seconds > WEEK_SECONDS ? date.toLocaleDateString(localeFor(), { month: "short", day: "numeric", year: "numeric" }) : t("in {span}", { span: span(-seconds) });
  }
  if (seconds < 60) return t("just now");
  if (seconds > WEEK_SECONDS) return date.toLocaleDateString(localeFor(), { month: "short", day: "numeric", year: date.getFullYear() === new Date(now).getFullYear() ? undefined : "numeric" });
  return t("{span} ago", { span: span(seconds) });
}
