import { test, expect } from "@playwright/test";

// The shorter menu with the keyboard only, on a small phone, in both languages: every page and
// every tab, and the closed lines on the way. axe and the 44 px targets are accessibility.spec.js.
//
// This file sorts before smoke.spec.js, whose first test needs the untouched first-run wizard,
// so nothing here finishes setup: the browser's question about it is answered here.

const WORDS = {
  en: {
    more: "More", week: "This week and in total", advanced: "Advanced",
    pages: [
      ["Home", /./],
      ["Family", "Family"],
      ["Devices", "Devices", ["Live map", "Live map"]],
      ["Alerts", "Alerts"],
      ["Protection", "Am I protected?", ["Privacy", "Who's tracking you?"]],
      ["What happened", "What happened", ["Website lookups", "Website lookups"]],
      ["Internet health", "Internet health"],
      ["Settings", "Settings"],
    ],
  },
  es: {
    more: "Más", week: "Esta semana y en total", advanced: "Avanzado",
    pages: [
      ["Inicio", /./],
      ["Familia", "Familia"],
      ["Dispositivos", "Dispositivos", ["Mapa en vivo", "Mapa en vivo"]],
      ["Alertas", "Alertas"],
      ["Protección", "¿Estoy protegido?", ["Privacidad", "¿Quién te rastrea?"]],
      ["Qué pasó", "Qué pasó", ["Consultas de sitios web", "Consultas de sitios web"]],
      ["Salud del internet", "Salud del internet"],
      ["Configuración", "Configuración"],
    ],
  },
};

test.use({ viewport: { width: 360, height: 740 }, contextOptions: { reducedMotion: "reduce" } });

async function open(page, { language = "en", saved = {} } = {}) {
  await page.addInitScript((values) => { for (const [key, value] of Object.entries(values)) window.localStorage.setItem(key, value); }, { "homeradar-language": language, ...saved });
  await page.route("**/setup", (route) => (route.request().method() === "GET" && new URL(route.request().url()).pathname === "/setup"
    ? route.fulfill({ json: { complete: true } })
    : route.continue()));
  await page.goto("/");
  await expect(page.getByTestId("overview")).toBeVisible();
}

// Presses Tab (or Shift+Tab) until the control has the focus, as a person without a mouse does.
async function walkTo(page, control, key = "Tab") {
  for (let step = 0; step < 150; step += 1) {
    if (await control.evaluate((el) => el === document.activeElement)) return;
    await page.keyboard.press(key);
  }
  throw new Error(`the keyboard does not reach ${control}`);
}

