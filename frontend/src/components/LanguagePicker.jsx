import React from "react";
import { LANGUAGES, t, useLanguage } from "../lib/i18n";

// "Language / Idioma" selector. Shows both words so a Spanish speaker can find it
// even while the interface is still in English.
export function LanguagePicker({ id = "language-picker" }) {
  const [language, setLanguage] = useLanguage();
  return <label className="language-picker" htmlFor={id}>
    <span>{t("Language")}{language === "en" ? " · Idioma" : ""}</span>
    <select id={id} value={language} onChange={(event) => setLanguage(event.target.value)}>
      {LANGUAGES.map((option) => <option key={option.code} value={option.code} lang={option.code}>{option.label}</option>)}
    </select>
  </label>;
}
