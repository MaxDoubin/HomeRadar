import React, { useState } from "react";
import { Icon } from "../icons";
import { confirmAddress } from "../lib/protectionApi";
import { t } from "../lib/i18n";
import { tServer } from "../lib/serverText";

// Takes the place of the usual "am I protected?" answer while the router still sends
// devices to an address this computer no longer has. `address` is the `address` block of
// GET /protection/status.
export function AddressMoved({ address, onConfirmed }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { expected: old, address: now } = address;
  const confirm = async () => {
    setBusy(true);
    setError("");
    try {
      await onConfirmed(await confirmAddress(now));
    } catch (err) {
      setError(tServer(err.message) || t("That didn't work. Try again."));
      setBusy(false);
    }
  };
  return <section className="protection-hero bad address-moved" aria-labelledby="address-moved-title" data-testid="address-moved">
    <span className="protection-hero-icon"><Icon name="alerts" /></span>
    <div>
      <h2 id="address-moved-title">{t("Home Radar's address changed")}</h2>
      <p className="lead">{t("Your router still sends devices to the old address, so websites may not open at home. You can fix it in a few minutes.")}</p>
      <dl className="address-change">
        <div><dt>{t("Old address")}</dt><dd>{old}</dd></div>
        <div><dt>{t("New address")}</dt><dd>{now}</dd></div>
      </dl>
      {address.other_network && <p className="notice warn">{t("This is a different network than before. If this computer is away from home or using a VPN, change nothing: bring it back home or turn the VPN off, and this message goes away by itself.")}</p>}
      {address.other_connection && <p className="notice">{t("This computer also changed its connection, from cable to Wi-Fi or the other way around. Going back to the earlier one fixes this too.")}</p>}
      <ol className="step-list">
        <li>{t("Open your router's settings page and sign in.")}{address.router && <> {t("It's usually at {address}.", { address: address.router })}</>}</li>
        <li>{t("Find the DNS server {old} and change it to {new}. If you set it on single devices instead, change it on each one.", { old, new: now })}</li>
        <li>{t("Save, then turn Wi-Fi off and back on, on all your devices.")}</li>
        <li>{t("Come back here and press the button below.")}</li>
      </ol>
      <div className="hero-actions"><button type="button" className="primary" onClick={confirm} disabled={busy}>{busy ? t("Saving…") : t("Yes, I moved it")}</button></div>
      {error && <p className="inline-error" role="alert">{error}</p>}
    </div>
  </section>;
}
