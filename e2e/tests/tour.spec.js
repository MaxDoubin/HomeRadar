import { test, expect } from "@playwright/test";

// Covers the pages and shell controls added in the overhaul: Protection, Internet health,
// What happened (timeline), Privacy "Your data", the language picker and the theme toggle.
// Runs after smoke.spec.js (files run alphabetically, serially, against one demo backend);
// smoke's first test needs the untouched first-run wizard, so keep this file sorted after it.
// Selectors are role/text based so they survive visual rework of the UI.

const sidebar = (page) => page.getByRole("navigation").first();
const nav = (page, name) => sidebar(page).getByRole("button", { name });

// Finishes the first-run wizard if it is showing; a no-op once setup is done.
async function ensureSetUp(page) {
  await page.goto("/");
  const dialogTitle = page.getByRole("heading", { name: /network lookout/i });
  const home = nav(page, /^Home/);
  await expect(dialogTitle.or(home)).toBeVisible();
  if (await dialogTitle.isVisible()) {
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: /Open Home Radar/ }).click();
  }
  await expect(home).toBeVisible();
}

test.beforeEach(async ({ page }) => {
  await ensureSetUp(page);
});

test("Protection shows a status hero and a self-test button", async ({ page }) => {
  await nav(page, /^Protection/).click();
  await expect(page.getByRole("heading", { name: "Am I protected?", level: 1 })).toBeVisible();
  // The hero is the first h2 on the page: a plain-language verdict such as "You're protected".
  const hero = page.getByRole("main").getByRole("heading", { level: 2 }).first();
  await expect(hero).toBeVisible();
  await expect(hero).not.toHaveText(/Couldn't check your protection/);
  await expect(page.getByRole("progressbar", { name: "Devices protected" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Test my protection" })).toBeEnabled();
});

test("Internet health shows a status hero and Check now", async ({ page }) => {
  await nav(page, /^Internet health/).click();
  await expect(page.getByRole("heading", { name: "Internet health", level: 1 })).toBeVisible();
  const hero = page.getByRole("main").getByRole("heading", { level: 2 }).first();
  await expect(hero).toBeVisible();
  await expect(hero).not.toHaveText(/Couldn't check your internet/);
  await expect(page.getByRole("button", { name: "Check now" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "What we checked" })).toBeVisible();
});

test("What happened shows the timeline and its filters", async ({ page }) => {
  await nav(page, /^What happened/).click();
  await expect(nav(page, /^What happened/)).toHaveAttribute("aria-current", "page");
  await expect(page.getByText(/A simple log of the important things Home Radar noticed/)).toBeVisible();
  const filters = page.getByRole("group", { name: "Show only" });
  await expect(filters.getByRole("button", { name: "Everything" })).toHaveAttribute("aria-pressed", "true");
  await filters.getByRole("button", { name: "New devices" }).click();
  await expect(filters.getByRole("button", { name: "New devices" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("We couldn't load your activity")).toBeHidden();
});

test("Privacy has a Your data section", async ({ page }) => {
  await nav(page, /^Protection/).click();
  await page.getByRole("tab", { name: "Privacy" }).click();
  await expect(page.getByRole("heading", { name: "Who's tracking you?", level: 1 })).toBeVisible();
  const yourData = page.getByRole("region", { name: "Your data" });
  await expect(yourData.getByRole("heading", { name: "Your data", level: 2 })).toBeVisible();
  for (const name of ["Outside connections", "How long to keep history", "Download my data", "Delete history"]) {
    await expect(yourData.getByRole("heading", { name, level: 3 })).toBeVisible();
  }
});

test("switching the language to Español translates the sidebar", async ({ page }) => {
  await sidebar(page).locator("xpath=..").getByRole("combobox", { name: /Language/ }).selectOption({ label: "Español" });
  await expect(nav(page, /^Inicio/)).toBeVisible();
  await expect(nav(page, /^Home/)).toHaveCount(0);
  await expect(page.locator("html")).toHaveAttribute("lang", "es");

  // The choice survives a reload.
  await page.reload();
  await expect(nav(page, /^Inicio/)).toBeVisible();
});

test("switching the theme to Dark sets data-theme on <html>", async ({ page }) => {
  const appearance = page.getByRole("radiogroup", { name: "Appearance" });
  await appearance.getByRole("radio", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(appearance.getByRole("radio", { name: "Dark" })).toBeChecked();

  // The choice survives a reload.
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});
