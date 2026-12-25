import React, { useEffect, useRef, useState } from "react";
import { atTime, wallClock } from "../lib/bedtime";
import { CATEGORIES, categoryInline, reasonFor } from "../lib/categories";
import { clockTime, dateTimeLabel } from "../lib/clock";
import { checkDomain } from "../lib/dnsApi";
import { t } from "../lib/i18n";
import { Notice } from "./Notice";

// "Show how this was decided": every rule Home Radar looked at for this website, in the
// order it really looks (backend/dns/decision.py), as questions with an answer.
//
// The appliance sends { stage, outcome, code, vars } for each step and the words are here.
// A feature with a rule of its own brings its words in src/decisionSteps/<stage>.js:
//   export default ({ outcome, code, vars, blocked }) => ({ question: t("..."), answer: t("...") });
// `answer` may be left out for a plain "No" or "Yes, so it stops here".
export const FEATURES = Object.fromEntries(Object.entries(import.meta.glob("../decisionSteps/*.js", { eager: true }))
  .map(([path, module]) => [path.split("/").pop().replace(".js", ""), module.default]));

// Rules a single device has; an answer about any device has nothing to say on them.
const DEVICE_ONLY = ["blocked", "waiting", "paused", "own_blocks", "bedtime"];
// Only worth a line when they had a say: hardly any website is one of these.
const RARE = ["wifi_calling", "safe_search"];

const decided = (blocked) => (blocked ? t("Yes, so it stops here") : t("Yes, so it opens"));
const until = (stamp) => {
  const time = clockTime(wallClock(stamp));
  return time && atTime(time);
};
// "2026-03-18T19:30:00-07:00" -> "Mar 18, 2026, 7:30 PM", on the household's clock.
const day = (stamp) => {
  const [, year, month, date, hour, minute] = /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)/.exec(String(stamp || "")) || [];
  return year ? dateTimeLabel(new Date(year, month - 1, date, hour, minute)) : "";
};

const kindOf = (id) => (CATEGORIES[id] ? categoryInline(id) : "");
const LISTS = ["Protection", "what-to-block"]; // where missing lists are fetched

const WORDS = {
  wifi_calling: () => ({ question: t("Is it needed for calls over Wi-Fi?") }),
  blocked: () => ({ question: t("Is this device blocked?") }),
  waiting: () => ({ question: t("Is this device waiting for your approval?") }),
  help: () => ({ question: t("Is it help that always opens, such as a crisis line?") }),
  paused: ({ outcome, code, vars }) => ({
    question: t("Is this device's internet paused?"),
    answer: outcome === "decided" && until(vars.until) ? t("Yes, until {time}, so it stops here", { time: until(vars.until) }) : code && outcome === "passed" ? t("Yes") : "",
  }),
  allowed: ({ outcome, code, vars }) => {
    const own = vars.for === "device";
    const opens = own ? t("Yes, for this device, so it opens") : t("Yes, for the whole home, so it opens");
    const yes = own ? t("Yes, for this device") : t("Yes, for the whole home");
    const ends = day(vars.until);
    return { question: t("Did you allow this website?"), answer: code ? (outcome === "decided" ? opens : yes) : "", note: ends && t("Allowed until {time}", { time: ends }) };
  },
  own_blocks: () => ({ question: t("Is it on the blocked websites list of this device?") }),
  bedtime: ({ outcome, code, vars }) => ({ question: t("Is it bedtime?"), answer: bedtime(outcome, code, vars) }),
  private_dns: () => ({ question: t("Is it a way to get around Home Radar?") }),
  danger_list: ({ outcome, code }) => ({ question: t("Is it on the list of dangerous websites?"), answer: outcome === "skipped" ? t("Yes, but you allowed it after a warning") : "", ...(code === "no_list" && { answer: t("Not known yet: the full list has not been downloaded"), page: LISTS }) }),
  lists: ({ outcome, code, vars, exempt }) => {
    const category = kindOf(exempt?.category || vars.category);
    const question = category ? t("Is it on the list of {category}?", { category }) : t("Is it on another block list you use?");
    if (exempt) {
      const name = exempt.decided_by?.scope === "person" && exempt.decided_by.person_name;
      return { question, answer: name ? t("Yes, but it is allowed for {name}", { name }) : t("Yes, but it is allowed for this device") };
    }
    return { question, answer: outcome === "skipped" ? t("Yes, but you allowed it") : "", ...(code === "no_list" && { answer: t("Not known yet: not every list has been downloaded"), page: LISTS }) };
  },
  safe_search: ({ vars }) => ({ question: t("Does Home Radar make it safer?"), answer: vars.provider === "youtube" ? t("Yes, it opens in YouTube Restricted Mode") : t("Yes, it opens with safe search on") }),
  redirect: ({ vars }) => ({ question: t("Does it send visitors on to a blocked address?"), answer: t("Yes, to {domain}, so it stops here", { domain: vars.domain }) }),
  wifi_test: () => ({ question: t("Does a phone use it to test your Wi-Fi?") }),
};

