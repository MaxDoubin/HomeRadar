import React, { useState } from "react";
import { Icon } from "../icons";
import { RescueCardButton } from "./RescueCard";
import { useSaving } from "../hooks/useSaving";
import { checkLanAccess } from "../lib/protectionApi";
import { t } from "../lib/i18n";

// Takes the place of the usual "am I protected?" answer while the Mac that Home Radar runs on
// does not let it talk to the devices at home. `access` is the `lan_access` block of
// GET /protection/status; `onChange` hears when a new look found anything else.
export function MacHoldsBack({ access, onChange }) {
  const { busy, error, save, button } = useSaving();
  const [still, setStill] = useState(false);
  const check = () => save(async () => {
    setStill(false);
    const { state } = await checkLanAccess();
    if (state === "held_back") setStill(true);
    else await onChange();
  });
  return <section className={`protection-hero ${access.in_use ? "bad" : "warn"} address-moved`} aria-labelledby="mac-holds-back-title" data-testid="mac-holds-back">
    <span className="protection-hero-icon"><Icon name="alerts" /></span>
    <div>
      <h2 id="mac-holds-back-title">{t("Your Mac is holding Home Radar back")}</h2>
      <p className="lead">{access.in_use
        ? t("It won't let Home Radar talk to the devices in your home, so websites may not open on them.")
        : t("It won't let Home Radar talk to the devices in your home. Home Radar can't find most of them, and may not be able to answer them.")}</p>
      <ol className="step-list">
        <li>{t("On the Mac that runs Home Radar, open the Apple menu and choose System Settings.")}</li>
        <li>{t("Choose Privacy & Security, then Local Network.")}</li>
        <li>{t("Turn on Home Radar.")}</li>
        <li>{t("Come back here and press Check again.")}</li>
      </ol>
      <div className="hero-actions"><button type="button" className="primary" onClick={check} {...button}>{busy ? t("Checking…") : t("Check again")}</button></div>
      <div role="status">{still && !busy && <p className="address-moved-help">{t("Your Mac still isn't letting Home Radar through. If the switch next to Home Radar is on, quit Home Radar and open it again.")}</p>}</div>
      {error && <p className="inline-error" role="alert">{error}</p>}
      <p className="address-moved-help">{t("Home Radar isn't in the list? Quit it, open it again, and choose Allow when your Mac asks.")}</p>
      <p className="address-moved-help">{t("To quit Home Radar, closing its window isn't enough: with Home Radar in front, hold down the Command key (⌘) and press Q.")}</p>
      {access.in_use && <>
        <p className="address-moved-help">{t("Do websites not open at home right now? Set your router's DNS back to automatic until this is fixed.")}</p>
        <div className="hero-actions"><RescueCardButton /></div>
      </>}
    </div>
  </section>;
}

// Says that it worked. The page gives it the focus when the button that had it is gone.
export function MacLetsGo() {
  return <div className="notice good address-confirmed" tabIndex={-1} data-testid="mac-lets-go">
    <p className="address-steady"><Icon name="check" /><span>{macLetsGoText()}</span></p>
  </div>;
}

export const macLetsGoText = () => t("Your Mac lets Home Radar through now. Home Radar is looking for your devices again, which can take a minute or two.");

// What a scan or a list of devices is worth while the Mac holds Home Radar back.
export const scanHeldBackText = () => t("Your Mac is holding Home Radar back, so this scan couldn't find most of your devices.");

// One line above a list that can't be complete meanwhile, with the way to the steps.
export function MacHidesDevices({ onNavigate }) {
  return <p className="notice warn mac-hides-devices" data-testid="mac-hides-devices">
    {t("Your Mac is holding Home Radar back, so most of your devices may be missing here.")}{" "}
    <button type="button" className="link-button" onClick={() => onNavigate?.("Protection")}>{t("See how to fix it")}</button>
  </p>;
}
