import React, { useState } from "react";
import { doneForToday, isDone, markDone } from "../lib/checkList";
import { t } from "../lib/i18n";
import { LIMITS, liveData, useSlot } from "../lib/slots";
import { Guard } from "./Slot";
import "../styles/shorter-menu.css";

function listTitle(moved, count) {
  if (moved) return count === 0 ? t("What moved") : count === 1 ? t("What moved, and 1 thing to check") : t("What moved, and {count} things to check", { count });
  return count === 1 ? t("1 thing to check") : t("{count} things to check", { count });
}

// One card for everything worth a look after an update, instead of a question on every page.
// It shows one task a day and goes away when the last one is done, or when nobody wants it.
function CheckList({ data: { tasks }, reload, onNavigate }) {
  const [{ entry, data }] = tasks;
  const Task = entry.Task;
  const finish = (...ids) => {
    markDone(...ids);
    // The button that was pressed goes away with the card.
    const heading = document.querySelector(".content h1");
    if (heading) { heading.tabIndex = -1; heading.focus({ preventScroll: true }); }
    reload();
  };
  const moved = entry.id === "what-moved";
  return <article className="panel check-list" aria-labelledby="check-list-title" data-testid="check-list">
    <header><h2 id="check-list-title">{listTitle(moved, tasks.length - (moved ? 1 : 0))}</h2></header>
    <Task data={data} done={() => finish(entry.id)} onNavigate={onNavigate} />
    {tasks.length > 1 && <p className="check-list-foot subtle"><span>{t("One a day, and the next one comes tomorrow.")}</span> <button type="button" className="text-button" onClick={() => finish(...tasks.map((task) => task.entry.id))}>{t("Don't show this list again")}</button></p>}
  </article>;
}
const CHECK_LIST = { id: "check-list", priority: 40, Card: CheckList };

// What Home has to say right now, the most important first: two notices, then "and 1 more".
// The check list counts as one of them. `features` is payload.features, `home` is
// { status, protection } for notices about something the dashboard knows already. onBroken(id)
// tells the page that a notice could not be drawn, when the page relies on it.
export function HomeNotices({ features, home, reload, onNavigate, onBroken }) {
  const notices = useSlot("home-notices");
  const checks = useSlot("check-list");
  const [broken, setBroken] = useState([]);
  const [all, setAll] = useState(false);
  const [, look] = useState(0); // the check list changed in this browser only

  const talking = (entries) => entries.filter((entry) => !broken.includes(entry.id)).map((entry) => ({ entry, data: liveData(entry, features, home) })).filter((item) => item.data !== null);
  const tasks = doneForToday() ? [] : talking(checks.filter((entry) => !isDone(entry.id)));
  const waiting = [...talking(notices), ...(tasks.length ? [{ entry: CHECK_LIST, data: { tasks } }] : [])]
    .sort((a, b) => b.entry.priority - a.entry.priority);
  if (!waiting.length) return null;

  const draw = ({ entry, data }) => {
    const { Card } = entry;
    // A card that breaks makes room for the next one.
    const failed = entry === CHECK_LIST ? tasks[0].entry.id : entry.id;
    return <Guard key={`${entry.id}:${failed}`} onBroken={() => { setBroken((ids) => [...ids, failed]); onBroken?.(failed); }}>
      <Card data={data} reload={() => { look((n) => n + 1); if (entry !== CHECK_LIST) reload?.(); }} onNavigate={onNavigate} />
    </Guard>;
  };
  const rest = waiting.slice(LIMITS.homeNotices);
  return <section className="home-notices" aria-label={t("Worth knowing")}>
    {waiting.slice(0, LIMITS.homeNotices).map(draw)}
    {rest.length > 0 && <button type="button" className="text-button home-notices-more" aria-expanded={all} onClick={() => setAll(!all)}>{all ? t("Show fewer") : rest.length === 1 ? t("and 1 more") : t("and {count} more", { count: rest.length })}</button>}
    {all && rest.map(draw)}
  </section>;
}
