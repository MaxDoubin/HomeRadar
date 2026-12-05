import React, { useEffect, useId, useRef, useState } from "react";
import { glossaryEntry } from "../lib/glossary";
import { t } from "../lib/i18n";

// A small "?" button that reveals a one-sentence plain-English definition.
// It is a real button (keyboard and screen-reader friendly): Enter/Space toggle it,
// Escape or clicking elsewhere closes it, and aria-expanded tells assistive tech its state.
export function InfoTip({ term }) {
  const entry = glossaryEntry(term);
  const id = useId();
  const wrapper = useRef(null);
  const button = useRef(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => {
      if (event.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    const onPointer = (event) => {
      if (wrapper.current && !wrapper.current.contains(event.target)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);
  if (!entry) return null;
  return <span className="infotip" ref={wrapper}>
    <button type="button" ref={button} className="infotip-button" aria-label={t("What is {label}?", { label: entry.label })} aria-expanded={open} aria-controls={id} onClick={() => setOpen((value) => !value)}>?</button>
    <span id={id} role="note" className="infotip-body" hidden={!open}>{entry.definition}</span>
  </span>;
}
