import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { DeviceIcon, Icon } from "../icons";
import { PersonCategories } from "../components/PersonCategories";
import { deviceName, distinctNames } from "../insights";
import { bedtimeNights, pausedUntil } from "../lib/bedtime";
import { categoryList, choiceDevice } from "../lib/categories";
import { friendlyError } from "../lib/format";
import { t } from "../lib/i18n";
import { ALWAYS_REACHABLE } from "./settings/AlwaysReachableSection";

export const ROLES = [
  { id: "kid", label: "Kid" },
  { id: "teen", label: "Teen" },
  { id: "adult", label: "Adult" },
  { id: "guest", label: "Guest" },
];

export const PAUSE_OPTIONS = [
  { id: "15m", label: "15 minutes" },
  { id: "1h", label: "1 hour" },
  { id: "tomorrow", label: "Until tomorrow" },
  { id: "until_resumed", label: "Until I resume" },
];

const EMOJI = ["🙂", "👧", "👦", "🧒", "👩", "👨", "👵", "👴", "🐶", "⭐"];
const DEFAULT_EMOJI = { kid: "🧒", teen: "🙂", adult: "👤", guest: "👋" };
const SCHEDULE_KEYS = ["school_start", "school_end", "weekend_start", "weekend_end"];

// What a time input needs: "20:30". On screen times go through lib/clock.js.
const inputTime = (value) => (value ? String(value).slice(0, 5) : "");
const blankDraft = () => ({ id: null, name: "", emoji: "", role: "kid", device_ids: [], school_start: "", school_end: "", weekend_start: "", weekend_end: "" });

