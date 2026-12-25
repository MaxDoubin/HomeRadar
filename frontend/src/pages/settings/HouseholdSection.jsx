import React from "react";
import { Notice } from "../../components/Notice";
import { ThemeToggle } from "../../components/ThemeToggle";
import { t } from "../../lib/i18n";
import { LanguagePicker } from "../../components/LanguagePicker";
import { SettingsGroup } from "./SettingsGroup";
import { SaveStatus } from "./SaveStatus";
import { useSettingsForm } from "./useSettingsForm";
import { HouseholdClock } from "./HouseholdClock";

const KEYS = ["household_name", "notifications_enabled"];

async function askForNotificationPermission() {
  try {
    if ("Notification" in window && Notification.permission === "default") await Notification.requestPermission();
  } catch {
    // The browser may not support asking; the setting still saves.
  }
}

export function HouseholdSection({ settings, setSettings, settingsError }) {
  const { draft, setField, save, busy, message, fieldErrors, formError } = useSettingsForm(settings, setSettings, KEYS);
  const submit = (event) => {
    event.preventDefault();
    save(
      { household_name: draft.household_name, notifications_enabled: !!draft.notifications_enabled },
      {
        beforeSave: draft.notifications_enabled ? askForNotificationPermission : undefined,
        savedMessage: () => (draft.notifications_enabled && "Notification" in window && Notification.permission === "denied"
          ? t("Saved. Your browser is blocking notifications, so allow them for this site in the browser's settings.")
          : t("Saved.")),
      },
    );
  };
  return <SettingsGroup id="household" title={t("Household")} intro={t("The name your family sees on reports, and whether this page may pop up alerts.")}>
    {settingsError && <Notice tone="warn" text={settingsError} />}
    <form className="panel settings-form" onSubmit={submit}>
      <label className="field"><span>{t("Household name")}</span><input aria-invalid={!!fieldErrors.household_name} aria-describedby={fieldErrors.household_name ? "household-name-error" : undefined} value={draft.household_name || ""} onChange={(e) => setField("household_name", e.target.value)} />{fieldErrors.household_name && <small id="household-name-error" className="field-error">{fieldErrors.household_name}</small>}</label>
      <label className="toggle-row"><span><b>{t("Browser notifications")}</b><small>{t("Show alerts while this page is open.")}</small></span><input type="checkbox" checked={!!draft.notifications_enabled} onChange={(e) => setField("notifications_enabled", e.target.checked)} /></label>
      <div className="row-end"><SaveStatus formError={formError} message={message} /><button className="primary" disabled={busy}>{busy ? t("Saving…") : t("Save settings")}</button></div>
    </form>
    <HouseholdClock settings={settings} setSettings={setSettings} />
    <div className="panel settings-appearance"><ThemeToggle /><LanguagePicker id="settings-language" /><small className="subtle">{t("Changes right away on this device.")}</small></div>
  </SettingsGroup>;
}
