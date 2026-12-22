// Takes the pictures in docs/images from the demo household, at twice the normal size.
//
//   cd e2e && npm ci && node scripts/screenshots.mjs            all pictures
//   node scripts/screenshots.mjs home family                    only these
//
// It starts scripts/demo.py itself (E2E_PYTHON chooses the interpreter), waits for the block
// lists, opens each page the way a visitor would, and adds a band above every picture that
// says the data is simulated. SHOTS_OUT writes somewhere other than docs/images.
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
const BAND = {
  en: "Demo household · simulated data",
  es: "Hogar de demostración · datos simulados",
};

const all = [["en", "light"], ["en", "dark"], ["es", "light"], ["es", "dark"]];
const light = [["en", "light"], ["es", "light"]];
const dark = [["en", "dark"], ["es", "dark"]];

const topOf = (selector) => async (page) => {
  const target = page.locator(selector).first();
  if (!(await target.count())) return;
  await target.evaluate((element) => {
    const bar = document.querySelector("header")?.getBoundingClientRect().height || 0;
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
  { name: "privacy-phone", nav: "Privacy", view: PHONE, looks: light },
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

// Puts the band above the picture and saves it as WebP, drawn by the browser itself.
async function save(context, png, file, language, theme) {
  const page = await context.newPage();
  const bytes = await page.evaluate(async ({ source, text, isDark, limit }) => {
    const picture = new Image();
    picture.src = source;
    await picture.decode();
    const band = 72;
    const canvas = document.createElement("canvas");
    canvas.width = picture.naturalWidth;
    canvas.height = picture.naturalHeight + band;
    const draw = canvas.getContext("2d");
    draw.fillStyle = isDark ? "#4a3607" : "#fdf0d0";
    draw.fillRect(0, 0, canvas.width, band);
    draw.fillStyle = isDark ? "#ffe3a3" : "#5c3d00";
    draw.font = "600 30px system-ui, sans-serif";
    draw.textAlign = "center";
    draw.textBaseline = "middle";
    draw.fillText(text, canvas.width / 2, band / 2 + 2);
    draw.drawImage(picture, 0, band);
    for (let quality = 0.92; quality > 0.4; quality -= 0.08) {
      const encoded = canvas.toDataURL("image/webp", quality).split(",")[1];
      if (encoded.length * 0.75 <= limit) return encoded;
    }
    throw new Error("too large even at low quality");
  }, { source: `data:image/png;base64,${png.toString("base64")}`, text: BAND[language], isDark: theme === "dark", limit: MAX_BYTES });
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
      await save(context, await page.screenshot(), `${shot.name}-${language}-${theme}.webp`, language, theme);
      await context.close();
    }
  }
} finally {
  await browser?.close();
  demo.kill("SIGTERM");
}
