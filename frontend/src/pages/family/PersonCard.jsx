import React, { useRef, useState } from "react";
import { DeviceIcon, Icon } from "../../icons";
import { deviceName } from "../../insights";
import { bedtimeNights, pausedUntil } from "../../lib/bedtime";
import { categoryList, choiceDevice } from "../../lib/categories";
import { Fold } from "../../components/Fold";
import { Slot } from "../../components/Slot";
import { internetStateText, stateOver } from "../../lib/internetState";
import { t } from "../../lib/i18n";
import { LIMITS, useSlot } from "../../lib/slots";
import "../../styles/shorter-menu.css";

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

const DEFAULT_EMOJI = { kid: "🧒", teen: "🙂", adult: "👤", guest: "👋" };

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

// Features add to this card without editing it (slots/README.md): a few things stand beside
// Pause, the rest is a closed line under "More for Leo".
const forRole = (role, zone) => (entry) => entry.zone === zone && Boolean(entry.roles?.includes(role));

export function PersonCard({ person, devices, busy, onEdit, onDelete, onPause, onResume, onBlock, onReload, onNavigate }) {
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
  // Older versions of Home Radar don't send what the internet is doing: then only a pause shows.
  // Nothing is said about a state that has ended until the appliance has said what came next.
  const now = person.internet_state?.code === "no_devices" ? "" : internetStateText(person.internet_state);
  const more = useSlot("person").some(forRole(person.role, "more"));
  const own = { person, devices, reload: onReload, onNavigate };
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
      {person.paused && !now && !stateOver(person.internet_state) && <span className="family-paused-badge" role="status">{pauseLabel(person)}</span>}
    </div>
    {now && <p className="family-now" role="status">{now}</p>}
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
    <Slot name="person" only={forRole(person.role, "front")} {...own} />
    {more && <div className="family-more">
      <h3>{t("More for {name}", { name: person.name })}</h3>
      <Slot name="person" only={forRole(person.role, "more")} limit={LIMITS.personMore} {...own}
        wrap={(entry, part) => <Fold as="h4" title={t(entry.title, { name: person.name })}>{part}</Fold>} />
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
