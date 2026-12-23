import React, { useEffect, useRef } from "react";
import { Icon } from "../icons";
import { RescueCardButton } from "./RescueCard";
import { useSaving } from "../hooks/useSaving";
import { confirmAddress } from "../lib/protectionApi";
import { t } from "../lib/i18n";

const OldAndNew = ({ old, next }) => <dl className="address-change">
  <div><dt>{t("Old address")}</dt><dd>{old}</dd></div>
  <div><dt>{t("New address")}</dt><dd>{next}</dd></div>
</dl>;

const OpenRouter = ({ router }) => <li>{t("Open your router's settings page and sign in.")}{router && <> {t("It's usually at {address}.", { address: router })}</>}</li>;

function Confirm({ address, onConfirmed }) {
  const { busy, error, save, button } = useSaving();
  const confirm = () => save(async () => onConfirmed(await confirmAddress(address)));
  return <>
    <div className="hero-actions"><button type="button" className="primary" onClick={confirm} {...button}>{busy ? t("Saving…") : t("Yes, I moved it")}</button></div>
    {error && <p className="inline-error" role="alert">{error}</p>}
  </>;
}

// Another network: a laptop out of the house, a VPN, or a new router. Only the family knows
// which, and the wrong steps would break a home that works, so those stay closed at first.
function OtherNetwork({ address, onConfirmed }) {
  const { expected: old, address: now } = address;
  return <section className="protection-hero warn address-moved" aria-labelledby="address-moved-title" data-testid="address-moved">
    <span className="protection-hero-icon"><Icon name="alerts" /></span>
    <div>
      <h2 id="address-moved-title">{t("Home Radar is on a different network")}</h2>
      <p className="lead">{t("Is this computer away from home or using a VPN? Then change nothing. This message goes away when it's back.")}</p>
      <OldAndNew old={old} next={now} />
      <details className="isp-note">
        <summary>{t("It's at home and I have a new router")}</summary>
        <ol className="step-list">
          <OpenRouter router={address.router} />
          <li>{t("Set the DNS server to {new}. If you set {old} on single devices instead, change it on each one.", { old, new: now })}</li>
          <li>{t("Save, then turn Wi-Fi off and back on, on all your devices.")}</li>
          <li>{t("Come back here and press the button below.")}</li>
        </ol>
        <Confirm address={now} onConfirmed={onConfirmed} />
      </details>
    </div>
  </section>;
}

// Takes the place of the usual "am I protected?" answer while the router may still send
// devices to an address this computer no longer has. `address` is the `address` block of
// GET /protection/status.
export function AddressMoved({ address, onConfirmed }) {
  if (address.other_network) return <OtherNetwork address={address} onConfirmed={onConfirmed} />;
  const { expected: old, address: now } = address;
  return <section className="protection-hero bad address-moved" aria-labelledby="address-moved-title" data-testid="address-moved">
    <span className="protection-hero-icon"><Icon name="alerts" /></span>
    <div>
      <h2 id="address-moved-title">{t("Home Radar's address changed")}</h2>
      <p className="lead">{address.in_use === false
        ? t("No other device has used Home Radar yet, so this only matters if you already changed your router. If you did, it needs the new address.")
        : t("If your router uses Home Radar, it may still send devices to the old address, and then websites don't open at home. You can fix it in a few minutes.")}</p>
      <OldAndNew old={old} next={now} />
      <p>{t("Is this computer away from home right now? Then change nothing. This message goes away when it's back.")}</p>
      {address.other_connection && <p className="notice">{t("This computer also changed its connection, from cable to Wi-Fi or the other way around. Going back to the earlier one fixes this too.")}</p>}
      <ol className="step-list">
        <OpenRouter router={address.router} />
        <li>{t("Find the DNS server {old} and change it to {new}. If you set it on single devices instead, change it on each one.", { old, new: now })}</li>
        <li>{t("Save, then turn Wi-Fi off and back on, on all your devices.")}</li>
        <li>{t("Come back here and press the button below.")}</li>
      </ol>
      <Confirm address={now} onConfirmed={onConfirmed} />
    </div>
  </section>;
}

// The family said the router has the new address, and minutes later no device has asked there.
export function AddressNotFound({ address }) {
  const { address: now, waiting: { old } } = address;
  return <section className="protection-hero warn address-moved" aria-labelledby="address-moved-title" data-testid="address-not-found">
    <span className="protection-hero-icon"><Icon name="alerts" /></span>
    <div>
      <h2 id="address-moved-title">{t("Your devices haven't found the new address yet")}</h2>
      <p className="lead">{t("None of your devices has asked Home Radar at its new address so far. Check the router once more:")}</p>
      <OldAndNew old={old} next={now} />
      <ol className="step-list">
        <OpenRouter router={address.router} />
        <li>{t("Make sure the DNS server is {new}, not {old}. If you set it on single devices instead, check each one.", { old, new: now })}</li>
        <li>{t("Save, then turn Wi-Fi off and back on, on all your devices.")}</li>
        <li>{t("Open a website on one of them. This page notices by itself.")}</li>
      </ol>
      <p className="address-moved-help">{t("Do websites still not open at home? The rescue card says how to put the router back.")}</p>
      <div className="hero-actions"><RescueCardButton /></div>
    </div>
  </section>;
}

// The line that thanks the family, with the reminder that the card on the fridge is now wrong.
// It takes the focus when it appears, because the button that was pressed is gone.
export function AddressConfirmed({ address, focus, reprint }) {
  const note = useRef(null);
  useEffect(() => { if (focus) note.current?.focus(); }, [focus, address]);
  return <div className="notice good address-confirmed" ref={note} tabIndex={-1} data-testid="address-confirmed">
    <p className="address-steady" role="status"><Icon name="check" /><span>{t("Thank you. Home Radar now expects your devices at {address}. To stop this from happening again, see “Keep this address” below.", { address })}</span></p>
    {reprint && <div className="address-reprint"><p>{t("Your printed rescue card has the old address. Print a new one.")}</p><RescueCardButton /></div>}
  </div>;
}

// A cable and Wi-Fi at once give this computer two addresses, and which one the router has
// can't be seen from here. Guessing wrong would raise a false alarm later, so it asks.
export function AddressChoice({ choices, onChosen }) {
  const { error, save, button } = useSaving();
  return <section className="panel address-choice" aria-labelledby="address-choice-title" data-testid="address-choice">
    <h2 id="address-choice-title">{t("Which address is in your router?")}</h2>
    <p>{t("This computer has more than one address, usually because a cable and Wi-Fi are both connected. Home Radar can warn you when the one your router uses changes, but it can't see which one that is. Look at the DNS server in your router, then choose it here:")}</p>
    <div className="address-choice-buttons">{choices.map((item) => <button key={item} type="button" onClick={() => save(async () => onChosen(await confirmAddress(item)))} {...button}>{item}</button>)}</div>
    {error && <p className="inline-error" role="alert">{error}</p>}
  </section>;
}
