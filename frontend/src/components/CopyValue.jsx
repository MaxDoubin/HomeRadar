import React, { useEffect, useRef, useState } from "react";
import { t } from "../lib/i18n";

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

// A value to type somewhere else, large enough to read across the room, with a copy button.
// `hardware` names the button after the hardware address (MAC): two buttons called
// "Copy address" on one page would sound the same.
export function CopyValue({ value, label, small = false, hardware = false }) {
  const [state, setState] = useState("idle");
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const copy = async () => {
    setState((await copyText(value)) ? "copied" : "failed");
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setState("idle"), 2500);
  };
  return <div className={`dns-address${small ? " small" : ""}`}>
    <code className="dns-address-value" aria-label={label}>{value}</code>
    <button type="button" className={small ? undefined : "primary"} onClick={copy}>{state === "copied" ? t("Copied") : hardware ? t("Copy hardware address") : t("Copy address")}</button>
    <span className="subtle dns-copy-note" role="status">{state === "copied" ? (hardware ? t("Hardware address copied.") : t("Address copied.")) : state === "failed" ? t("Couldn't copy. Select the address and copy it by hand.") : ""}</span>
  </div>;
}
