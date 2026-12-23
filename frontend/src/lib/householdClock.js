import { parseTimestamp } from "./time";

// Times about the family's rules are shown as the clock in their kitchen shows them, whatever
// this browser's clock is set to: an old laptop often runs on UTC, a parent travels. GET
// /bedtime says which clock that is: { timezone, timezone_source, now }.

const OWN_OFFSET = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}).*[+-](?!00:?00$)\d{2}:?\d{2}$/;
const two = (value) => String(value).padStart(2, "0");

function inZone(date, zone) {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: zone, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).formatToParts(date);
  const { year, month, day, hour, minute } = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return `${year}-${month}-${day}T${hour}:${minute}`;
}

// { zone, offset }: the name of the time zone, or only the minutes from UTC when the household
// follows the system clock, whose short name ("CST") can mean several places. null: not known.
export function readClock(answer) {
  const offset = /([+-])(\d{2}):?(\d{2})$/.exec(String(answer?.now || ""));
  let zone = answer?.timezone_source === "system" ? "" : String(answer?.timezone || "");
  try { if (zone) inZone(new Date(), zone); } catch { zone = ""; }
  if (!zone && !offset) return null;
  return { zone, offset: offset ? Number(`${offset[1]}1`) * (Number(offset[2]) * 60 + Number(offset[3])) : null };
}

// A stamp written with an offset of its own is on the household's clock already. "+00:00" can
// be that too, but as often it only means UTC, so then the clock has to be known.
export const needsClock = (stamp) => parseTimestamp(stamp) !== null && !OWN_OFFSET.test(String(stamp));

// "2026-12-23T20:00" on the household's clock, or on this browser's while that is not known.
export function wallTime(stamp, clock) {
  const own = OWN_OFFSET.exec(String(stamp));
  if (own) return own[1];
  const date = parseTimestamp(stamp);
  if (!date) return "";
  if (clock?.zone) return inZone(date, clock.zone);
  // An offset is only right until summer time ends. When it is this browser's own, the
  // browser knows better.
  if (Number.isFinite(clock?.offset) && clock.offset !== -new Date().getTimezoneOffset()) return new Date(date.getTime() + clock.offset * 60_000).toISOString().slice(0, 16);
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}T${two(date.getHours())}:${two(date.getMinutes())}`;
}

// "Friday" for "2026-12-25T07:00".
export const weekdayOf = (wall, locale) => new Date(`${wall.slice(0, 10)}T12:00:00Z`).toLocaleDateString(locale, { weekday: "long", timeZone: "UTC" });
