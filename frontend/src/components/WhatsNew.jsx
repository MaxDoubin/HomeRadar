import React from "react";
import { Icon } from "../icons";
import { t } from "../lib/i18n";
import { markUpdated } from "../lib/checkList";
import { NAV, resolvePlace } from "../lib/nav";
import { Modal } from "./Modal";

// "What's new" dialog, shown once per version to people who already used Home Radar
// before that version. App.jsx shows it once the dashboard has loaded and setup is known
// to be complete.
//
// Who counts as "already used it": this browser either remembers an older version's
// dialog, or holds a saved Home Radar sign-in from before this dialog existed. A browser
// that has never opened Home Radar (a new install, a newly paired phone) gets no dialog,
// because everything is new there; it is quietly marked as up to date instead. The same
// happens when the first-run wizard is finished here.
export const WHATS_NEW_VERSION = "2.0";
export const WHATS_NEW_KEY = "homeradar-whats-new";
const TOKEN_KEY = "homeradar_token"; // written by api.js, in every release so far

let pending = null; // decided once per page load; null = not decided yet

// The version this browser knew before this one, "0" for one that did not leave its number,
// or null when nothing is new here.
function knownBefore() {
  try {
    const seen = window.localStorage.getItem(WHATS_NEW_KEY);
    if (seen === WHATS_NEW_VERSION) return null;
    if (seen !== null) return seen; // saw an older version's notes
    if (window.localStorage.getItem(TOKEN_KEY)) return "0"; // used Home Radar before these notes existed
    window.localStorage.setItem(WHATS_NEW_KEY, WHATS_NEW_VERSION);
    return null;
  } catch {
    return null; // Storage is blocked: better never than on every visit.
  }
}

// True while this version's notes still need to be shown in this browser. Call it before
// the first API request (api.js saves the sign-in then), so a brand-new browser is not
// mistaken for a returning one.
export function whatsNewPending() {
  if (pending === null) {
    const from = knownBefore();
    pending = from !== null;
    // Home explains what moved to whoever knew the older version, also after these notes.
    if (pending) markUpdated(from);
  }
  return pending;
}

export function markWhatsNewSeen() {
  pending = false;
  try {
    window.localStorage.setItem(WHATS_NEW_KEY, WHATS_NEW_VERSION);
  } catch {
    // Nothing to remember it in; it closes for this visit.
  }
}

// Tests only: forget the per-page-load decision so the next call reads storage again.
export function resetWhatsNewDecision() { pending = null; }

// `page` is the App.jsx page key "Take me there" opens. `glyph` stands in where the icon
// set has nothing fitting. A highlight whose page isn't in the navigation is left out. The
// names of the longer menu, such as "Live", still work.
export const HIGHLIGHTS = [
  { id: "protection", page: "Protection", icon: "shield", title: "Protection", body: "Block ads, trackers and risky sites for the whole home, or pause the internet on one device." },
  { id: "health", page: "Health", icon: "internet", title: "Internet health", body: "See whether your connection is fast and steady, and what to do when it isn't." },
  { id: "timeline", page: "Timeline", icon: "report", title: "What happened", body: "A plain-language history of everything Home Radar noticed on your network." },
  { id: "spanish", page: "Settings", glyph: "ES", title: "Español", body: "Home Radar now speaks Spanish. Change the language any time in Settings." },
  { id: "dark", page: "Settings", icon: "moon", title: "Dark mode", body: "Easier on the eyes at night. Pick light, dark or automatic in Settings." },
  { id: "family", page: "Family", icon: "family", title: "Family", body: "Give each person a profile, with their own devices, bedtime and what to block. Crisis lines always stay reachable." },
];

export function availableHighlights(nav = NAV) {
  const pages = new Set(nav.map((item) => item.id));
  return HIGHLIGHTS.filter((item) => pages.has(resolvePlace(item.page).page));
}

export function WhatsNew({ onClose, onNavigate, nav = NAV }) {
  const highlights = availableHighlights(nav);
  return <Modal onClose={onClose} labelledBy="whats-new-title" className="whats-new" backdropClassName="whats-new-backdrop" closeOnBackdrop>
    <header className="whats-new-head">
      <h2 id="whats-new-title" tabIndex={-1} data-modal-initial>{t("What's new in Home Radar {version}", { version: WHATS_NEW_VERSION })}</h2>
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
    <p className="subtle whats-new-note">{t("Your scores may look different. Home Radar works them out in a new way, and it closed old notices about ads it had already blocked.")}</p>
    <footer className="whats-new-foot"><button type="button" className="primary" onClick={onClose}>{t("Got it")}</button></footer>
  </Modal>;
}
