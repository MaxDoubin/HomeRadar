import { formatClock } from "../insights";
import { getLanguage, t } from "./i18n";

// Locale for dates and numbers in the current interface language (undefined = browser default).
export function localeFor() {
  return getLanguage() === "es" ? "es-US" : undefined;
}

export function bedtimeWindow(start, end) {
  const from = formatClock(start);
  const to = formatClock(end);
  return from && to ? t("{from} to {to}", { from, to }) : "";
}

export function catalogDate(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString(localeFor(), { month: "short", day: "numeric", year: "numeric" });
}

// One calm, plain-English sentence for any failed request. Never shows "Failed to
// fetch" or "Request failed (500)" to a family member.
export function friendlyError(err, fallback = t("Something went wrong. Please try again.")) {
  if (!err) return fallback;
  const message = typeof err === "string" ? err : err.message || "";
  if (err.status === 0 || (err.name === "TypeError" && /fetch|network|load failed/i.test(message))) {
    return t("Can't reach Home Radar. Check that it is running and that you're on the same network.");
  }
  if (!message || /^Request failed \(\d+\)$/.test(message) || /^failed to fetch$/i.test(message)) {
    return err.status >= 500 ? t("Home Radar had a problem. Try again in a moment.") : fallback;
  }
  return t(message); // a sentence from the server, when it has a translation
}
