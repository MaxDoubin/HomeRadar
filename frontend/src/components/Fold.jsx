import React, { useState } from "react";
import "../styles/shorter-menu.css";

// One closed line that opens to more. What is inside is only drawn (and only asks the
// appliance for anything) once somebody opens it, and then stays as it is.
export function Fold({ title, hint, as: Heading = "h2", className = "", children }) {
  const [opened, setOpened] = useState(false);
  return <details className={`fold ${className}`.trim()} onToggle={(event) => { if (event.currentTarget.open) setOpened(true); }}>
    <summary><Heading>{title}</Heading>{hint && <span className="fold-hint subtle">{hint}</span>}</summary>
    {opened && <div className="fold-body">{children}</div>}
  </details>;
}
