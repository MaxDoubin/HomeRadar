import React, { useState } from "react";
import { api } from "../api";
import { explainAlert } from "../insights";
import { blockedText } from "../lib/dnsApi";
import { t } from "../lib/i18n";

export function SimulatedTag({ alert, simulated = explainAlert(alert).simulated }) {
  return simulated ? <em className="sim-tag" title={t("Created by demo mode, not a real detection")}>{t("Simulated")}</em> : null;
}

// Server-provided actions are data, not trusted code. Only a write to one numbered device
// or alert (optionally one sub-resource, e.g. /devices/5/authorization) may be called:
// no query strings, encoded characters, absolute URLs or other API areas.
const ACTION_PATH = /^\/(devices|alerts)\/[0-9]{1,12}(\/[a-z][a-z-]{0,40})?$/;
const ACTION_METHODS = new Set(["PATCH", "POST", "PUT", "DELETE"]);

export function isSafeAction(action) {
  if (!action || typeof action.path !== "string" || typeof action.label !== "string" || !action.label.trim()) return false;
  if (!ACTION_PATH.test(action.path)) return false;
  return ACTION_METHODS.has(String(action.method || "").toUpperCase());
}

export function serverActions(alert) {
  return Array.isArray(alert?.actions) ? alert.actions.filter(isSafeAction) : [];
}

function ServerActions({ alert, actions, onResolve }) {
  const [busy, setBusy] = useState("");
  const [confirming, setConfirming] = useState("");
  const [done, setDone] = useState("");
  const [error, setError] = useState("");
  const key = (action, index) => String(action.id ?? index);
  const run = async (action, id) => {
    setBusy(id);
    setConfirming("");
    setError("");
    setDone("");
    try {
      const options = { method: action.method.toUpperCase() };
      if (action.body != null) options.body = JSON.stringify(action.body);
      const reply = await api(action.path, options);
      setDone(action.id === "approve" ? t("Device approved.") : action.id === "block" ? blockedText(reply, t("Device blocked.")) : t("Done."));
      // The action is finished even if the follow-up refresh fails; onResolve reports its own errors.
      if (onResolve) await Promise.resolve(onResolve(alert.id)).catch(() => {});
    } catch (err) {
      setError(err?.message || t("That didn't work. Try again."));
    } finally {
      setBusy("");
    }
  };
  const pending = actions.map((action, index) => [action, key(action, index)]).find(([, id]) => id === confirming);
  return <>
    {pending ? <div className="alert-actions" role="group" aria-label={t("Confirm blocking this device")}>
      <span>{t("Block this device? Websites and most apps will stop working on it while it uses Home Radar. It stays on your Wi-Fi.")}</span>
      <button className="danger-button" onClick={() => run(pending[0], pending[1])}>{t("Yes, block it")}</button>
      <button onClick={() => setConfirming("")}>{t("Cancel")}</button>
    </div> : <div className="alert-actions">
      {actions.map((action, index) => {
        const id = key(action, index);
        const danger = action.id === "block";
        const label = busy === id ? (danger ? t("Blocking…") : t("Saving…")) : t(action.label);
        return <button key={id} className={danger ? "danger-button" : action.id === "approve" ? "primary" : undefined} disabled={!!busy} onClick={() => (danger ? setConfirming(id) : run(action, id))}>{label}</button>;
      })}
    </div>}
    {done && <p className="good-text" role="status">{done}</p>}
    {error && <p className="inline-error" role="alert">{error}</p>}
  </>;
}

export function AlertGuide({ alert, onAct, onResolve, onNavigate }) {
  const guide = explainAlert(alert);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const act = async (state) => {
    setBusy(state === 2 ? "block" : "trust");
    setError("");
    try {
      await onAct(alert, state);
    } catch (err) {
      setError(err.message || t("That didn't work. Try again."));
    } finally {
      setBusy("");
    }
  };
  const provided = serverActions(alert);
  // Server-provided actions replace the generic buttons so a device never shows two ways to
  // block it. An empty list means the decision was already made somewhere else: no buttons.
  const decided = Array.isArray(alert?.actions) && alert.actions.length === 0;
  const showActions = provided.length === 0 && !decided && onAct && (guide.canBlock || guide.canTrust);
  return <div className="alert-guide">
    <p><b>{t("What this means")}</b>{guide.meaning}</p>
    <p><b>{t("What to do")}</b>{guide.action}</p>
    {guide.page && onNavigate && <div className="alert-actions"><button className="primary" onClick={() => onNavigate(guide.page)}>{t("See how to fix it")}</button></div>}
    {guide.kind === "setup" && onNavigate && <div className="alert-actions"><button className="primary" onClick={() => onNavigate("Settings", "email")}>{t("Go to Weekly email")}</button></div>}
    {provided.length > 0 && <ServerActions alert={alert} actions={provided} onResolve={onResolve} />}
    {showActions && <div className="alert-actions">
      {guide.canBlock && <button className="danger-button" onClick={() => act(2)} disabled={!!busy}>{busy === "block" ? t("Blocking…") : t("Block this device")}</button>}
      {guide.canTrust && <button onClick={() => act(1)} disabled={!!busy}>{busy === "trust" ? t("Saving…") : t("It's mine, trust it")}</button>}
    </div>}
    {error && <p className="inline-error">{error}</p>}
  </div>;
}
