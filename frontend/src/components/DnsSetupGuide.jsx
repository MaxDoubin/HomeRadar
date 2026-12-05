import React, { useCallback, useEffect, useRef, useState } from "react";
import { t } from "../lib/i18n";
import { getProtectionSetup } from "../lib/protectionApi";

const DEVICE_TABS = [
  { key: "windows", label: "Windows" },
  { key: "macos", label: "Mac" },
  { key: "ios", label: "iPhone / iPad" },
  { key: "android", label: "Android" },
  { key: "chromeos", label: "Chromebook" },
  { key: "game_consoles", label: "Game consoles" },
];

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function CopyAddress({ address }) {
  const [state, setState] = useState("idle");
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const copy = async () => {
    setState((await copyText(address)) ? "copied" : "failed");
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setState("idle"), 2500);
  };
  return <div className="dns-address">
    <code className="dns-address-value" aria-label={t("DNS address {address}", { address })}>{address}</code>
    <button className="primary" onClick={copy}>{state === "copied" ? t("Copied") : t("Copy address")}</button>
    <span className="subtle dns-copy-note" role="status">{state === "copied" ? t("Address copied.") : state === "failed" ? t("Couldn't copy. Select the address and copy it by hand.") : ""}</span>
  </div>;
}

// Step-by-step guide for pointing a network (or one device) at Home Radar's DNS.
// Fetches /protection/setup itself unless `setup` is passed in, so the first-run wizard
// and the Protection page can both render <DnsSetupGuide />.
export function DnsSetupGuide({ setup: provided, headingLevel = 2 }) {
  const [setup, setSetup] = useState(provided || null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("windows");
  const tabRefs = useRef({});
  const load = useCallback(() => {
    setError("");
    getProtectionSetup().then(setSetup).catch((err) => setError(err.message || "error"));
  }, []);
  useEffect(() => { if (provided) setSetup(provided); else load(); }, [provided, load]);

  const Heading = `h${headingLevel}`;
  const Sub = `h${Math.min(headingLevel + 1, 6)}`;
  if (error) return <section className="panel dns-guide"><Heading>{t("Set up protection")}</Heading><p className="subtle">{t("Home Radar couldn't load the setup steps.")}</p><button onClick={load}>{t("Try again")}</button></section>;
  if (!setup) return <section className="panel dns-guide" aria-busy="true"><Heading>{t("Set up protection")}</Heading><p className="empty">{t("Loading the setup steps…")}</p></section>;

  const address = setup.recommended_dns || setup.lan_ip;
  const steps = setup.router_steps || [];
  const osSteps = setup.os_steps || {};
  const notes = setup.isp_notes || [];
  const onKey = (event, index) => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!move) return;
    event.preventDefault();
    const next = DEVICE_TABS[(index + move + DEVICE_TABS.length) % DEVICE_TABS.length].key;
    setTab(next);
    tabRefs.current[next]?.focus();
  };
  const deviceSteps = osSteps[tab] || [];

  return <section className="panel dns-guide" aria-labelledby="dns-guide-title">
    <Heading id="dns-guide-title">{t("Set up protection")}</Heading>
    <p className="subtle">{t("Home Radar protects a device when that device asks Home Radar to look up websites. That takes one setting, in your router or on each device.")}</p>
    <div className="dns-guide-step">
      <Sub>{t("The address to use")}</Sub>
      {address
        ? <><p>{t("Type this as the DNS server:")}</p><CopyAddress address={address} /></>
        : <p className="subtle">{t("Home Radar couldn't work out its own address on your network. Check that this computer is connected to your home Wi-Fi or Ethernet, then reload.")}</p>}
      {setup.port_note && <div className="notice warn" role="note"><p>{setup.port_note}</p></div>}
    </div>
    <div className="dns-guide-step">
      <Sub>{t("Best way: change your router once")}</Sub>
      <p className="subtle">{t("Every device on your network is covered, including ones you can't change yourself.")}</p>
      {steps.length ? <ol className="step-list">{steps.map((step, index) => <li key={index}>{step}</li>)}</ol> : <p className="subtle">{t("No router steps available.")}</p>}
    </div>
    {notes.length > 0 && <div className="dns-guide-step">
      <Sub>{t("If your router won't let you change DNS")}</Sub>
      {notes.map((note, index) => <details className="isp-note" key={index}>
        <summary>{note.title}</summary>
        <p>{note.note}</p>
        {note.alternatives?.length > 0 && <><p><b>{t("What you can do instead")}</b></p><ul>{note.alternatives.map((item, i) => <li key={i}>{item}</li>)}</ul></>}
      </details>)}
    </div>}
    <div className="dns-guide-step">
      <Sub>{t("Or set it on one device")}</Sub>
      <div className="tab-row" role="tablist" aria-label={t("Choose a kind of device")}>
        {DEVICE_TABS.map((item, index) => <button key={item.key} role="tab" id={`dns-tab-${item.key}`} aria-selected={tab === item.key} aria-controls="dns-tab-panel" tabIndex={tab === item.key ? 0 : -1} ref={(node) => { tabRefs.current[item.key] = node; }} className={tab === item.key ? "selected" : ""} onClick={() => setTab(item.key)} onKeyDown={(event) => onKey(event, index)}>{t(item.label)}</button>)}
      </div>
      <div id="dns-tab-panel" role="tabpanel" aria-labelledby={`dns-tab-${tab}`} tabIndex={0}>
        {deviceSteps.length ? <ol className="step-list">{deviceSteps.map((step, index) => <li key={index}>{step}</li>)}</ol> : <p className="subtle">{t("No steps available for this kind of device.")}</p>}
      </div>
    </div>
  </section>;
}