const menu = (page) => page.getByRole("navigation").first();
const heading = (page) => page.getByRole("main").getByRole("heading", { level: 1 });
const fits = async (page, place) => expect.soft(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${place} scrolls sideways`).toBeLessThanOrEqual(0);

for (const [language, words] of Object.entries(WORDS)) {
  test(`all eight pages with the keyboard on a 360 px phone (${language})`, async ({ page }) => {
    test.setTimeout(180_000);
    await open(page, { language });
    // Four pages and More sit in the bar.
    await expect(menu(page).getByRole("button")).toHaveCount(5);
    await expect(menu(page).getByRole("button")).toHaveText([...words.pages.slice(0, 4).map(([name]) => new RegExp(`^${name}`)), words.more]);

    for (const [index, [name, title, tab]] of words.pages.entries()) {
      if (index < 4) await walkTo(page, menu(page).getByRole("button", { name: new RegExp(`^${name}`) }), "Shift+Tab");
      else {
        await walkTo(page, menu(page).getByRole("button", { name: words.more }), "Shift+Tab");
        await page.keyboard.press("Enter");
        await walkTo(page, page.getByRole("dialog").getByRole("button", { name, exact: true }));
      }
      await page.keyboard.press("Enter");
      await expect(heading(page)).toHaveText(title);
      await expect(heading(page)).toBeFocused();
      await fits(page, name);

      if (!tab) continue;
      const chosen = page.getByRole("tablist").first().getByRole("tab", { selected: true }); // the setup steps have tabs too
      await walkTo(page, chosen, "Shift+Tab");
      await page.keyboard.press("ArrowRight");
      await expect(page.getByRole("tab", { name: tab[0] })).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(heading(page)).toHaveText(tab[1]);
      await expect(page).toHaveTitle(`${tab[0]} · Home Radar`);
      await expect(heading(page)).toBeFocused();
      await fits(page, tab[0]);
    }

    // What is folded away on Home opens with the keyboard, and stays where it is.
    await page.keyboard.press("g");
    await page.keyboard.press("h");
    await expect(page.getByTestId("overview")).toBeVisible();
    const week = page.locator("details", { has: page.getByRole("heading", { name: words.week }) }).locator("summary").first();
    await walkTo(page, week);
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("bedtime-card")).toBeVisible();
    await expect(week).toBeFocused();
    await fits(page, words.week);
  });
}

test("a home that had the longer menu reads once what moved", async ({ page }) => {
  await open(page, { saved: { "homeradar-whats-new": "1.0" } });
  const notes = page.getByRole("dialog"); // about the update; they open once the version is known
  await expect(notes).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(notes).toHaveCount(0);
  const card = page.getByTestId("check-list");
  await expect(card.getByRole("heading", { name: "What moved" })).toBeVisible();
  await fits(page, "What moved");
  await card.getByRole("button", { name: /^Protection/ }).first().click();
  await expect(menu(page).getByRole("button", { name: "More" })).toHaveClass(/active/);
  await menu(page).getByRole("button", { name: "Home" }).click();
  await card.getByRole("button", { name: "Got it" }).click();
  await expect(card).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("overview")).toBeVisible();
  await expect(card).toHaveCount(0);
});

// Whether the browser really shows what a link promised: the cards above it load later and grow.
test("a link to a part of a page ends at that part, also when the cards above it are slow", async ({ page }) => {
  for (const [width, height] of [[360, 740], [1366, 850]]) {
    await page.setViewportSize({ width, height });
    await open(page, { saved: { "homeradar-updated": "1.0" } });
    await page.route("**/dns/categories", async (route) => { await new Promise((done) => { setTimeout(done, 700); }); await route.continue(); });
    for (const [button, title] of [["Protection, “Always allowed websites”", "Always allowed websites"], ["Protection, “Check a website”", "Check a website"]]) {
      await page.keyboard.press("g");
      await page.keyboard.press("h");
      const categories = page.waitForResponse("**/dns/categories");
      await page.getByTestId("check-list").getByRole("button", { name: button }).click();
      const target = page.getByRole("main").getByRole("heading", { level: 2, name: title });
      await expect(target).toBeFocused();
      await categories;
      await expect(page.locator(".category-list li").first()).toBeAttached();
      await expect(target).toBeInViewport({ ratio: 1 });
      const [top, bar] = [await target.boundingBox(), await page.locator(".topbar").boundingBox()];
      expect(top.y, `${title} at ${width} px is under the top bar`).toBeGreaterThanOrEqual(bar.y + bar.height);
      expect(top.y, `${title} at ${width} px`).toBeLessThan(height / 2);
    }
    await page.unroute("**/dns/categories");
  }
});

test("a new home sees no card about a menu it never had", async ({ page }) => {
  await open(page);
  await page.waitForLoadState("networkidle");
  await expect(page.getByTestId("check-list")).toHaveCount(0);
});

test("a device on Home has room for its name on a computer", async ({ page }) => {
  for (const width of [1366, 1024]) {
    await page.setViewportSize({ width, height: 850 });
    await open(page);
    const rows = page.locator(".devices-panel .device-row");
    await expect(rows.first()).toBeVisible();
    const tallest = Math.max(...await rows.evaluateAll((all) => all.map((row) => row.getBoundingClientRect().height)));
    expect(tallest, `${width}px`).toBeLessThan(110);
  }
});