function bedtime(outcome, code, vars) {
  const start = clockTime(vars.start);
  const end = clockTime(vars.end);
  if (code === "bedtime") return outcome === "decided" && end ? t("Yes, until {time}, so it stops here", { time: atTime(end) }) : t("Yes");
  if (code === "no_bedtime") return t("No, this device has no bedtime");
  if (code !== "bedtime_later" || !start) return "";
  return vars.soon ? t("No, bedtime starts at {time}", { time: atTime(start) }) : t("No, and none starts in the next 24 hours");
}

function plainAnswer({ outcome, code }, blocked) {
  if (outcome === "decided") return code === "always_open" ? t("Yes, so it always opens") : decided(blocked);
  if (outcome === "skipped") return t("Doesn't matter, because you allowed it");
  return code === "always_open" ? t("Yes") : t("No");
}

function words(step, { blocked, exempt }) {
  const own = WORDS[step.stage] || FEATURES[step.stage] || (() => ({ question: t("Does another rule of your household decide it?") }));
  const said = own({ ...step, vars: step.vars || {}, blocked, exempt });
  return { ...said, notes: [said.note, ...(step.notes || [])].filter(Boolean), answer: said.answer || plainAnswer(step, blocked) };
}

// The steps up to the one that settled it. The appliance also sends what an allowance
// outweighed; that belongs beside the allowance, not after "This settled it".
function shown(steps, deviceId) {
  const end = steps.findIndex((step) => step.outcome === "decided");
  const asked = steps.slice(0, end === -1 ? undefined : end + 1).filter((step) => {
    if (step.outcome === "decided") return true;
    if (deviceId == null && DEVICE_ONLY.includes(step.stage)) return false;
    return !RARE.includes(step.stage) || Boolean(step.code);
  });
  if (end === -1) return asked;
  const outweighed = steps.slice(end + 1).filter((step) => step.outcome === "skipped" && (step.code || step.stage === "danger_list"));
  const notes = outweighed.map(({ stage, vars }) => {
    const category = kindOf(vars?.category);
    if (stage === "danger_list") return t("It is on the list of dangerous websites, and you allowed it after a warning.");
    return category ? t("It is on the list of {category}, but your choice comes first.", { category }) : t("It is on a block list you use, but your choice comes first.");
  });
  // A dangerous website is named as such, and not a second time as "a block list".
  return [...asked.slice(0, -1), { ...asked.at(-1), notes: notes.slice(0, 1) }];
}

// One sentence for the end of the list. It never says more than the answer above it: for any
// device, some may have rules of their own, and with protection off nothing is blocked at all.
function finalAnswer({ domain, blocked, at, at_day: day, device_id: device, blocked_on: closedOn, open_on: openOn, protection_on: on }) {
  if (device == null && !blocked && closedOn?.length) return t("No rule for the whole home blocks {domain}. Some devices have their own rules: see above.", { domain });
  if (device == null && blocked && openOn?.length) return t("A rule for the whole home blocks {domain}, but some devices may open it: see above.", { domain });
  const off = on === false;
  const time = clockTime(at) && atTime(clockTime(at));
  if (time) {
    const when = day === "tomorrow" ? t("Tomorrow at {time}", { time }) : t("Today at {time}", { time });
    if (!blocked) return t("{when}, {domain} would open.", { when, domain });
    return off ? t("{when}, {domain} would be blocked if protection is on by then.", { when, domain }) : t("{when}, {domain} would be blocked.", { when, domain });
  }
  if (!blocked) return t("The answer: {domain} would open.", { domain });
  return off ? t("Once protection is on, {domain} would be blocked.", { domain }) : t("The answer: {domain} would be blocked.", { domain });
}

