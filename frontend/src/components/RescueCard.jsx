import React, { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Modal } from "./Modal";
import { DEVICE_TABS } from "../lib/deviceTabs";
import { NO_ADDRESS, openedAt } from "../lib/homeAddress";
import { getProtectionSetup } from "../lib/protectionApi";
import { LANGUAGES, getLanguage, t, translateTo } from "../lib/i18n";
import { tServer } from "../lib/backendText";
import { usePrintSheet } from "../hooks/usePrintSheet";

// This dashboard by number: names can't be looked up while websites don't open. The port the
// browser uses right now is the right one even behind Docker's port mapping.
export function dashboardUrl(setup, location = window.location) {
  const host = setup.dashboard_on_network ? setup.recommended_dns || openedAt(location) : "127.0.0.1";
  if (!host) return null;
  const port = location.protocol === "http:" && !setup.address?.simulated ? location.port : String(setup.dashboard_port || 8000);
  return `http://${host}${port && port !== "80" ? `:${port}` : ""}`;
}

const Blank = ({ label }) => <p className="rescue-blank"><span>{label}</span><i /></p>;

// The card itself, one printed page, in `language` whatever the dashboard uses.
export function RescueSheet({ setup, language }) {
  const t = (text, vars) => translateTo(language, text, vars);
  const undo = setup.undo_steps || {};
  const address = setup.recommended_dns || openedAt();
  const router = setup.address?.router;
  // What is typed into the router: after a move that is still the old address.
  const typed = setup.undo_address || openedAt() || NO_ADDRESS;
  const steps = (key) => <ol>{(undo[key] || []).map((step) => <li key={step}>{tServer(step.replace(NO_ADDRESS, typed), { address: typed, router }, t)}</li>)}</ol>;
  const url = dashboardUrl(setup);
  return <article className="rescue-card" lang={language}>
    <h3 className="rescue-title">{t("No internet? Do this first.")}</h3>
    <p className="rescue-lead">{t("All devices at home look up websites through the Home Radar computer. If it stops, websites don't open. You can undo that in five minutes.")}</p>
    {setup.address?.simulated && <p className="rescue-demo">{t("This is a demo, so these addresses are made up.")}</p>}
    <div className="rescue-facts">
      <p><span>{address ? t("Home Radar's address") : t("Home Radar's address (write it here)")}</span><b>{address || " "}</b></p>
      <p><span>{router ? t("Your router's address") : t("Your router's address (write it here)")}</span><b>{router || " "}</b></p>
      <p><span>{t("Old DNS value (write it down before you change it)")}</span><b className="rescue-write"> </b></p>
    </div>
    <h4>{t("1. Is it Home Radar?")}</h4>
    <ol>
      <li>{t("Check that the Home Radar computer is on and connected. If it was off, turn it on and wait five minutes.")}</li>
      <li>{!url ? t("On a phone that uses the home Wi-Fi, open a web browser and type Home Radar's address from the box above.")
        : setup.dashboard_on_network ? t("On a phone that uses the home Wi-Fi, open {url}", { url }) : t("On the Home Radar computer, open {url}", { url })}
        <ul>
          <li><b>{t("It doesn't open:")}</b> {t("Home Radar is probably the cause. Do part 2.")}</li>
          <li><b>{t("It asks for a six-digit code:")}</b> {t("Home Radar is on. Use a phone that already has Home Radar, or restart the router, wait five minutes, and do part 2 if websites still don't open.")}</li>
          <li><b>{t("It opens, and Internet health says your internet is down:")}</b> {t("it's not Home Radar. Restart the router. If that doesn't help, call your internet company.")}</li>
          <li><b>{t("It opens, and Internet health says your internet works:")}</b> {t("if websites still don't open, do part 2.")}</li>
        </ul>
      </li>
    </ol>
    <h4>{t("2. Put the router back")}</h4>
    <p>{t("The router's page opens even without internet, from a device on the home Wi-Fi.")}</p>
    {steps("router")}
    <h4>{t("If you changed single devices instead of the router")}</h4>
    <div className="rescue-devices">{DEVICE_TABS.map((item) => <section key={item.key} data-device={item.key}><h5>{t(item.label)}</h5>{steps(item.key)}</section>)}</div>
    <p className="rescue-after">{t("Websites open again, but Home Radar doesn't block anything until you set it up again.")}</p>
    <h4>{t("Someone who can help")}</h4>
    <div className="rescue-helper"><Blank label={t("Name")} /><Blank label={t("Phone")} /></div>
  </article>;
}

const PRINT_CLASS = "printing-rescue-card";

export function RescueCardDialog({ setup: provided, onClose }) {
  const [setup, setSetup] = useState(provided || null);
  const [failed, setFailed] = useState(false);
  const [language, setCardLanguage] = useState(getLanguage());
  const [printing, print] = usePrintSheet(PRINT_CLASS);
  const load = useCallback(() => {
    setFailed(false);
    getProtectionSetup().then(setSetup).catch(() => setFailed(true));
  }, []);
  useEffect(() => { if (!provided) load(); }, [provided, load]);
  return <Modal className="rescue-dialog" backdropClassName="whats-new-backdrop" labelledBy="rescue-dialog-title" onClose={onClose} closeOnBackdrop>
    <div className="rescue-dialog-head">
      <h2 id="rescue-dialog-title" tabIndex={-1} data-modal-initial>{t("Rescue card for the fridge")}</h2>
      <button type="button" onClick={onClose}>{t("Close")}</button>
    </div>
    <p>{t("Print it and keep it where everyone can find it. This page may not open when you need it. No printer? Save it as a PDF from the print window, or take a photo of the screen, and keep it on your phone.")}</p>
    <div className="rescue-tools">
      <div className="tab-row" role="group" aria-label={t("Language of the card")}>
        {LANGUAGES.map((item) => <button key={item.code} type="button" lang={item.code} aria-pressed={language === item.code} className={language === item.code ? "selected" : ""} onClick={() => setCardLanguage(item.code)}>{item.label}</button>)}
      </div>
      <button type="button" className="primary" onClick={print} disabled={!setup}>{t("Print the card")}</button>
    </div>
    {failed && <p className="inline-error" role="alert">{t("Home Radar couldn't load the setup steps.")} <button type="button" onClick={load}>{t("Try again")}</button></p>}
    {!setup && !failed && <p className="empty">{t("Loading the setup steps…")}</p>}
    {setup && <div className="rescue-preview"><RescueSheet setup={setup} language={language} /></div>}
    {printing && setup && createPortal(<div className="rescue-print" data-testid="rescue-print" aria-hidden="true"><RescueSheet setup={setup} language={language} /></div>, document.body)}
  </Modal>;
}

// A button that opens the card. With no `setup` the dialog loads it when it opens.
export function RescueCardButton({ setup, className }) {
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" className={className} onClick={() => setOpen(true)}>{t("Open the rescue card")}</button>
    {open && <RescueCardDialog setup={setup} onClose={() => setOpen(false)} />}
  </>;
}
