import React from "react";

export function Notice({ tone: kind = "info", text, detail }) {
  if (!text) return null;
  return <div className={`notice ${kind}`} role="status"><p>{text}</p>{detail && detail !== text && <details><summary>Details</summary><p className="mono">{detail}</p></details>}</div>;
}
