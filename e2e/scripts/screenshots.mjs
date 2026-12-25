// Takes the pictures in docs/images from the demo household, at twice the normal size.
//
//   cd e2e && npm ci && node scripts/screenshots.mjs            all pictures
//   node scripts/screenshots.mjs home family                    only these
//
// It starts scripts/demo.py itself (E2E_PYTHON chooses the interpreter), waits for the block
// lists and opens each page the way a visitor would. The line "Demo household · simulated data"
// in every picture is the app's own; a picture without it is refused.
// SHOTS_OUT writes somewhere other than docs/images.
//
// Run this last, after everything that changes how a page looks, and read the alt texts in
// README.md, README.es.md, docs/ and docs/es/ next to the new pictures.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";
import { NAV } from "../../frontend/src/lib/nav.js";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const out = resolve(process.env.SHOTS_OUT || join(root, "docs", "images"));
const only = process.argv.slice(2);
const MAX_BYTES = 290_000;
const DESKTOP = { width: 1280, height: 832 };
const PHONE = { width: 390, height: 844 };

const all = [["en", "light"], ["en", "dark"], ["es", "light"], ["es", "dark"]];
const light = [["en", "light"], ["es", "light"]];
const dark = [["en", "dark"], ["es", "dark"]];

const topOf = (selector) => async (page) => {
  const target = page.locator(selector).first();
  if (!(await target.count())) return;
  await target.evaluate((element) => {
    const bar = document.querySelector("header")?.getBoundingClientRect().bottom || 0;
    window.scrollTo(0, element.getBoundingClientRect().top + window.scrollY - bar - 24);
  });
};

const SHOTS = [
  { name: "home", nav: "Overview", view: DESKTOP, looks: all },
  { name: "device", nav: "Devices", view: DESKTOP, looks: dark, act: async (page) => {
    // The tablet lost points for a real reason, so its panel shows how a score is explained.
    await page.getByRole("button", { name: "Kids' tablet" }).first().click();
    await page.getByRole("dialog").waitFor();
  } },
  { name: "what-to-block", nav: "Protection", view: { width: 1280, height: 900 }, looks: light, act: topOf(".what-to-block") },
  { name: "home-phone", nav: "Overview", view: PHONE, looks: light },
  { name: "family-phone", nav: "Family", view: PHONE, looks: dark },
  { name: "privacy-phone", nav: "Protection", view: PHONE, looks: light, act: async (page) => {
    await page.getByRole("tab").nth(1).click();
    await wait(1200);
  } },
  // Last, because the story adds a device and alerts to the household.
  { name: "live", nav: "Settings", view: DESKTOP, looks: [["en", "light"]], act: async (page) => {
    await page.getByRole("button", { name: "Play demo story" }).click();
    await page.getByText("Investigation complete").first().waitFor({ timeout: 30_000 });
  } },
];

const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const freePort = () => new Promise((done) => {
  const probe = createServer();
  probe.listen(0, "127.0.0.1", () => { const { port } = probe.address(); probe.close(() => done(port)); });
});

async function openPage(page, id) {
  const bar = page.getByRole("navigation").first();
  const tab = bar.locator("> button").nth(NAV.findIndex((item) => item.id === id));
  if (await tab.isVisible()) return tab.click();
  // On a phone the later pages are in the "More" sheet, in the same order.
  await bar.locator("button[aria-haspopup]").first().click();
  const more = NAV.filter((item) => item.more).findIndex((item) => item.id === id);
  return page.getByRole("dialog").getByRole("button").filter({ has: page.locator("svg") }).nth(more).click();
}

// Saves the picture as WebP, drawn by the browser itself.
async function save(context, png, file) {
  const page = await context.newPage();
  const bytes = await page.evaluate(async ({ source, limit }) => {
    const picture = new Image();
    picture.src = source;
    await picture.decode();
    const canvas = document.createElement("canvas");
    canvas.width = picture.naturalWidth;
    canvas.height = picture.naturalHeight;
    canvas.getContext("2d").drawImage(picture, 0, 0);
    for (let quality = 0.92; quality > 0.4; quality -= 0.08) {
      const encoded = canvas.toDataURL("image/webp", quality).split(",")[1];
      if (encoded.length * 0.75 <= limit) return encoded;
    }
    throw new Error("too large even at low quality");
  }, { source: `data:image/png;base64,${png.toString("base64")}`, limit: MAX_BYTES });
  await page.close();
  const data = Buffer.from(bytes, "base64");
  writeFileSync(join(out, file), data);
  console.log(`${file}  ${Math.round(data.length / 1000)} KB`);
}

const port = await freePort();
const base = `http://127.0.0.1:${port}`;
const demo = spawn(process.env.E2E_PYTHON || "python3", ["scripts/demo.py", "--no-browser", "--port", String(port)], { cwd: root, stdio: ["ignore", "ignore", "inherit"] });
const health = () => fetch(`${base}/health`).then((reply) => reply.json()).catch(() => null);
let browser;
try {
  while (!(await health())) {
    if (demo.exitCode !== null) throw new Error("the demo did not start");
    await wait(500);
  }
  const listsReady = async () => (await health())?.blocklists?.state === "ready";
  for (let tries = 0; tries < 90 && !(await listsReady()); tries += 1) await wait(2000);
  if (!(await listsReady())) console.warn("The block lists could not be downloaded; the pictures will say so.");

  mkdirSync(out, { recursive: true });
  const chromiumPath = process.env.E2E_CHROMIUM_PATH || (existsSync("/opt/pw-browsers/chromium") ? "/opt/pw-browsers/chromium" : undefined);
  browser = await chromium.launch({ executablePath: chromiumPath });
  for (const shot of SHOTS.filter(({ name }) => !only.length || only.includes(name))) {
    for (const [language, theme] of shot.looks) {
      const context = await browser.newContext({
        viewport: shot.view, deviceScaleFactor: 2, colorScheme: theme, reducedMotion: "reduce",
        locale: language === "es" ? "es-US" : "en-US", timezoneId: "America/Los_Angeles", hasTouch: shot.view === PHONE,
      });
      await context.addInitScript(([lang, look]) => {
        localStorage.setItem("homeradar-language", lang);
        localStorage.setItem("homeradar-theme", look);
      }, [language, theme]);
      const page = await context.newPage();
      await page.goto(base);
      await page.getByRole("navigation").first().waitFor();
      await openPage(page, shot.nav);
      await wait(1200);
      await shot.act?.(page);
      await wait(900);
      await page.locator(".demo-band").waitFor();
      await save(context, await page.screenshot(), `${shot.name}-${language}-${theme}.webp`);
      await context.close();
    }
  }
} finally {
  await browser?.close();
  demo.kill("SIGTERM");
}
