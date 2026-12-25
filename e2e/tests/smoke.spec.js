import { test, expect } from "@playwright/test";

// Smoke tests run serially against one demo-mode backend (see playwright.config.mjs).
// Selectors are role/text based so they survive visual rework of the UI.

const consoleProblems = new WeakMap();

test.beforeEach(({ page }) => {
  const problems = [];
  consoleProblems.set(page, problems);
  page.on("console", (msg) => {
    if (msg.type() === "error") problems.push(`console: ${msg.text()}`);
  });
  page.on("pageerror", (err) => problems.push(`pageerror: ${err.message}`));
});

const nav = (page, name) => page.getByRole("navigation").first().getByRole("button", { name });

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

async function demoApi(page, path, body) {
  const { token } = await (
    await page.request.get("/pair/local-token", { headers: { "X-HomeRadar-Local": "1" } })
  ).json();
  const res = await page.request.post(path, {
    data: body,
    headers: { "X-HomeRadar-Token": token },
  });
  expect(res.ok(), `${path} -> ${res.status()}`).toBeTruthy();
  return res.json();
}

test("first-run setup completes", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /network lookout/i })).toBeVisible();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: /Open Home Radar/ }).click();
  await expect(page.getByRole("heading", { name: /network lookout/i })).toBeHidden();
  await expect(nav(page, /^Home/)).toBeVisible();

  // The wizard must not come back after a reload.
  await page.reload();
  await expect(nav(page, /^Home/)).toBeVisible();
  await expect(page.getByRole("heading", { name: /network lookout/i })).toBeHidden();
});

test("home renders a security grade", async ({ page }) => {
  await ensureSetUp(page);
  await expect(page.getByText("Security grade")).toBeVisible();
  const status = await (await page.request.get("/dashboard")).json();
  expect(typeof status.status.security_score).toBe("number");
});

test("devices page lists devices", async ({ page }) => {
  await ensureSetUp(page);
  // Guarantee at least one device regardless of what the host network scan found.
  await demoApi(page, "/demo/simulate-attack", { kind: "new_device" });
  await nav(page, /^Devices/).click();
  await expect(page.getByRole("heading", { name: "Devices", level: 1 })).toBeVisible();
  const devices = await (await page.request.get("/devices")).json();
  expect(devices.length).toBeGreaterThan(0);
  await expect(page.getByText(devices[0].ip).first()).toBeVisible();
});

test("a simulated alert shows up on the Alerts page", async ({ page }) => {
  await ensureSetUp(page);
  await demoApi(page, "/demo/simulate-attack", { kind: "deauth" });
  await nav(page, /^Alerts/).click();
  await expect(page.getByRole("heading", { name: "Alerts", level: 1 })).toBeVisible();
  // The alert is shown in plain words; the technical wording sits under "Technical details".
  const alert = page
    .getByRole("main")
    .locator("article, li, section, div")
    .filter({ has: page.getByText("Many Wi-Fi disconnect frames seen", { exact: true }) })
    .filter({ has: page.getByText("Technical details") })
    .last();
  await expect(alert.getByText("Many Wi-Fi disconnect frames seen", { exact: true })).toBeVisible();
  await expect(alert.getByText("Simulated", { exact: true })).toBeVisible();
  await alert.getByText("Technical details").click();
  await expect(alert.getByText(/deauthenticat/i).first()).toBeVisible();
});

const EVERY_PAGE = [/^Home/, /^Family/, /^Devices/, /^Alerts/, /^Protection/, /^What happened/, /^Internet health/, /^Settings/];

// Opens every other tab of the page that is open, one after the other.
async function eachTab(page, look) {
  const tabs = page.getByRole("tablist").first().getByRole("tab"); // a guide on the page may have its own
  for (let index = 1; index < await tabs.count(); index += 1) {
    await tabs.nth(index).click();
    await page.waitForLoadState("networkidle");
    await look?.(await tabs.nth(index).textContent());
  }
}

test("no console errors while browsing every page", async ({ page }) => {
  await ensureSetUp(page);
  for (const name of EVERY_PAGE) {
    await nav(page, name).click();
    await page.waitForLoadState("networkidle");
    await eachTab(page);
  }
  expect(consoleProblems.get(page)).toEqual([]);
});

test.describe("phone viewport", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("no horizontal overflow on any page", async ({ page }) => {
    await ensureSetUp(page);
    for (const name of EVERY_PAGE) {
      const item = nav(page, name);
      // Pages past the five-tab bar live in the phone "More" sheet.
      if (await item.isVisible()) await item.click();
      else {
        await nav(page, "More").click();
        await page.getByRole("dialog", { name: "More pages" }).getByRole("button", { name }).click();
      }
      await page.waitForLoadState("networkidle");
      const fits = async (place) => {
        const overflow = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        );
        expect(overflow, `horizontal overflow on ${place}`).toBeLessThanOrEqual(0);
      };
      await fits(name);
      await eachTab(page, fits);
    }
  });

  test("the first-run guide stays inside the screen with the setup steps open", async ({ page }) => {
    await page.route("**/setup", async (route) => {
      const response = await route.fetch();
      return route.fulfill({ response, json: { ...(await response.json()), complete: false } });
    });
    await page.goto("/");
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByText("Show me how to point devices at Home Radar").click();
    const undo = page.getByText(/set DNS back to Automatic/).first();
    await undo.scrollIntoViewIfNeeded();
    for (const part of [page.locator(".setup"), undo]) {
      const box = await part.boundingBox();
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(390);
    }
  });
});
