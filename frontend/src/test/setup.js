import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup, configure } from "@testing-library/react";

// How long findBy… and waitFor keep looking. They return as soon as the text is
// there, so this costs nothing on a fast machine; the default of one second made
// whole pages fail on a busy or slow one.
configure({ asyncUtilTimeout: 8000 });

afterEach(() => {
  cleanup();
});
