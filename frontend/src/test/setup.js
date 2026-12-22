import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup, configure } from "@testing-library/react";

// How long findBy… and waitFor keep looking. One second is too short for the Settings page
// (hundreds of time zones) on a busy machine; a test that passes doesn't wait any longer.
configure({ asyncUtilTimeout: 5000 });

afterEach(() => {
  cleanup();
});
