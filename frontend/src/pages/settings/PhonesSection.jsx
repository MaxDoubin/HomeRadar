import React, { useEffect, useState } from "react";
import { api, setStoredToken } from "../../api";
import { Notice } from "../../components/Notice";

export function PhonesSection() {
  const [pairing, setPairing] = useState(null); // {code, expiresAt}
  const [pairError, setPairError] = useState("");
  const [pairBusy, setPairBusy] = useState(false);
  const [regenMessage, setRegenMessage] = useState("");
  const [regenBusy, setRegenBusy] = useState(false);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!pairing) return;
    const interval = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(interval);
  }, [pairing]);
  const pairRemaining = pairing ? Math.max(0, Math.round((pairing.expiresAt - now) / 1000)) : 0;
  useEffect(() => { if (pairing && pairRemaining <= 0) setPairing(null); }, [pairRemaining, pairing]);
  const startPairing = async () => {
    setPairBusy(true);
    setPairError("");
    try {
      const result = await api("/pair/start", { method: "POST" });
      setPairing({ code: result.code, expiresAt: Date.now() + result.expires_in * 1000 });
    } catch (err) {
      setPairError(err.message);
    } finally {
      setPairBusy(false);
    }
  };
  const regenerateToken = async () => {
    setRegenBusy(true);
    setRegenMessage("");
    try {
      const result = await api("/pair/regenerate", { method: "POST" });
      setStoredToken(result.token);
      setRegenMessage("Token regenerated");
    } catch (err) {
      setRegenMessage(err.message);
    } finally {
      setRegenBusy(false);
    }
  };
  return <div className="settings-group">
    <h2>Phones and tablets</h2>
    <div className="panel">
      <div className="setting-row">
        <div><b>Pair the mobile app</b><p className="subtle">Get a one-time code, then type it into the Home Radar app on your phone.</p></div>
        {pairing
          ? <div className="pairing-code-block"><strong className="pairing-code mono">{pairing.code}</strong><small>Expires in {pairRemaining}s</small></div>
          : <button onClick={startPairing} disabled={pairBusy}>{pairBusy ? "Generating…" : "Generate pairing code"}</button>}
      </div>
      {pairError && <Notice tone="warn" text={pairError} />}
      <div className="setting-row">
        <div><b>Sign out every phone</b><p className="subtle">Creates a new access token, so paired phones have to pair again.</p></div>
        <button onClick={regenerateToken} disabled={regenBusy}>{regenBusy ? "Regenerating…" : "Regenerate token"}</button>
      </div>
      {regenMessage && <Notice tone={regenMessage === "Token regenerated" ? "good" : "warn"} text={regenMessage} />}
    </div>
  </div>;
}
