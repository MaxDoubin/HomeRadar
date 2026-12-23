import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { Notice } from "./Notice";
import { blockedText } from "../lib/dnsApi";
import { t } from "../lib/i18n";

// What each backend mode (backend/quarantine.py MODES) really does, in a parent's words.
// "guest_limited" does not block anything extra: the device gets the household's normal
// filtering and simply stays on the waiting list, so the copy must not promise more.
const MODES = {
  off: {
    label: "Let new devices online right away",
    hint: "Nothing waits for you. This is how Home Radar works unless you change it.",
  },
  block: {
    label: "Hold new devices until I approve them",
    hint: "A new device can't open websites until you approve it or give it a guest pass.",
  },
  guest_limited: {
    label: "Let them online, and ask me to review",
    hint: "A new device gets online with the same blocking as everyone else, and stays on the list below until you approve or block it.",
  },
};
const DEFAULT_MODES = ["off", "block", "guest_limited"];
const PASSES = [
  { hours: 1, label: "1 hour" },
  { hours: 4, label: "4 hours" },
  { hours: 24, label: "1 day" },
];
const REFRESH_MS = 60_000;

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

// Approve-before-access: the household mode plus the devices waiting for a decision.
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
        if (alive) setNotice({ tone: "warn", text: t("Couldn't load the new-device settings just now. Try again in a moment."), detail: err.message });
      }
    })();
    // Guest passes run out and new devices arrive while the page is open.
    const timer = setInterval(() => { loadDevices().catch(() => {}); }, REFRESH_MS);
    return () => { alive = false; clearInterval(timer); };
  }, [loadDevices]);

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
  }, t("Couldn't change that setting. Try again in a moment."));

  const authorize = (device, state) => run(`row-${device.id}`, async () => {
    const updated = await api(`/devices/${device.id}/authorization`, { method: "PATCH", body: JSON.stringify({ state }) });
    setNotice({ tone: "good", text: state === 1 ? t("{name} is approved and can use the internet.", { name: deviceName(device) }) : blockedText(updated, t("{name} is blocked.", { name: deviceName(device) })) });
    await loadDevices();
  }, t("Couldn't save that decision. Try again in a moment."));

  const guestPass = (device, hours) => run(`row-${device.id}`, async () => {
    await api(`/devices/${device.id}/guest-pass`, { method: "POST", body: JSON.stringify({ hours }) });
    await loadDevices();
  }, t("Couldn't start the guest pass. Try again in a moment."));

  const endPass = (device) => run(`row-${device.id}`, async () => {
    await api(`/devices/${device.id}/guest-pass`, { method: "DELETE" });
    await loadDevices();
  }, t("Couldn't end the guest pass. Try again in a moment."));

  const mode = settings?.mode || "off";
  const modes = (settings?.modes?.length ? settings.modes : DEFAULT_MODES).filter((value) => MODES[value]);
  return <div className="panel protection-controls quarantine-controls">
    <header><h3>{t("New device approval")}</h3></header>
    <p className="subtle">{t("Decide what happens when a phone, console or gadget joins your network for the first time.")}</p>
    <fieldset className="radio-group" disabled={!settings || busy === "mode"}>
      <legend><b>{t("When a new device joins")}</b></legend>
      {modes.map((value) => <label key={value} className="radio-row">
        <input type="radio" name="quarantine-mode" value={value} checked={mode === value} aria-describedby={`quarantine-mode-${value}-hint`} onChange={() => changeMode(value)} />
        <span><b>{t(MODES[value].label)}</b><small id={`quarantine-mode-${value}-hint`}>{t(MODES[value].hint)}</small></span>
      </label>)}
    </fieldset>
    <details className="quarantine-about">
      <summary>{t("Good to know before you turn this on")}</summary>
      <ul className="plain-list">
        <li>{t("Only devices that join after you turn it on have to wait. Devices already on your network, this computer and your router are never held.")}</li>
        <li>{t("Holding a device works by not answering its website lookups, so it only works for devices that use Home Radar for lookups.")}</li>
        <li>{t("A held device can stop a smart-home gadget or a work laptop from working until you approve it.")}</li>
        <li>{t("Turning this off lets everyone who was waiting back online.")}</li>
      </ul>
    </details>
    {notice && <Notice {...notice} />}
    <h4 id="quarantine-waiting-title">{t("Waiting for you")}</h4>
    {devices.length === 0
      ? <p className="subtle">{mode === "off" ? t("Nothing is waiting. New devices get online right away.") : t("No devices are waiting for approval.")}</p>
      : <ul className="quarantine-list" aria-labelledby="quarantine-waiting-title">{devices.map((device) => {
        const name = deviceName(device);
        const rowBusy = busy === `row-${device.id}`;
        const onPass = device.status === "guest_pass";
        return <li key={device.id}>
          <div className="quarantine-device">
            <b>{name}</b>
            <small className="subtle">{[device.vendor && device.vendor !== name ? device.vendor : null, device.ip, device.mac].filter(Boolean).join(" · ")}</small>
            <small className={onPass ? "good-text" : "warn-text"}>{onPass ? t("Online with a guest pass: {remaining}", { remaining: formatRemaining(device.guest_pass_remaining_seconds) }) : t("Waiting for approval")}</small>
          </div>
          <div className="quarantine-actions" role="group" aria-label={t("Actions for {name}", { name })}>
            <button type="button" className="primary" disabled={rowBusy} onClick={() => authorize(device, 1)}>{t("Approve")}</button>
            <button type="button" className="danger-button" disabled={rowBusy} onClick={() => authorize(device, 2)}>{t("Block")}</button>
            {onPass && <button type="button" disabled={rowBusy} onClick={() => endPass(device)}>{t("End guest pass")}</button>}
            {mode === "block" && <span className="quarantine-pass">
              <span className="subtle">{onPass ? t("Change the guest pass to:") : t("Or let it online for:")}</span>
              {PASSES.map((pass) => <button key={pass.hours} type="button" className="small-button" disabled={rowBusy} aria-label={t("Guest pass for {duration}", { duration: t(pass.label) })} onClick={() => guestPass(device, pass.hours)}>{t(pass.label)}</button>)}
            </span>}
          </div>
        </li>;
      })}</ul>}
  </div>;
}
