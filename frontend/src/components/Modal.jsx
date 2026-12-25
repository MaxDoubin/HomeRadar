import React, { useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";

// Shared modal dialog. It moves focus in on open and gives it back to the opener on
// close, closes on Escape (unless closeOnEscape is false), keeps Tab and Shift+Tab
// inside, makes everything else on the page inert, and stops the page behind from
// scrolling. Rendered in a portal on document.body so the rest of the app can be inert.

const FOCUSABLE = [
  "a[href]", "button:not([disabled])", "input:not([disabled]):not([type='hidden'])", "select:not([disabled])",
  "textarea:not([disabled])", "summary", "[tabindex]:not([tabindex='-1'])",
].join(",");

// Newest modal last; only the top one reacts to keys.
const stack = [];
let scrollLocks = 0;

function focusableIn(root) {
  return [...root.querySelectorAll(FOCUSABLE)].filter((el) => {
    if (el.closest("[hidden], [inert]")) return false;
    const details = el.closest("details");
    if (details && !details.open && !(el.tagName === "SUMMARY" && el.parentElement === details)) return false;
    return true;
  });
}

export function Modal({
  children, onClose, label, labelledBy, as: Dialog = "div", className, backdropClassName,
  closeOnEscape = true, closeOnBackdrop = false, initialFocus = "[data-modal-initial]",
}) {
  const backdrop = useRef(null);
  const dialog = useRef(null);
  const latest = useRef({});
  latest.current = { onClose, closeOnEscape };
  const pressedOnBackdrop = useRef(false);

  useLayoutEffect(() => {
    const opener = document.activeElement;
    const token = {};
    stack.push(token);
    // Everything else on the page becomes inert (and hidden from screen readers) while open.
    const silenced = [...document.body.children].filter((el) => el !== backdrop.current && !el.inert && el.tagName !== "SCRIPT" && !el.classList.contains("hr-pairing-gate"));
    silenced.forEach((el) => { el.inert = true; el.setAttribute("inert", ""); });
    if (scrollLocks++ === 0) document.body.classList.add("modal-open");
    const target = (initialFocus && dialog.current.querySelector(initialFocus)) || focusableIn(dialog.current)[0] || dialog.current;
    target.focus({ preventScroll: true });

    const onKeyDown = (event) => {
      if (stack[stack.length - 1] !== token || event.isComposing) return;
      // The pairing screen sits above every dialog and owns the keyboard while it is up.
      if (event.target instanceof Element && event.target.closest(".hr-pairing-gate")) return;
      if (event.key === "Escape" && latest.current.closeOnEscape && !event.defaultPrevented) {
        event.preventDefault();
        latest.current.onClose?.();
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusableIn(dialog.current);
      if (!items.length) { event.preventDefault(); dialog.current.focus(); return; }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      const inside = dialog.current.contains(active);
      if (event.shiftKey && (!inside || active === first || active === dialog.current)) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && (!inside || active === last)) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      stack.splice(stack.indexOf(token), 1);
      silenced.forEach((el) => { el.inert = false; el.removeAttribute("inert"); });
      if (--scrollLocks === 0) document.body.classList.remove("modal-open");
      if (opener && opener !== document.body && opener.isConnected) opener.focus({ preventScroll: true });
    };
  }, [initialFocus]);

  const handleMouseDown = (event) => { pressedOnBackdrop.current = event.target === event.currentTarget; };
  const handleClick = (event) => {
    if (closeOnBackdrop && pressedOnBackdrop.current && event.target === event.currentTarget) onClose?.();
    pressedOnBackdrop.current = false;
  };
  return createPortal(
    <div className={backdropClassName} ref={backdrop} onMouseDown={handleMouseDown} onClick={handleClick}>
      <Dialog ref={dialog} className={className} role="dialog" aria-modal="true" aria-label={labelledBy ? undefined : label} aria-labelledby={labelledBy} tabIndex={-1}>
        {children}
      </Dialog>
    </div>,
    document.body,
  );
}
