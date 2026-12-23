import { useRef, useState } from "react";
import { translateBackend } from "../lib/backendText";
import { t } from "../lib/i18n";

// Runs one save at a time. Spread `button` on the buttons: while a save runs they stay
// focusable (aria-disabled, and a second press does nothing), so nobody using a keyboard
// is thrown back to the top of the page. `error` says why the save was refused.
export function useSaving() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const running = useRef(false);
  const save = async (action) => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(translateBackend(err.message) || t("That didn't work. Try again."));
    } finally {
      running.current = false;
      setBusy(false);
    }
  };
  return { busy, error, save, button: { "aria-disabled": busy || undefined } };
}
