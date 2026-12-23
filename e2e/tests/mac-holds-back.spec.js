import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";

// A Mac that doesn't let Home Radar talk to the devices at home. The browser suite runs on
// Linux, where that never happens, so GET /protection/status and the button's answer are made
// up here; tests/test_lan_access.py covers how the appliance comes to say it.
//
// Sorts before smoke.spec.js, which needs the untouched first-run wizard, so this file answers
// "is setup complete?" itself.

const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");

const WORDS = {
  en: {
    nav: "Protection", title: "Your Mac is holding Home Radar back", check: "Check again", rescue: "Open the rescue card", fix: "See how to fix it",
    path: ["On the Mac that runs Home Radar", "websites may not open on them", "press Q", "System Settings", "Privacy & Security", "Local Network", "choose Allow"],
    list: "Devices", missing: "Your Mac is holding Home Radar back, so this scan couldn't find most of your devices.", devices: "so most of your devices may be missing here.",
    still: "Your Mac still isn't letting Home Radar through.", thanks: "Your Mac lets Home Radar through now.",
    allow: "If your Mac asks whether Home Radar may find devices on your network, choose Allow.",
  },
  es: {
    nav: "Protección", title: "Tu Mac no le da permiso a Home Radar", check: "Revisar de nuevo", rescue: "Abrir la tarjeta de rescate", fix: "Ver cómo arreglarlo",
    path: ["En la Mac donde funciona Home Radar", "no se les abran los sitios web", "presiona Q", "Configuración del Sistema", "Privacidad y seguridad", "Red local", "elige Permitir"],
    list: "Dispositivos", missing: "Tu Mac no le da permiso a Home Radar, así que este escaneo no pudo encontrar la mayoría de tus dispositivos.", devices: "puede que aquí falte la mayoría de tus dispositivos.",
    still: "Tu Mac sigue sin darle permiso a Home Radar.", thanks: "Tu Mac ya le dio permiso a Home Radar.",
    allow: "Si tu Mac pregunta si Home Radar puede buscar dispositivos en tu red, elige Permitir.",
  },
};

test.use({ viewport: { width: 320, height: 740 }, contextOptions: { reducedMotion: "reduce" } });

// A test may end while the page still waits for one of the made-up answers.
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

// The switch in the Mac's settings, as far as the page can tell.
async function madeUpMac(page, { language, theme, setUp = true }) {
  const mac = { heldBack: true };
  const access = () => (mac.heldBack ? { state: "held_back", in_use: true } : { state: "ok", in_use: false });
  await page.addInitScript(([chosenTheme, chosenLanguage]) => {
    localStorage.setItem("homeradar-theme", chosenTheme);
    localStorage.setItem("homeradar-language", chosenLanguage);
  }, [theme, language]);
  await page.route((url) => url.pathname === "/setup", (route) => (route.request().method() === "GET"
    ? route.fulfill({ json: { complete: setUp, requirements: { mac_asks_about_network: true } } })
    : route.abort()));
  await page.route((url) => url.pathname === "/protection/status", async (route) => {
    const real = await (await route.fetch()).json();
    await route.fulfill({ json: mac.heldBack
      ? { ...real, level: "unprotected", protected_devices: 0, dns: { ...real.dns, listening: true }, dns_filtering_enabled: true, lan_access: access(),
        headline: "Your Mac is holding Home Radar back. It won't let Home Radar talk to the devices in your home." }
      : { ...real, lan_access: access() } });
  });
  await page.route((url) => url.pathname === "/protection/lan-access/check", (route) => route.fulfill({ json: access() }));
  // What the live data and a scan say on such a Mac.
  await page.route((url) => url.pathname === "/dashboard", async (route) => {
    const real = await (await route.fetch()).json();
    await route.fulfill({ json: { ...real, status: { ...real.status, lan_access: access().state } } });
  });
  await page.route((url) => url.pathname === "/scan", (route) => route.fulfill({ json: { devices_found: 1, devices: [], lan_access: access().state } }));
  await page.goto("/");
  return mac;
}

