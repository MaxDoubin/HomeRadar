import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Notice } from "./Notice";
import { t } from "../lib/i18n";

const MODE_LABELS = {
  off: "Off",
  block: "Block new devices",
  guest_limited: "Guest-limited",
};
const MODE_HINTS = {
  off: "New devices get online right away.",
  block: "New devices have no internet until you approve them.",
  guest_limited: "New devices get limited, filtered internet until you approve them.",
};
const DEFAULT_MODES = ["off", "block", "guest_limited"];
const PASS_HOURS = [1, 4, 24];

export function formatRemaining(seconds) {
  const total = Math.max(0, Number(seconds) || 0);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (hours && minutes) return t("{hours} h {minutes} min left", { hours, minutes });
  if (hours) return t("{hours} h left", { hours });
  if (minutes) return t("{minutes} min left", { minutes });
  return t("Less than a minute left");
}

const deviceName = (device) => device.hostname || device.vendor || device.ip || device.mac || t("Unknown device");

// Approve-before-access: household mode plus the queue of devices waiting for a decision.
export function QuarantineControls() {
  const [settings, setSettings] = useState(null);
  const [devices, setDevices] = useState([]);
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState(null);

  const loadDevices = useCallback(async () => {
    const list = await api("/quarantine/devices");
    setDevices(Array.isArray(list) ? list : []);
  }, []);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [current, list] = await Promise.all([api("/settings/quarantine"), api("/quarantine/devices")]);
        if (!alive) return;
        setSettings(current);
        setDevices(Array.isArray(list) ? list : []);
      } catch (err) {
        if (alive) setNotice({ tone: "warn", text: t("Couldn't load quarantine settings just now. Try again in a moment."), detail: err.message });
      }
    })();
    return () => { alive = false; };
  }, []);

  const run = async (key, action, failText) => {
    setBusy(key);
    setNotice(null);
    try {
      await action();
    } catch (err) {
      setNotice({ tone: "warn", text: failText, detail: err.message });
    } finally {
      setBusy("");
    }
  };

  const changeMode = (mode) => run("mode", async () => {
    setSettings(await api("/settings/quarantine", { method: "PUT", body: JSON.stringify({ mode }) }));
    await loadDevices();
  }, t("Couldn't change the quarantine mode. Try again in a moment."));

  const authorize = (device, state) => run(`auth-${device.id}`, async () => {
    await api(`/devices/${device.id}/authorization`, { method: "PATCH", body: JSON.stringify({ state }) });
    setNotice({ tone: "good", text: state === 1 ? t("{name} is approved and can use the internet.", { name: deviceName(device) }) : t("{name} is blocked.", { name: deviceName(device) }) });
    await loadDevices();
  }, t("Couldn't save that decision. Try again in a moment."));

  const guestPass = (device, hours) => run(`pass-${device.id}`, async () => {
    await api(`/devices/${device.id}/guest-pass`, { method: "POST", body: JSON.stringify({ hours }) });
    await loadDevices();
  }, t("Couldn't start the guest pass. Try again in a moment."));

  const endPass = (device) => run(`pass-${device.id}`, async () => {
    await api(`/devices/${device.id}/guest-pass`, { method: "DELETE" });
    await loadDevices();
  }, t("Couldn't end the guest pass. Try again in a moment."));

  const mode = settings?.mode || "off";
  const modes = settings?.modes?.length ? settings.modes : DEFAULT_MODES;
  return <div className="panel protection-controls quarantine-controls">
    <header><h3>{t("New device approval")}</h3></header>
    <fieldset className="quarantine-modes" disabled={!settings || busy === "mode"}>
      <legend className="subtle">{t("What happens when a new device joins your network")}</legend>
      {modes.map((value) => <label key={value} className="quarantine-mode">
        <input type="radio" name="quarantine-mode" value={value} checked={mode === value} onChange={() => changeMode(value)} />
        <span><b>{t(MODE_LABELS[value] || value)}</b>{MODE_HINTS[value] && <small className="subtle"> {t(MODE_HINTS[value])}</small>}</span>
      </label>)}
    </fieldset>
    {settings?.explanation && <p className="subtle">{t(settings.explanation)}</p>}
    {notice && <Notice {...notice} />}
    <h4>{t("Waiting for approval")}</h4>
    {devices.length === 0
      ? <p className="subtle">{mode === "off" ? t("No devices are waiting. Turn a mode on to review new devices before they get online.") : t("No devices are waiting for approval.")}</p>
      : <ul className="quarantine-list">{devices.map((device) => {
        const rowBusy = busy === `auth-${device.id}` || busy === `pass-${device.id}`;
        const onPass = device.status === "guest_pass";
        return <li key={device.id} className="setting-row stacked">
          <div>
            <b>{deviceName(device)}</b>
            <p className="subtle">{[device.vendor && device.vendor !== deviceName(device) ? device.vendor : null, device.ip, device.mac].filter(Boolean).join(" · ")}</p>
            <p className="subtle">{onPass ? `${t("Guest pass")}: ${formatRemaining(device.guest_pass_remaining_seconds)}` : t("Waiting for approval")}</p>
          </div>
          <div className="inline-form" role="group" aria-label={t("Actions for {name}", { name: deviceName(device) })}>
            <button type="button" disabled={rowBusy} onClick={() => authorize(device, 1)}>{t("Approve")}</button>
            <button type="button" disabled={rowBusy} onClick={() => authorize(device, 2)}>{t("Block")}</button>
            <span className="subtle">{t("Guest pass")}:</span>
            {PASS_HOURS.map((hours) => <button key={hours} type="button" disabled={rowBusy} aria-label={t("Guest pass for {hours} h", { hours })} onClick={() => guestPass(device, hours)}>{t("{hours} h", { hours })}</button>)}
            {onPass && <button type="button" disabled={rowBusy} onClick={() => endPass(device)}>{t("End guest pass")}</button>}
          </div>
        </li>;
      })}</ul>}
  </div>;
}
