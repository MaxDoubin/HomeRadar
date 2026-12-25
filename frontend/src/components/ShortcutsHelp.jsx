import React from "react";
import { Modal } from "./Modal";
import { t } from "../lib/i18n";
import { useShortcutsEnabled } from "../hooks/useShortcuts";

// The "?" dialog: every keyboard shortcut from hooks/useShortcuts.js in one list.
const go = (key, page) => ({ keys: ["g", key], label: () => t("Go to {page}", { page: t(page) }) });
export const SHORTCUTS = [
  go("h", "Home"), go("d", "Devices"), go("a", "Alerts"), go("f", "Family"), go("p", "Protection"), go("w", "What happened"), go("s", "Settings"),
  { keys: ["/"], label: () => t("Search devices (on the Devices page)") },
  { keys: ["s"], label: () => t("Run a scan") },
  { keys: ["?"], label: () => t("Show this list") },
  { keys: ["Esc"], label: () => t("Close a dialog") },
];

export function ShortcutsHelp({ onClose }) {
  const [on, setOn] = useShortcutsEnabled();
  return <Modal className="shortcuts-help" backdropClassName="shortcuts-backdrop" labelledBy="shortcuts-title" onClose={onClose} closeOnBackdrop>
    <h2 id="shortcuts-title">{t("Keyboard shortcuts")}</h2>
    <p className="small-note">{t("Shortcuts are paused while you type in a field or a dialog is open.")}</p>
    <label className="shortcuts-switch"><input type="checkbox" checked={on} onChange={(event) => setOn(event.target.checked)} /><span>{t("Use keyboard shortcuts")}</span></label>
    {!on && <p className="small-note" role="status">{t("Shortcuts are off. Pressing ? still opens this list.")}</p>}
    <dl className={on ? undefined : "shortcuts-off"}>
      {SHORTCUTS.map((item) => <div key={item.keys.join(" ")}>
        <dt>{item.keys.map((key, index) => <React.Fragment key={key + index}>{index > 0 && <span className="shortcuts-then"> {t("then")} </span>}<kbd>{key}</kbd></React.Fragment>)}</dt>
        <dd>{item.label()}</dd>
      </div>)}
    </dl>
    <div className="shortcuts-actions"><button data-modal-initial onClick={onClose}>{t("Close")}</button></div>
  </Modal>;
}
