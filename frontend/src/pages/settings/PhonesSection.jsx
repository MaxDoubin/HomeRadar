import React, { useEffect, useRef, useState } from "react";
import { api, setStoredToken } from "../../api";
import { Notice } from "../../components/Notice";
import { t } from "../../lib/i18n";
import { InfoTip } from "../../components/InfoTip";
import { SettingsGroup } from "./SettingsGroup";

// The address this browser itself uses is the one that surely works. On the computer that
// runs Home Radar that is only "this computer", so there the server's own answer is used.
function applianceAddress(fromServer) {
  const { hostname, host } = window.location;
  return /^(localhost|127\.|\[?::1)/.test(hostname) ? fromServer : host;
}

export function PhonesSection() {
  const [pairing, setPairing] = useState(null); // {code, expiresAt}
  const [pairError, setPairError] = useState("");
  const [pairBusy, setPairBusy] = useState(false);
  const [regenMessage, setRegenMessage] = useState(null); // {tone, text}
  const [confirming, setConfirming] = useState(false);
  const [regenBusy, setRegenBusy] = useState(false);
  const signOutButton = useRef(null);
  const cancelButton = useRef(null);
  const wasConfirming = useRef(false);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!pairing) return;
    const interval = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(interval);
  }, [pairing]);
  // Keep keyboard focus with the user as the confirmation opens and closes.
  useEffect(() => {
    if (confirming) cancelButton.current?.focus();
    else if (wasConfirming.current) signOutButton.current?.focus();
    wasConfirming.current = confirming;
  }, [confirming]);
  // The button gives way to the code, and back again when it expires: focus goes along.
  const pairSlot = useRef(null);
  const hadPairing = useRef(false);
  useEffect(() => {
    if (Boolean(pairing) === hadPairing.current) return;
    hadPairing.current = Boolean(pairing);
    const focused = document.activeElement;
    if (!focused || focused === document.body) pairSlot.current?.focus();
  }, [pairing]);
  const pairRemaining = pairing ? Math.max(0, Math.round((pairing.expiresAt - now) / 1000)) : 0;
  useEffect(() => { if (pairing && pairRemaining <= 0) setPairing(null); }, [pairRemaining, pairing]);
  const startPairing = async () => {
    setPairBusy(true);
    setPairError("");
    try {
      const result = await api("/pair/start", { method: "POST" });
      setPairing({ code: result.code, address: applianceAddress(result.address), localOnly: result.local_only, expiresAt: Date.now() + result.expires_in * 1000 });
    } catch (err) {
      setPairError(err.message || t("Couldn't make a pairing code. Try again."));
    } finally {
      setPairBusy(false);
    }
  };
  const regenerateToken = async () => {
    setRegenBusy(true);
    setRegenMessage(null);
    try {
      const result = await api("/pair/regenerate", { method: "POST" });
      setStoredToken(result.token);
      setConfirming(false);
      setRegenMessage({ tone: "good", text: t("Done. Every other phone is signed out and will need a new pairing code. This browser stays signed in.") });
    } catch (err) {
      setRegenMessage({ tone: "warn", text: err.message || t("Couldn't sign out the phones. Nothing was changed. Try again.") });
    } finally {
      setRegenBusy(false);
    }
  };
  return <SettingsGroup id="phones" title={t("Phones & tablets")} intro={t("Connect the Home Radar app on a phone, or sign phones out if one is lost.")}>
    <div className="panel">
      <div className="setting-row">
        <div><b>{t("Pair the mobile app")} <InfoTip term="pairing_code" /></b><p className="subtle">{t("Get a one-time code, then type it into the Home Radar app on your phone.")}</p></div>
        {pairing
          ? <div className="pairing-code-block" ref={pairSlot} tabIndex={-1}><strong className="pairing-code mono">{pairing.code}</strong><small>{t("Expires in {seconds}s", { seconds: pairRemaining })}</small></div>
          : <button ref={pairSlot} onClick={startPairing} disabled={pairBusy}>{pairBusy ? t("Generating…") : t("Generate pairing code")}</button>}
      </div>
      {pairing?.address && <p className="subtle pairing-address">{t("The phone must show this address before you type the code:")} <b className="mono">{pairing.address}</b>. {t("If it shows another one, type this address into the app instead.")}</p>}
      {pairing && !pairing.address && <p className="subtle pairing-address">{pairing.localOnly
        ? t("This Home Radar only answers on this computer, so a phone can't connect to it. Install Home Radar on a Raspberry Pi or a spare computer to use the phone app.")
        : t("Home Radar can't tell its own address here. In the phone app, type the Wi-Fi address of this computer instead of picking one from the list.")}</p>}
      {pairError && <Notice tone="warn" text={pairError} />}
      <div className="setting-row">
        <div><b>{t("Sign out every phone")} <InfoTip term="token" /></b><p className="subtle">{t("Use this if a phone is lost or shared. It makes a new secret key, so every paired phone has to pair again.")}</p></div>
        {!confirming && <button ref={signOutButton} onClick={() => { setConfirming(true); setRegenMessage(null); }}>{t("Sign out every phone")}</button>}
      </div>
      {confirming && <div className="confirm-box" role="group" aria-label={t("Confirm signing out every phone")}>
        <p><b>{t("Sign out every phone?")}</b> {t("Every paired phone and tablet will stop working until you pair it again with a new code. This browser stays signed in.")}</p>
        <div className="button-pair">
          <button className="danger-button" onClick={regenerateToken} disabled={regenBusy}>{regenBusy ? t("Signing out…") : t("Yes, sign them all out")}</button>
          <button ref={cancelButton} onClick={() => setConfirming(false)} disabled={regenBusy}>{t("Cancel")}</button>
        </div>
      </div>}
      {regenMessage && <Notice tone={regenMessage.tone} text={regenMessage.text} />}
    </div>
  </SettingsGroup>;
}
