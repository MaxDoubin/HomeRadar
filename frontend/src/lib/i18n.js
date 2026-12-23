// Interface language (English and Spanish).
//
// Strings are keyed by their English text, gettext style: `t("Devices")` returns
// "Dispositivos" in Spanish and the English text itself when no translation exists,
// so English never needs a dictionary and a missing entry degrades gracefully.
// Placeholders use braces: t("{count} devices", { count: 3 }).
//
// Each area of the app keeps its Spanish strings in its own file under
// src/i18n/es/<area>.js (default export: { "English": "Español" }), so translators
// can work on different screens without editing the same file.
import { useEffect, useState } from "react";

const modules = import.meta.glob("../i18n/*/*.js", { eager: true });
const DICTIONARIES = {};
for (const [path, mod] of Object.entries(modules)) {
  const lang = path.split("/").at(-2);
  DICTIONARIES[lang] = { ...(DICTIONARIES[lang] || {}), ...(mod.default || {}) };
}

export const LANGUAGES = [
  { code: "en", label: "English" },
  { code: "es", label: "Español" },
];
export const LANGUAGE_KEY = "homeradar-language";

const supported = (code) => code === "en" || Boolean(DICTIONARIES[code]);

function detectLanguage() {
  try {
    const saved = window.localStorage.getItem(LANGUAGE_KEY);
    if (saved && supported(saved)) return saved;
  } catch {
    // Storage can be blocked; fall back to the browser language.
  }
  const browser = (typeof navigator !== "undefined" && navigator.language ? navigator.language : "en").slice(0, 2).toLowerCase();
  return supported(browser) ? browser : "en";
}

let current = detectLanguage();
const listeners = new Set();

function applyDocumentLanguage() {
  if (typeof document !== "undefined") document.documentElement.lang = current;
}
applyDocumentLanguage();

export function getLanguage() {
  return current;
}

export function setLanguage(code) {
  const next = supported(code) ? code : "en";
  current = next;
  try {
    window.localStorage.setItem(LANGUAGE_KEY, next);
  } catch {
    // The choice still applies for this visit.
  }
  applyDocumentLanguage();
  listeners.forEach((listener) => listener(next));
  return next;
}

export function t(text, vars) {
  return translateTo(current, text, vars);
}

// t() for one given language, whatever the dashboard uses. The rescue card needs it: it can
// be printed in the language of whoever will read it.
export function translateTo(language, text, vars) {
  const dictionary = language === "en" ? null : DICTIONARIES[language];
  let out = (dictionary && dictionary[text]) || text;
  if (vars) out = out.replace(/\{(\w+)\}/g, (match, key) => (key in vars ? String(vars[key]) : match));
  return out;
}

// The same English word can need different Spanish depending on what it describes
// ("3 blocked" lookups vs a "blocked" device). tc("device", "blocked") uses the
// dictionary entry "device|blocked" when there is one and plain t() otherwise.
export function tc(context, text, vars) {
  const dictionary = current === "en" ? null : DICTIONARIES[current];
  const key = `${context}|${text}`;
  return dictionary && dictionary[key] ? t(key, vars) : t(text, vars);
}

// Re-renders the calling component (the app shell) when the language changes,
// which re-renders everything below it with the new strings.
export function useLanguage() {
  const [language, setState] = useState(current);
  useEffect(() => {
    listeners.add(setState);
    return () => listeners.delete(setState);
  }, []);
  return [language, setLanguage];
}
