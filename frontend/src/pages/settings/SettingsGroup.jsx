import React from "react";
import { Slot } from "../../components/Slot";

// One titled group on the Settings page, with a short plain-English description. Features
// add their own cards at its end (slots/README.md).
export function SettingsGroup({ id, title, intro, children }) {
  return <section className="settings-group" id={`settings-${id}`} aria-labelledby={`settings-${id}-title`}>
    <h2 id={`settings-${id}-title`} tabIndex={-1}>{title}</h2>
    {intro && <p className="subtle group-intro">{intro}</p>}
    {children}
    <Slot name="settings" only={(entry) => entry.section === id} />
  </section>;
}
