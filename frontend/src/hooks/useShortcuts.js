import { useEffect, useRef } from "react";

// App-wide keyboard shortcuts:
//   g then h/d/a/p/s  go to Home / Devices / Alerts / Protection / Settings
//   /                 focus the device search (Devices page only)
//   s                 run a scan
//   ?                 open the shortcuts help
// Keys are ignored while typing in a field, while any modal dialog is open, and when
// Ctrl / Alt / Cmd is held, so browser and screen-reader shortcuts keep working.

export const GO_KEYS = { h: "Overview", d: "Devices", a: "Alerts", p: "Protection", s: "Settings" };
export const SEARCH_SELECTOR = ".content .search input";
const SEQUENCE_MS = 1500; // how long "g" waits for its second key

export function isTypingTarget(target) {
  if (!(target instanceof Element)) return false;
  if (target.isContentEditable || target.closest("[contenteditable]:not([contenteditable='false'])")) return true;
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
      if (pendingGo && Date.now() - pendingGo <= SEQUENCE_MS) {
        pendingGo = 0;
        const target = GO_KEYS[key];
        if (target) { event.preventDefault(); handlers.onNavigate?.(target); }
        return; // the second key of a sequence never runs a single-key shortcut
      }
      pendingGo = 0;
      if (key === "g") { pendingGo = Date.now(); return; }
      if (key === "?") { event.preventDefault(); handlers.onHelp?.(); return; }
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
