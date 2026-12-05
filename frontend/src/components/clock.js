import { getLanguage, t } from "../lib/i18n";
import { formatClock } from "../insights";

// "21:00" -> "9:00 PM" in English, es-US clock style in Spanish. "" for anything that isn't a time.
export function clockLabel(value) {
  if (getLanguage() === "en") return formatClock(value);
  const match = /^(\d{1,2}):(\d{2})/.exec(String(value || ""));
  if (!match || Number(match[1]) > 23 || Number(match[2]) > 59) return "";
  return new Date(2000, 0, 1, Number(match[1]), Number(match[2])).toLocaleTimeString("es-US", { hour: "numeric", minute: "2-digit" });
}

export function bedtimeRange(start, end) {
  const from = clockLabel(start);
  const to = clockLabel(end);
  return from && to ? t("{from} to {to}", { from, to }) : "";
}
