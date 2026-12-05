import React, { useState } from "react";
import { explainAlert } from "../insights";

export function SimulatedTag({ alert }) {
  return explainAlert(alert).simulated ? <em className="sim-tag" title="Created by demo mode, not a real detection">Simulated</em> : null;
}

export function AlertGuide({ alert, onAct }) {
  const guide = explainAlert(alert);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const act = async (state) => {
    setBusy(state === 2 ? "block" : "trust");
    setError("");
    try {
      await onAct(alert, state);
    } catch (err) {
      setError(err.message || "That didn't work. Try again.");
    } finally {
      setBusy("");
    }
  };
  const showActions = onAct && (guide.canBlock || guide.canTrust);
  return <div className="alert-guide">
    <p><b>What this means</b>{guide.meaning}</p>
    <p><b>What to do</b>{guide.action}</p>
    {showActions && <div className="alert-actions">
      {guide.canBlock && <button className="danger-button" onClick={() => act(2)} disabled={!!busy}>{busy === "block" ? "Blocking…" : "Block this device"}</button>}
      {guide.canTrust && <button onClick={() => act(1)} disabled={!!busy}>{busy === "trust" ? "Saving…" : "It's mine, trust it"}</button>}
    </div>}
    {error && <p className="inline-error">{error}</p>}
  </div>;
}
