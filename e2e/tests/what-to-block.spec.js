import { test, expect } from "@playwright/test";

// "What to block": the home, a person, and one device, in a real browser against the demo
// backend. Runs last (files run alphabetically) and puts back everything it changes.

const nav = (page, name) => page.getByRole("navigation").first().getByRole("button", { name });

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

async function call(page, method, path, data) {
  const { token } = await (
    await page.request.get("/pair/local-token", { headers: { "X-HomeRadar-Local": "1" } })
  ).json();
  const res = await page.request.fetch(path, { method, data, headers: { "X-HomeRadar-Token": token } });
  expect(res.ok(), `${method} ${path} -> ${res.status()}`).toBeTruthy();
  return res.json();
}

test.beforeEach(async ({ page }) => {
  await ensureSetUp(page);
});

test("a kind of website can be blocked for the whole home, and quick taps all count", async ({ page }) => {
  // Slow the saves down, so the second tap lands while the first is still on its way.
  await page.route("**/dns/categories/gambling", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 400));
    await route.continue();
  });
  await nav(page, /^Protection/).click();
  const gambling = page.getByRole("switch", { name: "Block gambling" });
  await expect(gambling).not.toBeChecked();
  await gambling.click();
  await gambling.click();
  await expect(page.getByText("Gambling: no longer blocked at home.")).toBeVisible();
  await page.reload();
  await nav(page, /^Protection/).click();
  await expect(gambling).not.toBeChecked();
  await gambling.click();
  await expect(page.getByText("Gambling: now blocked at home.")).toBeVisible();
  await page.reload();
  await nav(page, /^Protection/).click();
  await expect(gambling).toBeChecked();
  await call(page, "POST", "/dns/categories/gambling", { enabled: false });
});

test("a person's age is a starting point, can be undone, and one choice can be changed", async ({ page }) => {
  const person = await call(page, "POST", "/people", { name: "Robin", role: "kid" });
  try {
    await nav(page, /^Family/).click();
    const open = page.getByRole("button", { name: "What to block for Robin" });
    await open.click();
    const dialog = page.getByRole("dialog");
    const kid = dialog.getByRole("button", { name: /^Kid/ });
    const social = dialog.getByRole("combobox", { name: "Social media" });
    await expect(kid).toHaveAttribute("aria-pressed", "false");
    await kid.click();
    await expect(kid).toHaveAttribute("aria-pressed", "true");
    await expect(social).toHaveValue("on");
    await dialog.getByRole("button", { name: "Undo" }).click();
    await expect(social).toHaveValue("inherit");
    await expect(kid).toBeFocused();
    await social.selectOption("on");
    await expect(dialog.getByText("Saved.")).toBeVisible();
    await dialog.getByRole("button", { name: "Done" }).click();
    await expect(open).toBeFocused();
    await expect(page.getByRole("listitem", { name: "Robin" }).getByText(/^Set to block: .*social media/)).toBeVisible();
  } finally {
    await call(page, "DELETE", `/people/${person.id}`);
  }
});

test("Set up protection brings the guide into view, below the top bar", async ({ page }) => {
  await page.route("**/dns/categories", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), protection_on: false } });
  });
  await nav(page, /^Protection/).click();
  await page.getByRole("button", { name: "Set up protection" }).click();
  const heading = page.getByRole("heading", { name: "Set up protection" });
  await expect(heading).toBeFocused();
  const bar = await page.locator("header.topbar, .topbar").first().boundingBox();
  await expect.poll(async () => (await heading.boundingBox()).y).toBeGreaterThanOrEqual(bar.y + bar.height);
});
