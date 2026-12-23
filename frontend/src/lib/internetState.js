import { clockTime, endSentence, localeFor } from "./clock";
import { t, tc } from "./i18n";
import { parseTimestamp } from "./time";

// What a person's internet is doing right now, in one sentence. The appliance works it out
// with the same rules that answer their devices and sends a code with GET /people:
//   { code, vars, until, then }
// `until` is when it changes by itself and `then` the code that follows, so nobody is told
// "until 8:00 PM" when bedtime starts at that moment. This is the only place with the words.

// "until 4:30 PM", or "until Friday, 7:00 AM" when that is another day. A stamp with the
// household's own offset is read as written, so a phone in another time zone shows the time
// on the kitchen clock; one in UTC becomes this browser's time.
function untilWhen(stamp, now) {
  const exact = parseTimestamp(stamp);
  if (!exact) return "";
  const own = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}.*[+-](?!00:?00$)\d{2}:?\d{2}$/.test(String(stamp));
  const shown = own ? new Date(String(stamp).slice(0, 16)) : exact;
  const time = clockTime(shown);
  if (exact - now >= 18 * 3600 * 1000) return t("until {day}, {time}", { day: shown.toLocaleDateString(localeFor(), { weekday: "long" }), time });
  // Spanish says "hasta la 1:00" and "hasta las 2:00".
  return shown.getHours() % 12 === 1 ? tc("one-oclock", "until {time}", { time }) : t("until {time}", { time });
}

export function internetStateText(state, now = Date.now()) {
  const { code, vars, until: stamp, then } = state || {};
  const until = untilWhen(stamp || vars?.until, now);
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
