import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { createServer } from "node:net";
import { join, resolve } from "node:path";
import { test, expect } from "@playwright/test";

// Does what docs/EVALUATOR_QUICKSTART.md tells a judge to do, in the same order, against the
// same command. When a page changes so that a step no longer works, this fails: change the
// guide (and docs/es/RECORRIDO_RAPIDO.md) together with the test.
const root = resolve(__dirname, "..", "..");
// Steps 4 and 5 use a panel that arrives with another branch (docs/overhaul/BRANCHES.md).
const hasWhatToBlock = existsSync(join(root, "frontend", "src", "components", "WhatToBlock.jsx"));

let demo;
let base;
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const freePort = () => new Promise((done) => {
  const probe = createServer();
  probe.listen(0, "127.0.0.1", () => { const { port } = probe.address(); probe.close(() => done(port)); });
});
const health = () => fetch(`${base}/health`).then((reply) => reply.json()).catch(() => null);

test.beforeAll(async () => {
  test.setTimeout(150_000);
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  demo = spawn(process.env.E2E_PYTHON || "python3", ["scripts/demo.py", "--no-browser", "--port", String(port)], { cwd: root, stdio: ["ignore", "ignore", "inherit"] });
  while (!(await health())) {
    if (demo.exitCode !== null) throw new Error("the demo did not start");
    await wait(500);
  }
  // The guide says to wait half a minute for the lists. Without internet they never come, and
  // the self-test then says so, which step 5 accepts too.
  for (let tries = 0; tries < 30 && (await health())?.blocklists?.state !== "ready"; tries += 1) await wait(2000);
});

test.afterAll(async () => {
  if (demo?.exitCode !== null) return;
  const stopped = new Promise((done) => demo.once("exit", done));
  demo.kill("SIGTERM");
  await stopped;
});

test("the eight steps of the five-minute quick start", async ({ page }) => {
  test.setTimeout(120_000);
  const open = (name) => page.getByRole("navigation").first().getByRole("button", { name }).click();
  const main = page.getByRole("main");
  const listsReady = (await health())?.blocklists?.state === "ready";

  await test.step("1: the grade and how to raise it", async () => {
    await page.goto(base);
    await expect(page.getByText("Demo household · simulated data")).toBeVisible();
    await expect(page.getByRole("heading", { name: "How to raise your grade" })).toBeVisible();
    await expect(main.getByText(/\b9\d\b/).first()).toBeVisible();
  });

  await test.step("2: why the tablet has this score", async () => {
    await open(/^Devices/);
    await page.getByRole("button", { name: "Kids' tablet" }).first().click();
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByText("Why this trust score")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
  });

  const checker = main.getByRole("article", { name: "Check a website" });
  const answer = checker.getByRole("status");
  const check = async (site) => {
    await checker.getByRole("textbox").fill(site);
    await checker.getByRole("button", { name: "Check" }).click();
  };

  await test.step("3: one website is blocked and one is not", async () => {
    await open(/^Protection/);
    if (listsReady) {
      await check("doubleclick.net");
      await expect(answer).toContainText("doubleclick.net would be blocked");
    }
    await check("wikipedia.org");
    await expect(answer).toContainText("wikipedia.org is not blocked");
  });

  await test.step("4: a pause for Leo reaches his tablet", async () => {
    await open(/^Family/);
    const leo = page.locator("article, section, li").filter({ has: page.getByRole("heading", { name: /Leo/ }) }).last();
    await leo.getByRole("button", { name: "Pause internet" }).click();
    await leo.getByRole("button", { name: "1 hour" }).click();
    await expect(leo.getByRole("button", { name: /Resume/ })).toBeVisible();
    if (!hasWhatToBlock) return;
    await open(/^Protection/);
    await checker.getByLabel("Check for").selectOption({ label: "Kids' tablet" });
    await check("khanacademy.org");
    await expect(answer).toContainText("khanacademy.org would be blocked");
    await expect(answer).toContainText(/paused/i);
  });

  await test.step("5: a kind of website, and a real test", async () => {
    await open(/^Protection/);
    if (hasWhatToBlock) {
      const social = main.getByRole("region", { name: "What to block" }).getByRole("switch", { name: "Block social media" });
      await social.click();
      await expect(social).toBeChecked();
    }
    await page.getByRole("button", { name: "Test my protection" }).click();
    const result = page.locator(".selftest-result");
    await expect(result).toBeVisible({ timeout: 30_000 });
    if (!listsReady) await expect(result).toContainText(/list|internet/i);
  });

  await test.step("6: the demo story, then its alerts", async () => {
    await open(/^Settings/);
    await page.getByRole("button", { name: "Play demo story" }).click();
    await expect(page.getByText("Investigation complete").first()).toBeVisible({ timeout: 40_000 });
    await open(/^Alerts/);
    await expect(main.getByText(/Simulated/).first()).toBeVisible();
  });

  await test.step("7: trackers and outside connections", async () => {
    await open(/^Protection/);
    await page.getByRole("tab", { name: "Privacy" }).click();
    await expect(page.getByRole("heading", { name: "Who's tracking you?" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Outside connections" })).toBeVisible();
    await expect(main.getByText(/Ads & trackers list/).first()).toBeVisible();
  });

  await test.step("8: dark, Spanish, and as narrow as a phone", async () => {
    await page.getByRole("radio", { name: "Dark" }).click();
    await page.locator("#sidebar-language").selectOption({ label: "Español" });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.locator("html")).toHaveAttribute("lang", "es");
    await expect(page.getByText("Hogar de demostración · datos simulados")).toBeVisible();
    await expect(page.getByRole("heading", { name: "¿Quién te rastrea?" })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });
});
