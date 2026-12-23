import { useEffect, useRef, useSyncExternalStore } from "react";

// App-wide keyboard shortcuts:
//   g then h/d/a/f/p/w/s  go to Home / Devices / Alerts / Family / Protection /
//                     What happened / Settings
//   /                 focus the device search (Devices page only)
//   s                 run a scan
//   ?                 open the shortcuts help
// Keys are ignored while typing in a field, while any modal dialog is open, and when
// Ctrl / Alt / Cmd is held, so browser and screen-reader shortcuts keep working.
// They can be switched off from the help dialog (people who use voice control can
// trigger single-letter shortcuts by accident); "?" keeps working so the dialog, and
// its switch, stay reachable.

export const GO_KEYS = { h: "Overview", d: "Devices", a: "Alerts", f: "Family", p: "Protection", w: "Timeline", s: "Settings" };
export const SEARCH_SELECTOR = ".content .search input";
const SEQUENCE_MS = 1500; // how long "g" waits for its second key

const STORAGE_KEY = "homeradar-shortcuts";
const listeners = new Set();
let shortcutsOn = readPreference();

function readPreference() {
  try { return window.localStorage.getItem(STORAGE_KEY) !== "off"; } catch { return true; }
}

export function shortcutsEnabled() { return shortcutsOn; }

export function setShortcutsEnabled(on) {
  shortcutsOn = Boolean(on);
  try {
    if (shortcutsOn) window.localStorage.removeItem(STORAGE_KEY);
    else window.localStorage.setItem(STORAGE_KEY, "off");
  } catch { /* private mode: the choice lasts until the page is closed */ }
  listeners.forEach((listener) => listener());
}

const subscribe = (listener) => { listeners.add(listener); return () => listeners.delete(listener); };

// [on, setOn] for the switch in the help dialog.
export function useShortcutsEnabled() {
  return [useSyncExternalStore(subscribe, shortcutsEnabled, shortcutsEnabled), setShortcutsEnabled];
}

const TYPING_ROLES = "[role='textbox'], [role='searchbox'], [role='combobox'], [role='spinbutton'], [role='slider'], [role='listbox']";

export function isTypingTarget(target) {
  if (!(target instanceof Element)) return false;
  if (target.isContentEditable || target.closest("[contenteditable]:not([contenteditable='false'])")) return true;
  if (target.closest(TYPING_ROLES)) return true;
  return ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

export function isModalOpen() {
  return document.body.classList.contains("modal-open") || Boolean(document.querySelector("[aria-modal='true'], .hr-pairing-gate"));
}

export function useShortcuts({ page, onNavigate, onScan, onHelp, enabled = true }) {
  const latest = useRef({});
  latest.current = { page, onNavigate, onScan, onHelp };
  useEffect(() => {
    if (!enabled) return undefined;
    let pendingGo = 0; // timestamp of the last "g"
    const onKeyDown = (event) => {
      if (event.defaultPrevented || event.isComposing || event.repeat) return;
      if (event.ctrlKey || event.altKey || event.metaKey) return;
      if (isTypingTarget(event.target) || isModalOpen()) { pendingGo = 0; return; }
      const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
      const handlers = latest.current;
      if (pendingGo && shortcutsOn && Date.now() - pendingGo <= SEQUENCE_MS) {
        pendingGo = 0;
        const target = GO_KEYS[key];
        if (target) { event.preventDefault(); handlers.onNavigate?.(target); }
        return; // the second key of a sequence never runs a single-key shortcut
      }
      pendingGo = 0;
      if (key === "?") { event.preventDefault(); handlers.onHelp?.(); return; }
      if (!shortcutsOn) return;
      if (key === "g") { pendingGo = Date.now(); return; }
      if (key === "s") { event.preventDefault(); handlers.onScan?.(); return; }
      if (key === "/" && handlers.page === "Devices") {
        const input = document.querySelector(SEARCH_SELECTOR);
        if (input) { event.preventDefault(); input.focus(); input.select?.(); }
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [enabled]);
}
