// Translating sentences that the appliance writes.
//
// Some text arrives from the server already written out in English (setup steps, the
// protection headline, self-test results), sometimes with a value baked in:
// "Enter 192.168.1.50 as the Preferred DNS and save." The dictionaries key on the English
// text, so tServer() swaps each known value back to a {placeholder} to find the entry
// ("Enter {address} as the Preferred DNS and save.") and then fills it in again.
// A sentence with no dictionary entry is returned exactly as the server sent it.
import { t } from "./i18n";

const escape = (value) => String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

export function tServer(text, vars) {
  if (typeof text !== "string" || !text) return text;
  if (!vars) return t(text);
  let key = text;
  const used = {};
  for (const [name, value] of Object.entries(vars)) {
    if (value === null || value === undefined || value === "") continue;
    // Whole values only: 1 must not match inside 12, nor 192.168.1.5 inside 192.168.1.50.
    const pattern = new RegExp(`(?<![\\w.])${escape(value)}(?![\\w]|\\.\\w)`, "g");
    const next = key.replace(pattern, `{${name}}`);
    // A value can itself be a phrase the server wrote ("this appliance's IP address").
    if (next !== key) used[name] = typeof value === "string" ? t(value) : value;
    key = next;
  }
  // With no entry for the sentence, t() hands the key back and refills the placeholders.
  return t(key, used);
}
