import { useEffect, useState } from "react";
import { api } from "../../api";

// Shared save logic for the small settings forms. `keys` are the settings the form
// edits; `settings` is the last saved copy, owned by Settings so every form shares it.
export function useSettingsForm(settings, setSettings, keys) {
  const [draft, setDraft] = useState({});
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  useEffect(() => {
    if (!settings) return;
    setDraft(Object.fromEntries(keys.map((key) => [key, settings[key]])));
  }, [settings]);
  const setField = (key, value) => setDraft((current) => ({ ...current, [key]: value }));
  // save(payload, { beforeSave, savedMessage }). Old messages are cleared before anything else runs.
  const save = async (payload = draft, { beforeSave, savedMessage = "Saved." } = {}) => {
    setMessage("");
    setFieldErrors({});
    setFormError("");
    setBusy(true);
    try {
      if (beforeSave) await beforeSave();
      const saved = await api("/settings", { method: "PATCH", body: JSON.stringify(payload) });
      if (saved) setSettings(saved);
      setMessage(typeof savedMessage === "function" ? savedMessage(saved) : savedMessage);
      return true;
    } catch (err) {
      const fields = err?.fields || {};
      setFieldErrors(fields);
      setFormError(Object.keys(fields).length ? "Fix the highlighted fields, then save again." : (err?.message || "Couldn't save. Try again."));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { draft, setField, save, busy, message, fieldErrors, formError };
}
