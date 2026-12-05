import React, { useRef, useState } from "react";
import { t } from "../lib/i18n";
import { THEMES, getTheme, setTheme } from "../lib/theme";

const LABELS = { auto: "Auto", light: "Light", dark: "Dark" };

// Accessible segmented control (radio group): one tab stop, arrow keys move and select.
export function ThemeToggle() {
  const [theme, setCurrent] = useState(getTheme);
  const refs = useRef({});
  const choose = (next, focus) => {
    setCurrent(setTheme(next));
    if (focus) refs.current[next]?.focus();
  };
  const onKeyDown = (event) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    choose(THEMES[(THEMES.indexOf(theme) + step + THEMES.length) % THEMES.length], true);
  };
  return <div className="theme-toggle">
    <span className="theme-toggle-label" id="theme-toggle-label">{t("Appearance")}</span>
    <div className="segmented" role="radiogroup" aria-labelledby="theme-toggle-label" onKeyDown={onKeyDown}>
      {THEMES.map((value) => <button key={value} type="button" role="radio" aria-checked={theme === value} tabIndex={theme === value ? 0 : -1} ref={(node) => { refs.current[value] = node; }} onClick={() => choose(value)}>{t(LABELS[value])}</button>)}
    </div>
  </div>;
}
