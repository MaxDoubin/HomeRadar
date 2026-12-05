import { afterEach, describe, expect, it } from "vitest";
import { getLanguage, setLanguage, t } from "./i18n";

afterEach(() => setLanguage("en"));

describe("i18n", () => {
  it("returns English text unchanged by default", () => {
    expect(getLanguage()).toBe("en");
    expect(t("Language")).toBe("Language");
  });

  it("translates known strings to Spanish and falls back to English for unknown ones", () => {
    setLanguage("es");
    expect(t("Language")).toBe("Idioma");
    expect(t("A sentence nobody translated")).toBe("A sentence nobody translated");
    expect(document.documentElement.lang).toBe("es");
  });

  it("fills placeholders in both languages", () => {
    expect(t("{count} devices", { count: 3 })).toBe("3 devices");
    setLanguage("es");
    expect(t("{count} devices", { count: 3 })).toBe("3 devices");
  });

  it("ignores unsupported languages", () => {
    expect(setLanguage("xx")).toBe("en");
  });
});
