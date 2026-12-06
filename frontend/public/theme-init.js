// Applies the saved Auto/Light/Dark choice before the dashboard paints, so a dark-mode
// household never sees a white flash. Loaded as a file because the CSP blocks inline scripts.
try {
  var theme = window.localStorage.getItem("homeradar-theme");
  if (theme === "light" || theme === "dark") document.documentElement.setAttribute("data-theme", theme);
} catch (error) {
  // Storage can be blocked; lib/theme.js applies the default once the app loads.
}
