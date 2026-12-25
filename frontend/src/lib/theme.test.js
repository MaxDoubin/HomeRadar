import { beforeEach, describe, expect, it } from "vitest";
import { THEME_KEY, applyTheme, getTheme, initTheme, setTheme } from "./theme";

beforeEach(() => {
  window.localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});

describe("theme preference", () => {
  it("defaults to auto with no data-theme attribute", () => {
    expect(getTheme()).toBe("auto");
    expect(initTheme()).toBe("auto");
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
  });

  it("stores light and dark and applies them to <html>", () => {
    expect(setTheme("dark")).toBe("dark");
    expect(window.localStorage.getItem(THEME_KEY)).toBe("dark");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    setTheme("light");
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
  });

  it("returns to auto by clearing the attribute and the stored value", () => {
    setTheme("dark");
    setTheme("auto");
    expect(window.localStorage.getItem(THEME_KEY)).toBeNull();
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
  });

  it("restores a saved choice on init and ignores junk values", () => {
    window.localStorage.setItem(THEME_KEY, "dark");
    expect(initTheme()).toBe("dark");
    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    window.localStorage.setItem(THEME_KEY, "neon");
    expect(getTheme()).toBe("auto");
    applyTheme("auto");
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
  });
});
