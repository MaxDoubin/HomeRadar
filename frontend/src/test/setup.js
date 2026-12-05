import "@testing-library/jest-dom/vitest";
import { afterEach, beforeEach } from "vitest";
import { cleanup } from "@testing-library/react";

// The one-time "What's new in Home Radar 2.0" dialog (components/WhatsNew.jsx) would cover
// the app in every App-level test. Mark it as already seen; a test that wants the dialog
// removes this key before rendering.
beforeEach(() => {
  try { window.localStorage.setItem("homeradar-seen-2.0", "1"); } catch { /* no storage in this environment */ }
});

afterEach(() => {
  cleanup();
});
