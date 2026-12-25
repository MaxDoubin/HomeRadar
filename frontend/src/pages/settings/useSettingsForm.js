import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { translateBackend } from "../../lib/backendText";
import { t } from "../../lib/i18n";

// Shared save logic for the small settings forms. `keys` are the settings the form
// edits; `settings` is the last saved copy, owned by Settings so every form shares it.
export function useSettingsForm(settings, setSettings, keys) {
  const [draft, setDraft] = useState({});
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  // Refill the draft from the saved copy, but only for keys whose saved value changed, so
  // saving one form never wipes unsaved typing in another form that shares `settings`.
  const previous = useRef(null);
  useEffect(() => {
    if (!settings) return;
    const before = previous.current;
    previous.current = settings;
    const changed = keys.filter((key) => !before || before[key] !== settings[key]);
    if (changed.length) setDraft((current) => ({ ...current, ...Object.fromEntries(changed.map((key) => [key, settings[key]])) }));
  }, [settings]);
  const setField = (key, value) => setDraft((current) => ({ ...current, [key]: value }));
  // save(payload, { beforeSave, savedMessage }). Old messages are cleared before anything else runs.
  const save = async (payload = draft, { beforeSave, savedMessage } = {}) => {
    setMessage("");
    setFieldErrors({});
    setFormError("");
    setBusy(true);
    try {
      if (beforeSave) await beforeSave();
      const saved = await api("/settings", { method: "PATCH", body: JSON.stringify(payload) });
      if (saved) setSettings(saved);
      const done = savedMessage === undefined ? t("Saved.") : savedMessage;
      setMessage(typeof done === "function" ? done(saved) : done);
      return true;
    } catch (err) {
      const fields = Object.fromEntries(Object.entries(err?.fields || {}).map(([key, text]) => [key, translateBackend(text)]));
      setFieldErrors(fields);
      setFormError(Object.keys(fields).length ? t("Fix the highlighted fields, then save again.") : (translateBackend(err?.message) || t("Couldn't save. Try again.")));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { draft, setField, save, busy, message, fieldErrors, formError };
}