// Props: result (the answer of /dns/check that is on the page), simulated (a demo household),
// onNavigate (opens the place where a missing list can be fetched), here (that place is on this page).
export function DecisionSteps({ result, simulated = false, here = false, onNavigate }) {
  const [time, setTime] = useState("");
  const [other, setOther] = useState(null); // the same check at another time
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const latest = useRef(0);
  const box = useRef(null);
  useEffect(() => { latest.current += 1; setOther(null); setError(""); setBusy(false); }, [result]);

  // An older Home Radar gives the answer without its steps.
  if (!Array.isArray(result?.steps) || !result.steps.length) return null;

  const ask = async (event) => {
    event.preventDefault();
    const turn = ++latest.current;
    setBusy(true); setError("");
    try {
      const answer = await checkDomain(result.domain, result.device_id, time);
      if (turn === latest.current) setOther({ ...answer, at: time });
    } catch (err) {
      if (turn !== latest.current) return;
      setOther(null);
      const fallback = t("Couldn't check that time just now. Try again in a moment.");
      setError(reasonFor(err, fallback) || fallback);
    } finally {
      if (turn === latest.current) setBusy(false);
    }
  };
  const backToNow = () => { latest.current += 1; setOther(null); box.current?.focus(); };

  const now = other || result;
  const steps = shown(now.steps || [], result.device_id);
  const missing = steps.findIndex((step) => step.code === "no_list"); // the link is there once
  // "None of the rules stops it" only when that is all there is to say.
  const nothing = !now.exempt && !now.blocked_on?.length && missing === -1 && !steps.some((step) => step.outcome === "decided");
  return <details className="decision-steps">
    <summary>{t("Show how this was decided")}</summary>
    <p className="subtle">{t("Home Radar asks these questions in this order and stops at the first one that settles it.")}{simulated && ` ${t("The rules are those of the simulated household; the way they are applied is the real one.")}`}</p>
    <ol>{steps.map((step, index) => {
      const { question, answer, notes, page } = words(step, now);
      const settled = step.outcome === "decided";
      return <li key={index} className={settled ? "decided" : undefined}>
        <span>{question}</span> <b>{answer}</b>
        {settled && <span className="decided-mark">{t("This settled it")}</span>}
        {notes.map((note) => <small key={note}>{note}</small>)}
        {page && onNavigate && index === missing && <button type="button" className="link-button" onClick={() => onNavigate(...page)}>{here ? t("Go to “What to block”") : t("See Protection")}</button>}
      </li>;
    })}</ol>
    <p className="decision-answer" role="status"><b>{finalAnswer(now)}</b>{nothing && ` ${t("None of the rules stops it.")}`}</p>
    {result.device_id == null
      ? <p className="subtle">{t("One device can also have a pause, a bedtime or a list of its own. Check the website for that device to see them here.")}</p>
      : <form className="decision-time" onSubmit={ask}>
        <label><span>{t("What about at another time?")}</span>
          <input ref={box} type="time" value={time} onChange={(event) => setTime(event.target.value)} /></label>
        <button type="submit" disabled={busy || !time}>{busy ? t("Checking…") : t("Check this time")}</button>
        {other && <button type="button" className="link-button" onClick={backToNow}>{t("Back to the current time")}</button>}
      </form>}
    {error && <Notice tone="warn" text={error} />}
    <p className="subtle">{t("What Home Radar can never see: the page itself, what you type, or anyone's messages.")}</p>
  </details>;
}
