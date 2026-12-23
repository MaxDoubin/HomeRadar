import React, { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { CopyValue } from "./CopyValue";
import { KeepAddress } from "./KeepAddress";
import { RescueCardButton } from "./RescueCard";
import { DEVICE_TABS } from "../lib/deviceTabs";
import { NO_ADDRESS, openedAt } from "../lib/homeAddress";
import { getProtectionSetup } from "../lib/protectionApi";
import { t } from "../lib/i18n";
import { usePrintSheet } from "../hooks/usePrintSheet";
import { tServer } from "../lib/backendText";

const PRINT_CLASS = "printing-dns-setup";

// The values the server bakes into its setup sentences, so they can be translated.
const stepVars = (address) => ({ address: address || NO_ADDRESS });

// The one-page sheet that "Print setup instructions" prints. While printing it is mounted
// directly under <body> so the print stylesheet can hide every other top-level element,
// and it lists every kind of device, not only the selected tab.
export function DnsPrintSheet({ address, steps, osSteps, portNote, port }) {
  const vars = stepVars(address);
  return <div className="dns-print-sheet" data-testid="dns-print-sheet" aria-hidden="true">
    <h1>{t("Home Radar setup instructions")}</h1>
    <p>{t("Type this as the DNS server, in your router or on each device:")}</p>
    <p className="dns-print-address">{address || t("Address not available")}</p>
    {portNote && <p className="dns-print-note">{tServer(portNote, { port })}</p>}
    <p><b>{t("Before you change your router, write down the DNS setting it has now. If this computer is ever off, websites stop opening on the devices that use it. Turn it back on, or put the old setting back, and they open again.")}</b></p>
    <section>
      <h2>{t("Best way: change your router once")}</h2>
      {steps.length ? <ol>{steps.map((step, index) => <li key={index}>{tServer(step, vars)}</li>)}</ol> : <p>{t("No router steps available.")}</p>}
    </section>
    <h2>{t("Or set it on one device")}</h2>
    <p>{t("If this computer is off, websites won't open on that device. To undo this, set DNS back to Automatic.")}</p>
    <div className="dns-print-devices">
      {DEVICE_TABS.map((item) => {
        const list = osSteps[item.key] || [];
        return <section key={item.key} className="dns-print-device" data-device={item.key}>
          <h3>{t(item.label)}</h3>
          {list.length ? <ol>{list.map((step, index) => <li key={index}>{tServer(step, vars)}</li>)}</ol> : <p>{t("No steps available for this kind of device.")}</p>}
        </section>;
      })}
    </div>
  </div>;
}

// Step-by-step guide for pointing a network (or one device) at Home Radar's DNS.
// Fetches /protection/setup itself unless `setup` is passed in, so the first-run wizard
// and the Protection page can both render <DnsSetupGuide />.
// `onAddressChange` hears when the family says their router keeps the address.
// `notRunning` warns that the lookup service is off: a router pointed at it now would leave
// the home without websites. `heldBack` warns of the same while a Mac holds Home Radar back.
export function DnsSetupGuide({ setup: provided, headingLevel = 2, onAddressChange, notRunning = false, heldBack = false }) {
  const [setup, setSetup] = useState(provided || null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("windows");
  const tabRefs = useRef({});
  const [printing, printSetup] = usePrintSheet(PRINT_CLASS);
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
  const container = setup.address?.state === "unknown";
  const opened = openedAt();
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
  const vars = stepVars(address);

  return <section className="panel dns-guide" aria-labelledby="dns-guide-title">
    <Heading id="dns-guide-title">{t("Set up protection")}</Heading>
    <p className="subtle">{t("Home Radar protects a device when that device asks Home Radar to look up websites. That takes one setting, in your router or on each device.")}</p>
    {notRunning && <div className="notice warn" role="note"><p>{t("Home Radar's lookup service is off. Ask whoever set it up to turn it on first. If you change your router before that, websites will stop opening.")}</p></div>}
    {heldBack && !notRunning && <div className="notice warn" role="note"><p>{t("Let Home Radar through on your Mac first, with the steps at the top of this page. If you change your router before that, websites may stop opening.")}</p></div>}
    <button type="button" className="dns-print-button" onClick={printSetup}>{t("Print setup instructions")}</button>
    {printing && createPortal(<DnsPrintSheet address={address} steps={steps} osSteps={osSteps} portNote={setup.port_note} port={setup.dns_port} />, document.body)}
    <div className="dns-guide-step">
      <Sub>{t("The address to use")}</Sub>
      {address
        ? <><p>{t("Type this as the DNS server:")}</p><CopyValue value={address} label={t("DNS address {address}", { address })} /></>
        : container ? <p>{t("Home Radar runs inside a container (Docker), so it can't see this computer's address. Use the address of the computer that runs Docker. Your router's list of devices shows it.")}{opened && <> {t("You opened this page at {address}, so it's probably that one.", { address: opened })}</>}</p>
        : <p className="subtle">{t("Home Radar couldn't work out its own address on your network. Check that this computer is connected to your home Wi-Fi or Ethernet, then reload.")}</p>}
      {setup.port_note && <div className="notice warn" role="note"><p>{tServer(setup.port_note, { port: setup.dns_port })}</p></div>}
    </div>
    <KeepAddress address={setup.address} as={Sub} onChange={(next) => { setSetup((current) => ({ ...current, address: next })); onAddressChange?.(next); }} />
    {setup.undo_steps && <div className="dns-guide-step rescue-offer" data-testid="rescue-offer">
      <Sub>{t("Before you change anything: the rescue card")}</Sub>
      <p>{t("If this computer ever stops, websites won't open at home until someone changes the setting back. This one-page card tells anyone in the house what to do. Print it now, while the internet works, and write your old DNS value on it.")}</p>
      <p><RescueCardButton setup={setup} /></p>
    </div>}
    <div className="dns-guide-step">
      <Sub>{t("Best way: change your router once")}</Sub>
      <p className="subtle">{t("This covers nearly every device at home, including ones you can't change yourself. A device with its own DNS setting or a VPN can still skip Home Radar.")}</p>
      <div className="notice" role="note"><p>{t("Before you change your router, write down the DNS setting it has now. If this computer is ever off, websites stop opening on the devices that use it. Turn it back on, or put the old setting back, and they open again.")}</p></div>
      {steps.length ? <ol className="step-list">{steps.map((step, index) => <li key={index}>{tServer(step, vars)}</li>)}</ol> : <p className="subtle">{t("No router steps available.")}</p>}
    </div>
    {notes.length > 0 && <div className="dns-guide-step">
      <Sub>{t("If your router won't let you change DNS")}</Sub>
      {notes.map((note, index) => <details className="isp-note" key={index}>
        <summary>{tServer(note.title)}</summary>
        <p>{tServer(note.note)}</p>
        {note.alternatives?.length > 0 && <><p><b>{t("What you can do instead")}</b></p><ul>{note.alternatives.map((item, i) => <li key={i}>{tServer(item)}</li>)}</ul></>}
      </details>)}
    </div>}
    <div className="dns-guide-step">
      <Sub>{t("Or set it on one device")}</Sub>
      <div className="notice" role="note"><p>{t("If this computer is off, websites won't open on that device. To undo this, set DNS back to Automatic.")}</p></div>
      <div className="tab-row" role="tablist" aria-label={t("Choose a kind of device")}>
        {DEVICE_TABS.map((item, index) => <button key={item.key} role="tab" id={`dns-tab-${item.key}`} aria-selected={tab === item.key} aria-controls="dns-tab-panel" tabIndex={tab === item.key ? 0 : -1} ref={(node) => { tabRefs.current[item.key] = node; }} className={tab === item.key ? "selected" : ""} onClick={() => setTab(item.key)} onKeyDown={(event) => onKey(event, index)}>{t(item.label)}</button>)}
      </div>
      <div id="dns-tab-panel" role="tabpanel" aria-labelledby={`dns-tab-${tab}`} tabIndex={0}>
        {deviceSteps.length ? <ol className="step-list">{deviceSteps.map((step, index) => <li key={index}>{tServer(step, vars)}</li>)}</ol> : <p className="subtle">{t("No steps available for this kind of device.")}</p>}
      </div>
    </div>
  </section>;
}
