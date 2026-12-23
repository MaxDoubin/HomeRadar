import React, { useEffect, useRef, useState } from "react";
import "../styles/shorter-menu.css";

// One closed line that opens to more. What is inside is only drawn (and only asks the
// appliance for anything) once somebody opens it, and then stays as it is. `asked` opens it for
// a link that leads inside; a new value opens it again.
export function Fold({ title, hint, as: Heading = "h2", asked = null, className = "", children }) {
  const [opened, setOpened] = useState(false);
  const line = useRef(null);
  useEffect(() => { if (asked) { line.current.open = true; setOpened(true); } }, [asked]);
  return <details ref={line} className={`fold ${className}`.trim()} onToggle={(event) => { if (event.currentTarget.open) setOpened(true); }}>
    <summary><Heading>{title}</Heading>{hint && <span className="fold-hint subtle">{hint}</span>}</summary>
    {(opened || asked) && <div className="fold-body">{children}</div>}
  </details>;
}
