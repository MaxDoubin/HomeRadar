import { test, expect } from "@playwright/test";

// "Show how this was decided": the questions behind an answer of Check a website, opened and
// used with the keyboard alone, in both languages. Runs before smoke.spec.js, whose first test
// needs the untouched first-run wizard, so nothing here finishes setup.

const WORDS = {
  en: {
    page: "Protection", site: "Website to check", device: "Check for", check: "Check", line: "Show how this was decided",
    ads: "Is it on the list of ads and trackers? Yes, so it stops here", settled: "This settled it",
    time: "What about at another time?", checkTime: "Check this time", back: "Back to the current time",
    night: /Is it bedtime\? Yes, until 7:00\sAM, so it stops here/, answer: /^(Today|Tomorrow) at 10:00\sPM, doubleclick\.net would be blocked if protection is on by then\.$/,
    never: "What Home Radar can never see: the page itself, what you type, or anyone's messages.",
    simulated: /The rules are those of the simulated household/,
  },
  es: {
    page: "Protección", site: "Sitio web que revisar", device: "Revisar para", check: "Revisar", line: "Mostrar cómo se decidió",
    ads: "¿Está en la lista de anuncios y rastreadores? Sí, así que se detiene aquí", settled: "Esto lo decidió",
    time: "¿Y a otra hora?", checkTime: "Revisar esta hora", back: "Volver a la hora actual",
    night: /¿Es la hora de dormir\? Sí, hasta las 7:00\sa\.m\., así que se detiene aquí/, answer: /^(Hoy|Mañana) a las 10:00\sp\.m\., doubleclick\.net se bloquearía si para entonces la protección está activada\.$/,
    never: "Lo que Home Radar nunca puede ver: la página en sí, lo que escribes ni los mensajes de nadie.",
    simulated: /Las reglas son las del hogar simulado/,
  },
};

test.beforeAll(async ({ playwright }, info) => {
  const api = await playwright.request.newContext({ baseURL: info.project.use.baseURL });
  const { token } = await (await api.get("/pair/local-token", { headers: { "X-HomeRadar-Local": "1" } })).json();
  expect((await api.post("/demo/household-activity", { headers: { "X-HomeRadar-Token": token }, data: {} })).ok()).toBeTruthy();
  await api.dispose();
});

for (const [language, words] of Object.entries(WORDS)) {
  test(`the steps open and answer for another time by keyboard (${language})`, async ({ page }) => {
    await page.addInitScript((code) => window.localStorage.setItem("homeradar-language", code), language);
    await page.route("**/setup", (route) => (route.request().method() === "GET" ? route.fulfill({ json: { complete: true } }) : route.continue()));
    // The bedtime of the demo's tablet must not depend on the hour this test runs at.
    await page.route("**/dns/check?*", (route) => {
      const address = new URL(route.request().url());
      if (!address.searchParams.has("at")) address.searchParams.set("at", "12:00");
      return route.continue({ url: address.href });
    });
    await page.goto("/");
    await page.getByRole("navigation").first().getByRole("button", { name: words.page, exact: true }).click();

    await page.getByLabel(words.device).selectOption({ label: "Kids' tablet" });
    await page.getByLabel(words.site).focus();
    await page.keyboard.type("doubleclick.net");
    await page.keyboard.press("Enter");

    const steps = page.locator("details.decision-steps");
    const line = steps.locator("summary");
    await expect(line).toHaveText(words.line);
    await expect(steps).not.toHaveAttribute("open", /.*/);
    await line.focus();
    await page.keyboard.press("Enter");
    await expect(steps).toHaveAttribute("open", /.*/);
    const decided = steps.locator("li.decided");
    await expect(decided).toContainText(words.ads);
    await expect(decided).toContainText(words.settled);
    await expect(steps.locator("li").last()).toHaveClass("decided");
    await expect(steps.getByText(words.never)).toBeVisible();
    await expect(steps.getByText(words.simulated)).toBeVisible();

    // On to the time box with Tab, and 10 PM: bedtime decides first.
    await page.keyboard.press("Tab");
    await expect(steps.getByLabel(words.time)).toBeFocused();
    await steps.getByLabel(words.time).fill("22:00");
    await steps.getByRole("button", { name: words.checkTime }).focus();
    await page.keyboard.press("Enter");
    await expect(steps.getByRole("status")).toHaveText(words.answer);
    await expect(decided).toContainText(words.night);
    await steps.getByRole("button", { name: words.back }).focus();
    await page.keyboard.press("Enter");
    await expect(decided).toContainText(words.ads);
    await expect(steps.getByLabel(words.time)).toBeFocused();

    // On a small phone the words wrap; nothing is wider than the screen.
    await page.setViewportSize({ width: 360, height: 740 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
    for (const control of [line, steps.getByLabel(words.time), steps.getByRole("button", { name: words.checkTime })]) {
      expect((await control.boundingBox()).height).toBeGreaterThanOrEqual(44);
    }

    // Closed again the same way.
    await line.focus();
    await page.keyboard.press("Enter");
    await expect(steps.locator("li").first()).toBeHidden();
  });
}
