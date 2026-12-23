import React from "react";
import { distinctNames } from "../../insights";
import { t } from "../../lib/i18n";
import { ROLES } from "./PersonCard";

const EMOJI = ["🙂", "👧", "👦", "🧒", "👩", "👨", "👵", "👴", "🐶", "⭐"];
export const SCHEDULE_KEYS = ["school_start", "school_end", "weekend_start", "weekend_end"];

// What a time input needs: "20:30". On screen times go through lib/clock.js.
const inputTime = (value) => (value ? String(value).slice(0, 5) : "");
export const blankDraft = () => ({ id: null, name: "", emoji: "", role: "kid", device_ids: [], school_start: "", school_end: "", weekend_start: "", weekend_end: "" });

export function draftFrom(person) {
  const schedule = person.schedule || {};
  return {
    id: person.id,
    name: person.name || "",
    emoji: person.emoji || "",
    role: person.role || "kid",
    device_ids: [...(person.device_ids || [])],
    ...Object.fromEntries(SCHEDULE_KEYS.map((key) => [key, inputTime(schedule[key])])),
  };
}

export function PersonForm({ draft, devices, people, busy, error, onChange, onSave, onCancel }) {
  const set = (key, value) => onChange({ ...draft, [key]: value });
  const toggleDevice = (id) => set("device_ids", draft.device_ids.includes(id) ? draft.device_ids.filter((item) => item !== id) : [...draft.device_ids, id]);
  const ownerOf = (deviceId) => people.find((person) => person.id !== draft.id && (person.device_ids || []).includes(deviceId));
  const names = distinctNames(devices);
  const title = draft.id ? t("Edit {name}", { name: draft.name || t("person") }) : t("Add a person");

  return <form className="panel family-form" aria-label={title} onSubmit={(event) => { event.preventDefault(); onSave(); }}>
    <h2>{title}</h2>
    <div className="family-form-row">
      <label className="family-field">
        <span>{t("Name")}</span>
        <input value={draft.name} maxLength={40} required autoFocus onChange={(event) => set("name", event.target.value)} />
      </label>
      <label className="family-field">
        <span>{t("Role")}</span>
        <select value={draft.role} onChange={(event) => set("role", event.target.value)}>
          {ROLES.map((role) => <option key={role.id} value={role.id}>{t(role.label)}</option>)}
        </select>
      </label>
    </div>
    <fieldset className="family-fieldset">
      <legend>{t("Picture")}</legend>
      <div className="family-emoji-row">
        {EMOJI.map((emoji) => <button type="button" key={emoji} className="family-emoji" aria-pressed={draft.emoji === emoji} aria-label={t("Use {emoji}", { emoji })} onClick={() => set("emoji", draft.emoji === emoji ? "" : emoji)}>{emoji}</button>)}
      </div>
    </fieldset>
    <fieldset className="family-fieldset">
      <legend>{t("Their devices")}</legend>
      {devices.length === 0
        ? <p className="subtle">{t("No devices found yet. Run a scan, then come back.")}</p>
        : <ul className="family-device-list">
          {devices.map((device, index) => {
            const owner = ownerOf(device.id);
            return <li key={device.id}>
              <label className="family-check">
                <input type="checkbox" checked={draft.device_ids.includes(device.id)} onChange={() => toggleDevice(device.id)} />
                <span>{names[index]}</span>
                {owner && <small className="subtle">{t("Now with {name}", { name: owner.name })}</small>}
              </label>
            </li>;
          })}
        </ul>}
    </fieldset>
    <fieldset className="family-fieldset">
      <legend>{t("Bedtime")}</legend>
      <p className="subtle family-hint">{t("Between these times, websites and most apps stop working on their devices. Websites you always allow still open. Leave both empty for no bedtime.")}</p>
      <div className="family-bedtime">
        <span className="family-bedtime-name">{t("School nights (Sunday to Thursday)")}</span>
        <label className="family-field"><span>{t("School night bedtime")}</span><input type="time" value={draft.school_start} onChange={(event) => set("school_start", event.target.value)} /></label>
        <label className="family-field"><span>{t("School night wake-up")}</span><input type="time" value={draft.school_end} onChange={(event) => set("school_end", event.target.value)} /></label>
      </div>
      <div className="family-bedtime">
        <span className="family-bedtime-name">{t("Weekends (Friday and Saturday)")}</span>
        <label className="family-field"><span>{t("Weekend bedtime")}</span><input type="time" value={draft.weekend_start} onChange={(event) => set("weekend_start", event.target.value)} /></label>
        <label className="family-field"><span>{t("Weekend wake-up")}</span><input type="time" value={draft.weekend_end} onChange={(event) => set("weekend_end", event.target.value)} /></label>
      </div>
    </fieldset>
    {error && <p className="danger-text" role="alert">{error}</p>}
    <div className="family-form-actions">
      <button type="submit" className="primary" disabled={busy}>{busy ? t("Saving…") : t("Save")}</button>
      <button type="button" onClick={onCancel} disabled={busy}>{t("Cancel")}</button>
    </div>
  </form>;
}
