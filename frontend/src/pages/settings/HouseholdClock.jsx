import React, { useEffect, useMemo } from "react";
import { t } from "../../lib/i18n";
import { SaveStatus } from "./SaveStatus";
import { useSettingsForm } from "./useSettingsForm";

const KEYS = ["household_timezone", "wake_time"];
export const DEFAULT_WAKE_TIME = "07:00";

// Shown first, because most households are in one of these.
export const COMMON_US_ZONES = [
  ["America/Los_Angeles", "Pacific Time (Los Angeles)"],
  ["America/Denver", "Mountain Time (Denver)"],
  ["America/Phoenix", "Mountain Time, no daylight saving (Phoenix)"],
  ["America/Chicago", "Central Time (Chicago)"],
  ["America/New_York", "Eastern Time (New York)"],
  ["America/Anchorage", "Alaska Time (Anchorage)"],
  ["Pacific/Honolulu", "Hawaii Time (Honolulu)"],
];
const COMMON_IDS = new Set(COMMON_US_ZONES.map(([id]) => id));

export function browserTimezone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  } catch {
    return "";
  }
}

function allTimezones() {
  try {
    return typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  } catch {
    return [];
  }
}

// The rest of the list: every zone the browser knows, plus any value we must be able
// to show (the saved one, this device's) even when the browser's list lacks it.
export function otherZones(...mustInclude) {
  const zones = new Set(allTimezones());
  for (const zone of mustInclude) if (zone) zones.add(zone);
  return [...zones].filter((zone) => !COMMON_IDS.has(zone)).sort();
}

export function HouseholdClock({ settings, setSettings }) {
  const { draft, setField, save, busy, message, fieldErrors, formError } = useSettingsForm(settings, setSettings, KEYS);
  const detected = useMemo(browserTimezone, []);
  const saved = settings?.household_timezone || "";
  // Nothing saved yet: start on this device's timezone so one click on Save is enough.
  useEffect(() => {
    if (settings && !saved && detected) setField("household_timezone", detected);
  }, [settings, saved, detected]);
  const zone = draft.household_timezone || "";
  const others = useMemo(() => otherZones(saved, detected, zone), [saved, detected, zone]);
  const submit = (event) => {
    event.preventDefault();
    save({ household_timezone: zone, wake_time: draft.wake_time || DEFAULT_WAKE_TIME });
  };
  return <form className="panel settings-form" onSubmit={submit} aria-label={t("Household clock")}>
    <p className="subtle">{t("Bedtimes, pauses and the weekly email follow this clock.")}</p>
    <label className="field"><span>{t("Timezone")}</span>
      <select required value={zone} aria-invalid={!!fieldErrors.household_timezone} aria-describedby="household-timezone-help" onChange={(e) => setField("household_timezone", e.target.value)}>
        {!zone && <option value="" />}
        <optgroup label={t("Common in the United States")}>
          {COMMON_US_ZONES.map(([id, label]) => <option key={id} value={id}>{t(label)}</option>)}
        </optgroup>
        {others.length > 0 && <optgroup label={t("All timezones")}>
          {others.map((id) => <option key={id} value={id}>{id.replaceAll("_", " ")}</option>)}
        </optgroup>}
      </select>
      <small id="household-timezone-help" className={fieldErrors.household_timezone ? "field-error" : "subtle"}>
        {fieldErrors.household_timezone || (!saved && detected ? t("Not chosen yet. This device is on {zone}; save to use it.", { zone: detected.replaceAll("_", " ") }) : "")}
      </small>
    </label>
    <label className="field"><span>{t("Wake-up time")}</span>
      <input type="time" required value={draft.wake_time || DEFAULT_WAKE_TIME} aria-invalid={!!fieldErrors.wake_time} aria-describedby="wake-time-help" onChange={(e) => setField("wake_time", e.target.value)} />
      <small id="wake-time-help" className={fieldErrors.wake_time ? "field-error" : "subtle"}>{fieldErrors.wake_time || t("\"Pause until tomorrow\" ends at this time.")}</small>
    </label>
    <div className="row-end"><SaveStatus formError={formError} message={message} /><button className="primary" disabled={busy || !zone}>{busy ? t("Saving…") : t("Save clock")}</button></div>
  </form>;
}
