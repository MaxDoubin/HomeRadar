import { test, expect } from "@playwright/test";

// The wall display (kiosk/status-display.html) served by the appliance itself.
// It must work under the appliance CSP (no inline script), in English and Spanish,
// and stay calm when it only gets the short /status given to unpaired remote devices.

const problemsOf = (page) => {
  const problems = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") problems.push(`console: ${msg.text()}`);
  });
  page.on("pageerror", (err) => problems.push(`pageerror: ${err.message}`));
  return problems;
};

test("kiosk shows live numbers from the appliance in English", async ({ page }) => {
  const problems = problemsOf(page);
  await page.goto("/kiosk/status-display.html?lang=en#lan=http://192.168.1.50:8000");

  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  // Asked again each time: the first scan may find a device while the display is loading.
  await expect(async () => {
    const status = await (await page.request.get("/status")).json();
    const quick = { timeout: 1000 };
    await expect(page.locator("#devices")).toHaveText(String(status.device_count), quick);
    await expect(page.locator("#alerts")).toHaveText(String(status.open_alert_count), quick);
    // The letter comes from the appliance; a household still getting started has none.
    await expect(page.locator("#score")).toHaveText(status.security_grade.letter || "Getting started", quick);
  }).toPass({ timeout: 25_000 });
  await expect(page.locator("#state-text")).not.toHaveText(/CONNECTING|RECONNECTING|STATUS UNKNOWN/);

  // The e2e backend runs with web filtering off, and the kiosk must say so.
  await expect(page.locator("#protection-card")).toBeVisible();
  await expect(page.locator("#protection")).toHaveText("Filtering off");
  await expect(page.locator("#internet-card")).toBeVisible();
  await expect(page.locator("#internet")).toHaveText(/Online|Slow or unstable|Offline|Not checked yet/);
  await expect(page.locator("#lan")).toContainText("http://192.168.1.50:8000");
  expect(problems).toEqual([]);
});

test("kiosk is fully translated with ?lang=es", async ({ page }) => {
  const problems = problemsOf(page);
  await page.goto("/kiosk/status-display.html?lang=es");

  await expect(page.locator("html")).toHaveAttribute("lang", "es");
  await expect(page.getByText("DISPOSITIVOS", { exact: true })).toBeVisible();
  await expect(page.getByText("ALERTAS ABIERTAS", { exact: true })).toBeVisible();
  await expect(page.getByText("CALIFICACIÓN DE SEGURIDAD", { exact: true })).toBeVisible();
  await expect(page.locator("#protection")).toHaveText("Filtrado desactivado");
  await expect(page.locator("#internet")).toHaveText(/En línea|Lento o inestable|Sin conexión|Aún sin comprobar/);
  await expect(page.locator("#state-text")).toHaveText(/ALERTAS? ABIERTAS?/);
  // Nothing English is left in the labels.
  await expect(page.locator("main")).not.toContainText(/DEVICES|OPEN ALERT|SECURITY GRADE|PROTECTION\b/);
  expect(problems).toEqual([]);
});

test("kiosk follows the dashboard's saved language", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem("homeradar-language", "es"));
  await page.goto("/kiosk/status-display.html");
  await expect(page.locator("html")).toHaveAttribute("lang", "es");
  await expect(page.getByText("DISPOSITIVOS", { exact: true })).toBeVisible();
});

test("kiosk stays calm with the short status given to unpaired remote devices", async ({ page }) => {
  const problems = problemsOf(page);
  const asked = [];
  page.on("request", (request) => asked.push(new URL(request.url()).pathname));
  // What the appliance answers to a device that is neither local nor paired.
  await page.route(/\/status$/, (route) => {
    if (new URL(route.request().url()).pathname !== "/status") return route.continue();
    return route.fulfill({ json: { status: "ok", dns_enabled: false } });
  });
  await page.goto("/kiosk/status-display.html?lang=en");

  await expect(page.locator("#state-text")).toHaveText("ONLINE");
  await expect(page.locator("#note")).toContainText("only shown on the appliance's own screen");
  for (const id of ["#score", "#devices", "#alerts"]) await expect(page.locator(id)).toHaveText("--");
  await expect(page.locator("#extras")).toBeHidden();
  // It does not ask for routes that would be refused without pairing.
  expect(asked).not.toContain("/protection/status");
  expect(asked).not.toContain("/internet-health/status");
  expect(problems).toEqual([]);
});
