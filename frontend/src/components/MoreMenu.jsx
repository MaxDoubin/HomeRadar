import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../icons";
import { t } from "../lib/i18n";
import { MORE_ITEMS } from "../lib/nav";

// Phone-only "More" tab (hidden by CSS on desktop) that opens a bottom sheet with
// the pages that don't fit in the five-tab bar, plus the report card.
export function MoreMenu({ page, onNavigate, onOpenReport }) {
  const [open, setOpen] = useState(false);
  const toggle = useRef(null);
  const sheet = useRef(null);
  const close = () => { setOpen(false); toggle.current?.focus(); };
  useEffect(() => {
    if (!open) return undefined;
    sheet.current?.querySelector("button")?.focus();
    const onKey = (event) => {
      if (event.key === "Escape") { setOpen(false); toggle.current?.focus(); return; }
      if (event.key !== "Tab") return;
      const focusable = [...sheet.current.querySelectorAll("button")];
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);
  const go = (action) => { setOpen(false); action(); };
  const inMore = MORE_ITEMS.some((item) => item.id === page);
  return <>
    <button type="button" ref={toggle} className={`nav-more-toggle${inMore ? " active" : ""}`} aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(true)}>
      <svg className="icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="5.5" cy="12" r="1.4" fill="currentColor" /><circle cx="12" cy="12" r="1.4" fill="currentColor" /><circle cx="18.5" cy="12" r="1.4" fill="currentColor" /></svg>
      <span>{t("More")}</span>
    </button>
    {open && createPortal(<div className="more-backdrop" onClick={close}>
      <div className="more-sheet" ref={sheet} role="dialog" aria-modal="true" aria-label={t("More pages")} onClick={(event) => event.stopPropagation()}>
        <div className="more-sheet-head"><h2>{t("More")}</h2><button type="button" className="more-close" onClick={close} aria-label={t("Close menu")}>×</button></div>
        {MORE_ITEMS.map((item) => <button type="button" key={item.id} className={page === item.id ? "active" : undefined} aria-current={page === item.id ? "page" : undefined} onClick={() => go(() => onNavigate(item.id))}>
          <Icon name={item.icon} /><span>{t(item.label)}</span>
        </button>)}
        <button type="button" onClick={() => go(onOpenReport)}><Icon name="report" /><span>{t("Report card")}</span></button>
      </div>
    </div>, document.body)}
  </>;
}