function draftFrom(person) {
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

export function pauseLabel(person) {
  if (!person.paused) return "";
  return pausedUntil(person.paused_indefinitely ? null : person.paused_until);
}

// One honest line for the card: what is *set* to be blocked, the home's choices included.
// An older Home Radar doesn't send it, and then the card says nothing.
export function blockedLine(person) {
  if (!Array.isArray(person.blocked_categories)) return "";
  return person.blocked_categories.length
    ? t("Set to block: {list}", { list: categoryList(person.blocked_categories) })
    : t("Set to block: only malware and phishing");
}

// The card's blocked line is about the person, so say when a device of theirs is different.
export function differsLine(person) {
  const different = person.differing_devices || [];
  if (!different.length) return "";
  const name = different.length === 1 && choiceDevice(different[0]);
  return name ? t("{device} is different.", { device: name })
    : different.length === 1 ? t("1 device is different.") : t("{count} devices are different.", { count: different.length });
}

function PersonForm({ draft, devices, people, busy, error, onChange, onSave, onCancel }) {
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

function PersonCard({ person, devices, busy, onEdit, onDelete, onPause, onResume, onBlock }) {
  const [confirming, setConfirming] = useState(false);
  const [pausing, setPausing] = useState(false);
  const pauseButton = useRef(null);
  const removeButton = useRef(null);
  // The pause choices and the "remove?" question disappear once answered, so hand the
  // keyboard back to the button they came from.
  const closePausing = () => { setPausing(false); pauseButton.current?.focus(); };
  const closeConfirm = () => { setConfirming(false); removeButton.current?.focus(); };
  const onKeyDown = (event) => {
    if (event.key !== "Escape" || !(pausing || confirming)) return;
    event.stopPropagation();
    if (confirming) closeConfirm(); else closePausing();
  };
  const owned = (person.device_ids || []).map((id) => devices.find((device) => device.id === id)).filter(Boolean);
  const role = ROLES.find((entry) => entry.id === person.role);
  const schedule = person.schedule || {};
  const bedtimes = bedtimeNights({ nights: [
    { when: "school", start: schedule.school_start, end: schedule.school_end },
    { when: "weekend", start: schedule.weekend_start, end: schedule.weekend_end },
  ] });

  return <li className={`panel family-card${person.paused ? " paused" : ""}`} aria-label={person.name} onKeyDown={onKeyDown}>
    <div className="family-card-head">
      <span className="family-avatar" aria-hidden="true" style={person.color ? { background: person.color } : undefined}>{person.emoji || DEFAULT_EMOJI[person.role] || "🙂"}</span>
      <div className="family-card-title">
        <h2>{person.name}</h2>
        <span className="subtle">{role ? t(role.label) : person.role}</span>
      </div>
      {person.paused && <span className="family-paused-badge" role="status">{pauseLabel(person)}</span>}
    </div>
    {owned.length > 0
      ? <ul className="family-devices" aria-label={t("Their devices")}>{owned.map((device) => <li key={device.id}><DeviceIcon type={device.device_type} /><span>{deviceName(device)}</span></li>)}</ul>
      : <p className="subtle family-note">{(person.device_ids || []).length === 0 ? t("No devices yet") : person.device_ids.length === 1 ? t("1 device assigned") : t("{count} devices assigned", { count: person.device_ids.length })}</p>}
    {bedtimes.length > 0 && <div className="family-bedtimes">
      <h3><Icon name="moon" />{t("Bedtime")}</h3>
      <ul>{bedtimes.map((line) => <li key={line}>{line}</li>)}</ul>
    </div>}
    {blockedLine(person) && <p className="family-blocked subtle">{blockedLine(person)}{differsLine(person) && ` · ${differsLine(person)}`}</p>}
    <div className="family-actions">
      {person.paused
        ? <button ref={pauseButton} className="primary" disabled={busy} onClick={() => onResume(person)}>{t("Resume internet")}</button>
        : <button ref={pauseButton} disabled={busy} aria-expanded={pausing} onClick={() => setPausing((open) => !open)}>{t("Pause internet")}</button>}
      {blockedLine(person) && <button disabled={busy} aria-haspopup="dialog" aria-label={t("What to block for {name}", { name: person.name })} onClick={() => onBlock(person)}>{t("What to block")}</button>}
      <button disabled={busy} data-edit-person={person.id} onClick={() => onEdit(person)}>{t("Edit")}</button>
      <button ref={removeButton} disabled={busy} onClick={() => setConfirming(true)}>{t("Remove")}</button>
    </div>
    {pausing && !person.paused && <div className="chips family-pause-options" role="group" aria-label={t("Pause internet for {name}", { name: person.name })}>
      {PAUSE_OPTIONS.map((option) => <button key={option.id} className="chip" disabled={busy} onClick={() => { closePausing(); onPause(person, option.id); }}>{t(option.label)}</button>)}
    </div>}
    {confirming && <div className="family-confirm" role="alertdialog" aria-label={t("Remove {name}?", { name: person.name })}>
      <p>{t("Remove {name}? Their devices stay on your network but won't belong to anyone.", { name: person.name })}</p>
      <div className="family-form-actions">
        <button className="danger-button" disabled={busy} onClick={() => { setConfirming(false); onDelete(person); }}>{t("Yes, remove")}</button>
        <button disabled={busy} autoFocus onClick={closeConfirm}>{t("Keep")}</button>
      </div>
    </div>}
  </li>;
}

// Said where pausing happens: help keeps working. The list itself lives in Settings.
function HelpLine({ onNavigate }) {
  return <p className="family-help subtle">
    <span>{t("Crisis lines and Wi-Fi calling keep working during a pause or bedtime.")}</span>
    {onNavigate && <button type="button" className="link-button" onClick={() => onNavigate("Settings", ALWAYS_REACHABLE)}>{t("See what is always reachable")}</button>}
  </p>;
}

export function Family({ onNavigate }) {
  const [people, setPeople] = useState([]);
  const [devices, setDevices] = useState([]);
  const [status, setStatus] = useState("loading");
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState("");
  const [pageError, setPageError] = useState("");
  const [blocking, setBlocking] = useState(null);

  const page = useRef(null);
  // Closing the form or removing someone takes the focused control away with it: go to that
  // person's Edit button, else to "Add a person".
  const formOpen = draft !== null;
  const wasOpen = useRef(false);
  const lastPerson = useRef(null);
  useEffect(() => {
    if (formOpen) lastPerson.current = draft.id;
    else if (wasOpen.current) (page.current?.querySelector(`[data-edit-person="${lastPerson.current}"]`) || page.current?.querySelector("[data-add-person]"))?.focus();
    wasOpen.current = formOpen;
  }, [formOpen, draft?.id]);

  const load = useCallback(async () => {
    try {
      const [peopleList, deviceList] = await Promise.all([api("/people"), api("/devices").catch(() => [])]);
      setPeople(Array.isArray(peopleList) ? peopleList : []);
      setDevices(Array.isArray(deviceList) ? deviceList : deviceList?.devices || []);
      setStatus("ready");
    } catch {
      setStatus("error");
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const replacePerson = (updated) => setPeople((list) => list.map((person) => (person.id === updated.id ? updated : person)));

  const act = async (work) => {
    setBusy(true);
    setPageError("");
    try {
      await work();
    } catch (err) {
      setPageError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  };

  const pause = (person, duration) => act(async () => replacePerson(await api(`/people/${person.id}/pause`, { method: "POST", body: JSON.stringify({ duration }) })));
  const resume = (person) => act(async () => replacePerson(await api(`/people/${person.id}/pause`, { method: "DELETE" })));
  const remove = (person) => act(async () => {
    await api(`/people/${person.id}`, { method: "DELETE" });
    setPeople((list) => list.filter((entry) => entry.id !== person.id));
    page.current?.querySelector("h1")?.focus();
  });

  const save = async () => {
    const name = draft.name.trim();
    if (!name) { setFormError(t("Enter a name.")); return; }
    for (const prefix of ["school", "weekend"]) {
      if (Boolean(draft[`${prefix}_start`]) !== Boolean(draft[`${prefix}_end`])) {
        setFormError(t("Set both a bedtime and a wake-up time, or leave both empty."));
        return;
      }
    }
    setBusy(true);
    setFormError("");
    try {
      const body = JSON.stringify({ name, emoji: draft.emoji || null, role: draft.role });
      const saved = draft.id
        ? await api(`/people/${draft.id}`, { method: "PATCH", body })
        : await api("/people", { method: "POST", body });
      // From here the person exists, so a later failure must not create a duplicate on retry.
      setDraft((current) => (current ? { ...current, id: saved.id } : current));
      await api(`/people/${saved.id}/devices`, { method: "PUT", body: JSON.stringify({ device_ids: draft.device_ids }) });
      const schedule = Object.fromEntries(SCHEDULE_KEYS.map((key) => [key, draft[key] || null]));
      await api(`/people/${saved.id}/schedule`, { method: "PUT", body: JSON.stringify(schedule) });
      setDraft(null);
      await load();
    } catch (err) {
      setFormError(friendlyError(err));
      load();
    } finally {
      setBusy(false);
    }
  };

  const startEdit = (person) => { setFormError(""); setDraft(person ? draftFrom(person) : blankDraft()); };

  return <section className="family-page" ref={page}>
    <div className="page-heading">
      <div><h1 tabIndex={-1}>{t("Family")}</h1><p className="subtle">{t("Group devices by person, pause someone's internet in one tap and set bedtimes.")}</p></div>
      {status === "ready" && !draft && people.length > 0 && <button className="primary" data-add-person onClick={() => startEdit(null)}>{t("Add a person")}</button>}
    </div>
    {status === "ready" && <HelpLine onNavigate={onNavigate} />}
    {pageError && <p className="danger-text" role="alert">{pageError}</p>}
    {status === "loading" && <p className="subtle" role="status">{t("Loading your family…")}</p>}
    {status === "error" && <div className="panel empty-state" role="alert">
      <h2>{t("Couldn't load your family")}</h2>
      <p className="subtle">{t("Check that Home Radar is running, then try again.")}</p>
      <button onClick={() => { setStatus("loading"); load(); }}>{t("Try again")}</button>
    </div>}
    {draft && <PersonForm draft={draft} devices={devices} people={people} busy={busy} error={formError} onChange={setDraft} onSave={save} onCancel={() => setDraft(null)} />}
    {status === "ready" && people.length === 0 && !draft && <div className="panel empty-state family-empty">
      <Icon name="family" />
      <h2>{t("No one here yet")}</h2>
      <p className="subtle">{t("Add the people in your home so you can pause their internet or set a bedtime for all their devices at once.")}</p>
      <button className="primary" data-add-person onClick={() => startEdit(null)}>{t("Add a person")}</button>
      <ol className="family-steps">
        <li><b>{t("Add a person")}</b><span className="subtle">{t("A name and a picture are enough to start.")}</span></li>
        <li><b>{t("Pick their devices")}</b><span className="subtle">{t("Their phone, tablet, laptop or game console.")}</span></li>
        <li><b>{t("Pause or set a bedtime")}</b><span className="subtle">{t("One tap covers everything that belongs to them.")}</span></li>
      </ol>
    </div>}
    {status === "ready" && people.length > 0 && <ul className="family-list">
      {people.map((person) => <PersonCard key={person.id} person={person} devices={devices} busy={busy} onEdit={startEdit} onDelete={remove} onPause={pause} onResume={resume} onBlock={setBlocking} />)}
    </ul>}
    {blocking && <PersonCategories person={blocking} onSaved={(updated) => updated && replacePerson(updated)} onClose={() => setBlocking(null)} onSetUp={onNavigate && (() => { setBlocking(null); onNavigate("Protection"); })} />}
  </section>;
}
