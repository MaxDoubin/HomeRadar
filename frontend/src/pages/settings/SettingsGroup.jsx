import React from "react";

// One titled group on the Settings page, with a short plain-English description.
export function SettingsGroup({ id, title, intro, children }) {
  return <section className="settings-group" id={`settings-${id}`} aria-labelledby={`settings-${id}-title`}>
    <h2 id={`settings-${id}-title`} tabIndex={-1}>{title}</h2>
    {intro && <p className="subtle group-intro">{intro}</p>}
    {children}
  </section>;
}
