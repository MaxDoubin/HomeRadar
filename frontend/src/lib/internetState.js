import { clockTime, endSentence, localeFor } from "./clock";
import { t, tc } from "./i18n";
import { needsClock, wallTime, weekdayOf } from "./householdClock";
import { parseTimestamp } from "./time";

// What a person's internet is doing right now, in one sentence. The appliance works it out
// with the same rules that answer their devices and sends a code with GET /people:
//   { code, vars, until, then }
// `until` is when it changes by itself and `then` the code that follows, so nobody is told
// "until 8:00 PM" when bedtime starts at that moment. This is the only place with the words.
// hooks/usePeople.js adds two things to it: `clock`, the household's own (lib/householdClock.js),
// and `readAt`, when this page was told.

const endOf = (state) => state?.until || state?.vars?.until;

// True when the end of a state can only be shown right with the household's clock.
export const stateNeedsClock = (state) => needsClock(endOf(state));

// The moment this state ends by itself, or null.
export const stateEnd = (state) => parseTimestamp(endOf(state))?.getTime() ?? null;

// True when the end has come since the page was told: what comes now has to be asked. An end
// that had passed on arrival only means that the clocks of the two computers differ.
export function stateOver(state, now = Date.now()) {
  const end = stateEnd(state);
  return end !== null && Number.isFinite(state.readAt) && end > state.readAt && end <= now;
}

// "until 4:30 PM", or "until Friday, 7:00 AM" when that is another day.
function untilWhen(state, now) {
  const wall = wallTime(endOf(state), state?.clock);
  if (!wall) return "";
  const time = clockTime(wall.slice(11));
  if (stateEnd(state) - now >= 18 * 3600 * 1000) return t("until {day}, {time}", { day: weekdayOf(wall, localeFor()), time });
  // Spanish says "hasta la 1:00" and "hasta las 2:00".
  return Number(wall.slice(11, 13)) % 12 === 1 ? tc("one-oclock", "until {time}", { time }) : t("until {time}", { time });
}

export function internetStateText(state, now = Date.now()) {
  if (stateOver(state, now)) return "";
  const { code, vars, then } = state || {};
  const until = untilWhen(state, now);
  switch (code) {
    case "open": return t("Internet is on right now.");
    case "paused":
      if (!until) return t("Internet is paused until you resume it.");
      return then === "bedtime" ? t("Internet is paused {until}, then it's bedtime.", { until }) : endSentence(t("Internet is paused {until}.", { until }));
    case "bedtime": return until ? endSentence(t("Bedtime {until}.", { until })) : t("It's bedtime right now.");
    case "dinner":
      if (!until) return t("It's dinner time right now.");
      return then === "bedtime" ? t("Dinner time {until}, then it's bedtime.", { until }) : endSentence(t("Dinner time {until}.", { until }));
    case "waiting": return t("Waiting for your approval, so websites don't open yet.");
    case "blocked": return t("Blocked, so websites don't open.");
    case "mixed": {
      const on = Number(vars?.on) || 0;
      const total = on + (Number(vars?.off) || 0);
      return total ? t("Internet is on for {on} of {total} devices right now.", { on, total }) : "";
    }
    case "no_devices": return t("No devices yet, so there is nothing to turn on or off.");
    case "filter_off": return t("Protection is off, so pauses and bedtimes don't work right now.");
    default: return ""; // an older or a newer Home Radar: say nothing rather than something wrong
  }
}

// How the sentence is shown: "on" calmly, "off" with the paused look, "" for the rest.
export const internetOff = (state) => ["paused", "bedtime", "dinner", "waiting", "blocked"].includes(state?.code);
