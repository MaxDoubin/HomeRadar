import { clockRange, clockTime, endSentence } from "./clock";
import { entryName } from "../insights";
import { t, tc } from "./i18n";

// Says what GET /bedtime knows about one device, in the reader's language. The backend's
// own `summary` is an English sentence, so the words are built here from its data.

export const wallClock = (stamp) => (/^\d{4}-\d{2}-\d{2}T/.test(String(stamp || "")) ? String(stamp).slice(11, 16) : "");

// "until 7:00 AM": Spanish says "hasta las 7:00", but "hasta la 1:00".
export const atTime = (time) => (/^1:/.test(time) ? tc("one o'clock", "{time}", { time }) : tc("o'clock", "{time}", { time }));

// The schedule itself: ["Every night, 8:30 PM to 7:00 AM"], or one line each for school
// nights and weekends when they differ.
export function bedtimeNights(entry) {
  const nights = Array.isArray(entry?.nights) ? entry.nights : [{ when: "every", start: entry?.block_start, end: entry?.block_end }];
  return nights.map(({ when, start, end }) => {
    const window = clockRange(start, end);
    if (!window) return "";
    if (when === "school") return t("School nights, {window}", { window });
    if (when === "weekend") return t("Weekends, {window}", { window });
    return t("Every night, {window}", { window });
  }).filter(Boolean);
}

// The end of a pause, in words. The appliance writes it with the household's own clock, like
// the bedtimes beside it, so a phone set to another time zone shows the same time everywhere.
export function pausedUntil(stamp) {
  const time = clockTime(wallClock(stamp));
  return time ? t("Internet paused until {time}", { time: atTime(time) }) : t("Internet paused until you resume");
}

export const bedtimeBroken = (entry) => entry?.schedule_valid === false;

// What is happening right now, or "" when the schedule alone says it all.
// Times come with the household's own clock, so they are read as written.
export function bedtimeNow(entry) {
  if (!entry) return "";
  // Switched off by hand: a timed pause that runs out in the meantime doesn't bring it back.
  if (entry.internet_enabled === false) return pausedUntil(null);
  // A pause without an end: the backend only says so in its summary.
  if (entry.paused_until || (entry.active_now && entry.summary === "Internet paused")) return pausedUntil(entry.paused_until);
  if (bedtimeBroken(entry)) {
    return entry.block_start && String(entry.block_start).slice(0, 5) === String(entry.block_end).slice(0, 5)
      ? t("This bedtime isn't working: it starts and ends at the same time.")
      : t("This bedtime isn't working: check its times.");
  }
  if (!entry.active_now) return "";
  const time = clockTime(wallClock(entry.next_change_at) || String(entry.block_end || ""));
  // The device stays on the Wi-Fi and always-allowed websites open, so it isn't "offline".
  return time ? t("Bedtime until {time}", { time: atTime(time) }) : t("Bedtime now");
}

// One line for the report card.
export function bedtimeSentence(entry) {
  const name = entryName(entry);
  const now = bedtimeBroken(entry) || entry.internet_enabled === false ? bedtimeNow(entry) : "";
  const nights = Array.isArray(entry.nights) ? entry.nights : [{ when: "every", start: entry.block_start, end: entry.block_end }];
  const window = (when) => { const night = nights.find((item) => item.when === when); return night ? clockRange(night.start, night.end) : ""; };
  const [every, school, weekend] = [window("every"), window("school"), window("weekend")];
  if (!now && every) return endSentence(t("Bedtime for {name}: every night, {window}.", { name, window: every }));
  if (!now && school && weekend) return t("Bedtime for {name}: {school} on school nights, {weekend} on weekends.", { name, school, weekend });
  if (!now && school) return t("Bedtime for {name}: {window} on school nights.", { name, window: school });
  if (!now && weekend) return t("Bedtime for {name}: {window} on weekends.", { name, window: weekend });
  return endSentence(`${name}: ${now || bedtimeNow(entry)}`);
}
