// In-app colour theme: "auto" follows the OS, "light" and "dark" are explicit.
// The choice lives in localStorage and is applied as data-theme on <html>;
// "auto" removes the attribute so the prefers-color-scheme rules in tokens.css apply.

export const THEME_KEY = "homeradar-theme";
export const THEMES = ["auto", "light", "dark"];

export function getTheme() {
  try {
    const stored = window.localStorage.getItem(THEME_KEY);
    return THEMES.includes(stored) ? stored : "auto";
  } catch {
    return "auto";
  }
}

export function applyTheme(theme) {
  const root = document.documentElement;
  if (theme === "light" || theme === "dark") root.setAttribute("data-theme", theme);
  else root.removeAttribute("data-theme");
}

export function setTheme(theme) {
  const next = THEMES.includes(theme) ? theme : "auto";
  try {
    if (next === "auto") window.localStorage.removeItem(THEME_KEY);
    else window.localStorage.setItem(THEME_KEY, next);
  } catch {
    // Storage can be blocked (private mode); the theme still applies for this visit.
  }
  applyTheme(next);
  return next;
}

// Call once before the first render so the saved theme is in place before paint.
export function initTheme() {
  const theme = getTheme();
  applyTheme(theme);
  return theme;
}
