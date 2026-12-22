import { getLanguage, t } from "./i18n";

// The one place that decides how times, dates and numbers look, so a bedtime reads the
// same on Home, on a family card, in the device panel and on paper. Times follow the
// language of the page: "8:30 PM" in English, "8:30 p. m." in Spanish.

// Locale for dates and numbers. English follows the browser's own English when it has
// one; a browser set to another language must not put its month names on an English page.
export function localeFor() {
  if (getLanguage() === "es") return "es-US";
  const own = typeof navigator !== "undefined" ? String(navigator.language || "") : "";
  return /^en\b/i.test(own) ? own : "en-US";
}

// Written out here rather than left to the browser: browsers disagree about the space and
// the dots in "p. m.". The space inside a time never breaks across two lines.
const halfDay = (hour) => (hour < 12 ? t("AM") : t("PM"));
const unbroken = (text) => text.replace(/\s/g, "\u00a0");

// "20:30", "20:30:00" or a Date -> "8:30 PM". "" for anything that isn't a time.
export function clockTime(value) {
  let text = value;
  if (value instanceof Date) text = Number.isNaN(value.getTime()) ? "" : `${value.getHours()}:${String(value.getMinutes()).padStart(2, "0")}`;
  const match = /^(\d{1,2}):(\d{2})/.exec(String(text ?? ""));
  if (!match) return "";
  const hour = Number(match[1]);
  if (hour > 23 || Number(match[2]) > 59) return "";
  return unbroken(`${hour % 12 || 12}:${match[2]} ${halfDay(hour)}`);
}

// 21 -> "9 PM", for chart axes.
export function hourLabel(hour) {
  return unbroken(`${hour % 12 || 12} ${halfDay(hour)}`);
}

// "20:30", "07:00" -> "8:30 PM to 7:00 AM". "" unless both are times.
export function clockRange(start, end) {
  const from = clockTime(start);
  const to = clockTime(end);
  return from && to ? t("{from} to {to}", { from, to }) : "";
}

// Ends a sentence once: "… a 7:00 a. m." already ends in a full stop.
export function endSentence(text) {
  return text.replace(/\.*$/, ".");
}

// A date with its time: "Tue, Dec 22, 8:30 PM". `options` picks the date part.
export function dateTimeLabel(date, options = { month: "short", day: "numeric", year: "numeric" }) {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) return "";
  return `${date.toLocaleDateString(localeFor(), options)}, ${clockTime(date)}`;
}

// 1756 -> "1,756".
export function formatNumber(value) {
  return (Number(value) || 0).toLocaleString(localeFor());
}
