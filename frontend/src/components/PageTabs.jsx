import React, { useRef } from "react";
import { hasSlot } from "../lib/slots";
import { useAccess } from "../hooks/useAccess";
import { t } from "../lib/i18n";
import "../styles/shorter-menu.css";

// Which of a page's tabs are there: one that belongs to a slot needs a file in that slot.
export const openTabs = (tabs) => tabs.filter((item) => !item.slot || hasSlot(item.slot));

// Two or three views of one page. `tabs` is [{ tab, label, slot?, parentsOnly? }] from lib/nav.js.
// The arrow keys move between the tabs; Enter, Space or a click opens one, and the app then
// moves the focus to the heading of what opened.
export function PageTabs({ label, tabs, tab, onTab, children }) {
  const bar = useRef(null);
  const access = useAccess();
  const open = openTabs(tabs);
  const current = open.find((item) => item.tab === tab) || open[0];
  const onKeyDown = (event) => {
    const buttons = [...bar.current.querySelectorAll('[role="tab"]')];
    const at = buttons.indexOf(document.activeElement);
    const next = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: buttons.length - 1 }[event.key];
    if (at < 0 || next === undefined) return;
    event.preventDefault();
    buttons[(next + buttons.length) % buttons.length].focus();
  };
  return <>
    <div className="page-tabs" role="tablist" aria-label={label} ref={bar} onKeyDown={onKeyDown}>
      {open.map((item) => <button key={item.tab} type="button" role="tab" id={`tab-${item.tab}`} aria-selected={item === current} aria-controls="tab-panel"
        tabIndex={item === current ? 0 : -1} onClick={() => onTab(item.tab)}>{t(item.label)}</button>)}
    </div>
    <div id="tab-panel" role="tabpanel" aria-labelledby={`tab-${current.tab}`}>
      {current.parentsOnly && access.role === "viewer"
        ? <div className="panel empty-state"><h1>{t(current.label)}</h1><p className="subtle">{t("This device can look at Home Radar, but not at this page. Open it on a phone or computer that can change things.")}</p></div>
        : children(current.tab)}
    </div>
  </>;
}