const noSidewaysScrolling = (page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

async function noAccessibilityProblems(page, selector) {
  await page.evaluate(axeSource);
  const found = await page.evaluate((scope) => window.axe.run(scope, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] })
    .then((result) => result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`)), selector);
  expect(found).toEqual([]);
}

// Presses Tab until `target` has the focus, as somebody without a mouse would.
async function tabTo(page, target) {
  for (let presses = 0; presses < 60; presses += 1) {
    if (await target.evaluate((node) => node === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  throw new Error("Tab never got there");
}

for (const language of ["en", "es"]) {
  for (const theme of ["light", "dark"]) {
    test(`from Home to the switch and back with the keyboard only (${language}, ${theme}, 320px)`, async ({ page }) => {
      const words = WORDS[language];
      const mac = await madeUpMac(page, { language, theme });
      const banner = page.getByTestId("protection-banner");
      await expect(banner).toContainText(words.title);
      expect(await noSidewaysScrolling(page)).toBe(true);
      await noAccessibilityProblems(page, "[data-testid=protection-banner]");

      await tabTo(page, banner.getByRole("button", { name: words.fix }));
      await page.keyboard.press("Enter");
      const card = page.getByTestId("mac-holds-back");
      await expect(card.getByRole("heading", { level: 2, name: words.title })).toBeVisible();
      for (const name of words.path) await expect(card).toContainText(name);
      await expect(page.locator(".protection-hero")).toHaveCount(1);
      await expect(card.getByRole("button", { name: words.rescue })).toBeVisible();
      expect(await noSidewaysScrolling(page)).toBe(true);
      await noAccessibilityProblems(page, "[data-testid=mac-holds-back]");

      const check = card.getByRole("button", { name: words.check });
      expect((await check.boundingBox()).height).toBeGreaterThanOrEqual(44);
      await tabTo(page, check);
      await page.keyboard.press("Enter");
      await expect(card).toContainText(words.still);
      await expect(check).toBeFocused();

      mac.heldBack = false; // the family turned the switch on
      await page.keyboard.press("Enter");
      const thanks = page.getByTestId("mac-lets-go");
      await expect(thanks).toContainText(words.thanks);
      await expect(thanks).toBeFocused();
      await expect(card).toBeHidden();
      await noAccessibilityProblems(page, "[data-testid=mac-lets-go]");
    });
  }

  test(`a scan and the list of devices say what the Mac keeps from them (${language}, 320px)`, async ({ page }) => {
    const words = WORDS[language];
    // Live data from the real appliance would say again that no Mac is in the way.
    await page.routeWebSocket(/\/ws/, () => {});
    await madeUpMac(page, { language, theme: "light" });
    await expect(page.getByTestId("protection-banner")).toContainText(words.title);
    await page.locator(".scan-mini").click();
    const toast = page.locator(".toast");
    await expect(toast).toContainText(words.missing);
    expect(await noSidewaysScrolling(page)).toBe(true);
    await noAccessibilityProblems(page, ".toast");
    await toast.getByRole("button", { name: words.fix }).click();
    await expect(page.getByTestId("mac-holds-back")).toBeVisible();

    await page.locator("nav").getByRole("button", { name: words.list }).click();
    const line = page.getByTestId("mac-hides-devices");
    await expect(line).toContainText(words.devices);
    expect(await noSidewaysScrolling(page)).toBe(true);
    await noAccessibilityProblems(page, "[data-testid=mac-hides-devices]");
    await line.getByRole("button", { name: words.fix }).click();
    await expect(page.getByTestId("mac-holds-back")).toBeVisible();
  });

  test(`the first step of setup says to choose Allow (${language})`, async ({ page }) => {
    await madeUpMac(page, { language, theme: "light", setUp: false });
    await expect(page.getByRole("dialog").getByText(WORDS[language].allow)).toBeVisible();
    expect(await noSidewaysScrolling(page)).toBe(true);
  });
}

test("the notice goes away by itself, without a reload, and takes the keyboard along", async ({ page }) => {
  await page.clock.install();
  const mac = await madeUpMac(page, { language: "en", theme: "light" });
  await page.getByTestId("protection-banner").getByRole("button", { name: WORDS.en.fix }).click();
  await expect(page.getByTestId("mac-holds-back")).toBeVisible();
  await page.getByRole("button", { name: WORDS.en.check }).focus();
  mac.heldBack = false;
  await page.clock.runFor(21_000);
  await expect(page.getByTestId("mac-holds-back")).toBeHidden();
  await expect(page.getByTestId("mac-lets-go")).toContainText(WORDS.en.thanks);
  await expect(page.getByTestId("mac-lets-go")).toBeFocused();
  await page.clock.runFor(3 * 60_000 + 1_000);
  await expect(page.getByTestId("mac-lets-go")).toBeHidden();
});
