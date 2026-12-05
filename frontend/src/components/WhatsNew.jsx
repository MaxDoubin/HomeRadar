import React from "react";
import { Icon } from "../icons";
import { t } from "../lib/i18n";
import { NAV } from "../lib/nav";
import { Modal } from "./Modal";

// One-time "What's new in Home Radar 2.0" dialog. App.jsx shows it once the dashboard has
// loaded and setup is known to be complete, and never to someone who has just been through
// the first-run wizard (everything is new to them). Seen-state lives in localStorage.
export const WHATS_NEW_KEY = "homeradar-seen-2.0";

export function hasSeenWhatsNew() {
  try {
    return window.localStorage.getItem(WHATS_NEW_KEY) !== null;
  } catch {
    return true; // Storage is blocked: better never than on every visit.
  }
}

export function markWhatsNewSeen() {
  try {
    window.localStorage.setItem(WHATS_NEW_KEY, "1");
  } catch {
    // Nothing to remember it in; it closes for this visit.
  }
}

// `page` is the App.jsx page key "Take me there" opens. `glyph` stands in where the icon
// set has nothing fitting. A highlight whose page isn't in the navigation is left out.
export const HIGHLIGHTS = [
  { id: "protection", page: "Protection", icon: "shield", title: "Protection", body: "Block ads, trackers and risky sites for the whole home, or pause the internet on one device." },
  { id: "health", page: "Health", icon: "internet", title: "Internet health", body: "See whether your connection is fast and steady, and what to do when it isn't." },
  { id: "timeline", page: "Timeline", icon: "report", title: "What happened", body: "A plain-language history of everything Home Radar noticed on your network." },
  { id: "spanish", page: "Settings", glyph: "ES", title: "Español", body: "Home Radar now speaks Spanish. Change the language any time in Settings." },
  { id: "dark", page: "Settings", icon: "moon", title: "Dark mode", body: "Easier on the eyes at night. Pick light, dark or automatic in Settings." },
  { id: "family", page: "Family", icon: "home", title: "Family", body: "Give each person a profile, with their own devices and bedtime." },
];

export function availableHighlights(nav = NAV) {
  const pages = new Set(nav.map((item) => item.id));
  return HIGHLIGHTS.filter((item) => pages.has(item.page));
}

export function WhatsNew({ onClose, onNavigate, nav = NAV }) {
  const highlights = availableHighlights(nav);
  return <Modal onClose={onClose} labelledBy="whats-new-title" className="whats-new" backdropClassName="whats-new-backdrop" closeOnBackdrop>
    <header className="whats-new-head">
      <h2 id="whats-new-title" tabIndex={-1} data-modal-initial>{t("What's new in Home Radar 2.0")}</h2>
      <button type="button" className="icon-button" aria-label={t("Close")} onClick={onClose}><Icon name="close" /></button>
    </header>
    <p className="subtle">{t("A quick look at what this update added.")}</p>
    <ul className="whats-new-list">
      {highlights.map((item) => <li key={item.id}>
        <span className="whats-new-icon" aria-hidden="true">{item.icon ? <Icon name={item.icon} /> : <b>{item.glyph}</b>}</span>
        <div className="whats-new-text">
          <strong lang={item.id === "spanish" ? "es" : undefined}>{t(item.title)}</strong>
          <p>{t(item.body)}</p>
        </div>
        <button type="button" className="whats-new-go" aria-label={t("Take me there: {title}", { title: t(item.title) })} onClick={() => { onNavigate?.(item.page); onClose?.(); }}>{t("Take me there")}</button>
      </li>)}
    </ul>
    <footer className="whats-new-foot"><button type="button" className="primary" onClick={onClose}>{t("Got it")}</button></footer>
  </Modal>;
}
