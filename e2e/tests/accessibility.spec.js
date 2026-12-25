import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";

// Runs axe-core on every page, panel and dialog of the dashboard in both themes, on the
// setup wizard and on the wall display, and checks the basics around them: one h1 and an
// own title per page, the page language, no sideways scrolling at 320px, and the keyboard.
//
// This file sorts before smoke.spec.js, whose first test needs the untouched first-run
// wizard. So nothing here finishes setup: the wizard test stops before the last button, and
// the other tests answer the browser's "is setup complete?" themselves.

const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");

// Every entry of the menu, and the tabs of a page beside its first one: [English, Spanish, tab in English, tab in Spanish].
const PAGES = [
  ["Home", "Inicio"],
  ["Family", "Familia"],
  ["Devices", "Dispositivos"],
  ["Devices", "Dispositivos", "Live map", "Mapa en vivo"],
  ["Alerts", "Alertas"],
  ["Protection", "Protección"],
  ["Protection", "Protección", "Privacy", "Privacidad"],
  ["What happened", "Qué pasó"],
  ["What happened", "Qué pasó", "Website lookups", "Consultas de sitios web"],
  ["Internet health", "Salud del internet"],
  ["Settings", "Configuración"],
];
const placeName = ([en, es, tab, tabEs], language = "en") => (language === "es" ? tabEs || es : tab || en);

test.use({ contextOptions: { reducedMotion: "reduce" } });

async function open(page, { theme = "light", language = "en", setUp = true, notesSeen = "" } = {}) {
  await page.addInitScript(([chosenTheme, chosenLanguage, notes]) => {
    window.localStorage.setItem("homeradar-theme", chosenTheme);
    window.localStorage.setItem("homeradar-language", chosenLanguage);
    if (notes) window.localStorage.setItem("homeradar-whats-new", notes);
  }, [theme, language, notesSeen]);
  if (setUp) {
    await page.route("**/setup", (route) => (route.request().method() === "GET" && new URL(route.request().url()).pathname === "/setup"
      ? route.fulfill({ json: { complete: true } })
      : route.continue()));
  }
  await page.goto("/");
}

// Asks the appliance itself, as the dashboard would, to prepare or tidy up what a test needs.
async function appliance(page, method, path, data) {
  const { token } = await (await page.request.get("/pair/local-token", { headers: { "X-HomeRadar-Local": "1" } })).json();
  const reply = await page.request.fetch(path, { method, headers: { "X-HomeRadar-Token": token }, ...(data ? { data } : {}) });
  expect(reply.ok(), `${method} ${path}`).toBeTruthy();
  return reply.json().catch(() => null);
}

// A browser whose live connection never works, like one behind a proxy without WebSockets.
const withoutLiveConnection = (page) => page.addInitScript(() => {
  window.WebSocket = class {
    constructor() { setTimeout(() => { this.onerror?.({}); this.onclose?.({}); }, 20); }
    close() {}
  };
});

const menu = (page) => page.getByRole("navigation").first();

async function goTo(page, name, language = "en") {
  const place = PAGES.find((item) => placeName(item) === name);
  const spanish = language === "es";
  const named = new RegExp(`^${place[spanish ? 1 : 0]}`);
  const direct = menu(page).getByRole("button", { name: named });
  if (await direct.isVisible()) await direct.click();
  else {
    await menu(page).locator("button[aria-haspopup]").click();
    await page.getByRole("dialog").getByRole("button", { name: named }).click();
  }
  if (place[2]) await page.getByRole("tab", { name: place[spanish ? 3 : 2] }).click();
  await expect(page).toHaveTitle(`${placeName(place, language)} · Home Radar`);
  await settle(page);
}

// Opens the closed line with this heading, such as "This week and in total" on Home.
async function openLine(page, name) {
  const line = page.locator("details").filter({ has: page.getByRole("heading", { name, exact: true }) }).first();
  if (await line.getAttribute("open") === null) await line.locator("summary").first().click();
  await settle(page);
}

// The questions each page has not had an answer to yet. ("networkidle" is no help here: once
// a page has been idle it stays so, whatever a panel opened later asks for.)
const unanswered = new WeakMap();
test.beforeEach(({ page }) => {
  const asking = new Set();
  unanswered.set(page, asking);
  page.on("request", (request) => asking.add(request));
  for (const event of ["requestfinished", "requestfailed"]) page.on(event, (request) => asking.delete(request));
  page.on("framenavigated", (frame) => { if (frame === page.mainFrame()) asking.clear(); });
});

// Waits until the page has stopped asking the appliance for things and drawn the answers.
async function settle(page) {
  const asking = unanswered.get(page);
  let quiet = 0;
  await expect.poll(() => { quiet = asking.size ? 0 : quiet + 1; return quiet; }, { intervals: [60], timeout: 20_000, message: "the page is still loading" }).toBeGreaterThan(4);
  await expect(page.locator("[aria-busy='true']")).toHaveCount(0);
  await page.waitForTimeout(250);
}

async function problems(page) {
  await page.evaluate(axeSource);
  return page.evaluate(async () => {
    const result = await window.axe.run(document, {
      resultTypes: ["violations"],
      // Off by default in axe: the words on a control must be part of its name.
      rules: { "label-content-name-mismatch": { enabled: true } },
    });
    return result.violations.flatMap((rule) => rule.nodes.map((node) => `${rule.id}: ${node.target.join(" ")} (${node.failureSummary.split("\n").slice(1).join(" ").trim()})`));
  });
}

test.beforeAll(async ({ playwright }, info) => {
  // Something to look at: people, devices, bedtimes and one alert of every kind.
  const api = await playwright.request.newContext({ baseURL: info.project.use.baseURL });
  const { token } = await (await api.get("/pair/local-token", { headers: { "X-HomeRadar-Local": "1" } })).json();
  const headers = { "X-HomeRadar-Token": token };
  expect((await api.post("/demo/household-activity", { headers, data: {} })).ok()).toBeTruthy();
  for (const kind of ["new_device", "malicious_dns", "deauth"]) {
    expect((await api.post("/demo/simulate-attack", { headers, data: { kind } })).ok()).toBeTruthy();
  }
  await api.dispose();
});

for (const theme of ["light", "dark"]) {
  test(`every step of the setup wizard passes axe (${theme})`, async ({ page }) => {
    await open(page, { theme, setUp: false });
    test.skip(!(await page.getByRole("dialog").isVisible().catch(() => false)) && (await (await page.request.get("/setup")).json()).complete, "setup is already done on this server");
    const heading = page.getByRole("dialog").getByRole("heading", { level: 1 });
    for (let step = 1; step <= 3; step += 1) {
      await expect(page.getByText(`Step ${step} of 3`)).toBeVisible();
      await expect(heading).toBeFocused();
      expect.soft(await problems(page), `step ${step}`).toEqual([]);
      if (step < 3) await page.getByRole("button", { name: "Continue" }).click();
    }
    await expect(page).toHaveTitle("Setup · Home Radar");
    // Choosing a language in the wizard renames the wizard, not the page behind it.
    await page.getByRole("button", { name: "Back" }).click();
    await page.getByRole("button", { name: "Back" }).click();
    await page.locator("#setup-language-picker").selectOption("es");
    await expect(page).toHaveTitle("Configuración inicial · Home Radar");
  });

  test(`every page passes axe (${theme})`, async ({ page }) => {
    test.setTimeout(180_000);
    await open(page, { theme });
    for (const place of PAGES) {
      const name = placeName(place);
      await goTo(page, name);
      if (name === "Home") await openLine(page, "This week and in total");
      if (name === "Settings") await openLine(page, "Advanced");
      expect.soft(await problems(page), name).toEqual([]);
      expect.soft(await page.getByRole("heading", { level: 1 }).count(), `${name}: one h1`).toBe(1);
      expect.soft(await page.getByRole("main").count(), `${name}: one main`).toBe(1);
    }
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.locator("meta[name='description']")).toHaveAttribute("content", /\S{3,}/);
  });

  test(`the device panel, report card and help pass axe (${theme})`, async ({ page }) => {
    test.setTimeout(90_000);
    await open(page, { theme });
    await goTo(page, "Devices");
    await page.getByRole("button", { name: /Kids' tablet/ }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("heading", { name: "Kids' tablet" })).toBeVisible();
    await settle(page);
    await expect(dialog.getByRole("combobox", { name: "Adult content" })).toHaveCount(1);
    // axe takes words further down than the page behind the panel for off screen, so show it whole.
    const size = page.viewportSize();
    await page.setViewportSize({ ...size, height: 5000 });
    expect(await dialog.evaluate((el) => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(0);
    expect.soft(await problems(page), "device panel").toEqual([]);
    await page.setViewportSize(size);
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);

    await page.getByRole("button", { name: "Report card" }).click();
    await expect(page).toHaveTitle("Report card · Home Radar");
    await settle(page);
    expect.soft(await problems(page), "report card").toEqual([]);
    await page.keyboard.press("Escape");
    await expect(page).toHaveTitle("Devices · Home Radar");

    await page.getByRole("button", { name: /Keyboard shortcuts/ }).click();
    await expect(dialog).toBeVisible();
    expect.soft(await problems(page), "keyboard shortcuts").toEqual([]);
  });
}

test("the What's new dialog passes axe in both themes", async ({ page }) => {
  await open(page, { notesSeen: "1.0" }); // a browser that saw an older version's notes
  await expect(page.getByRole("dialog").getByRole("heading", { level: 2 })).toBeVisible();
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => document.documentElement.setAttribute("data-theme", value), theme);
    await page.waitForTimeout(250);
    expect.soft(await problems(page), theme).toEqual([]);
  }
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("in Spanish on a 320px phone every page passes axe and fits the screen", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 320, height: 640 });
  await open(page, { theme: "dark", language: "es" });
  await expect(page.locator("html")).toHaveAttribute("lang", "es");
  for (const place of PAGES) {
    const name = placeName(place, "es");
    await goTo(page, placeName(place), "es");
    if (name === "Inicio") await openLine(page, "Esta semana y en total");
    if (name === "Configuración") await openLine(page, "Avanzado");
    expect.soft(await problems(page), name).toEqual([]);
    const spill = await page.evaluate(() => document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth);
    expect.soft(spill, `${name} scrolls sideways`).toBeLessThanOrEqual(1);
    expect.soft(await brokenWords(page), `${name}: words cut in two`).toEqual([]);
  }
});

// Short labels and headings whose words are split in the middle for lack of room.
const brokenWords = (page) => page.evaluate(() => {
  const found = [];
  for (const el of document.querySelectorAll("main :is(h1, h2, h3, h4, dt, b, strong, button, .chip, .status)")) {
    const text = [...el.childNodes].filter((node) => node.nodeType === Node.TEXT_NODE);
    for (const node of text) for (const { 0: word, index } of node.data.matchAll(/\p{L}{4,}/gu)) {
      const range = document.createRange();
      range.setStart(node, index);
      range.setEnd(node, index + word.length);
      if (new Set([...range.getClientRects()].map((box) => Math.round(box.top))).size > 1) found.push(`${word} in "${el.textContent.slice(0, 40)}"`);
    }
  }
  return found;
});

test("a paused person's name stays readable", async ({ page }) => {
  test.setTimeout(120_000);
  const people = [];
  for (const [name, duration] of [["Alexander", "tomorrow"], ["Grandma Rosa", "until_resumed"], ["María Guadalupe Hernández-Villanueva Paz", "tomorrow"]]) {
    const { id } = await appliance(page, "POST", "/people", { name, role: "kid" });
    people.push(id);
    await appliance(page, "POST", `/people/${id}/pause`, { duration });
  }
  try {
    for (const language of ["en", "es"]) {
      await open(page, { language });
      for (const width of [1920, 1366, 1100, 820, 390, 320]) {
        await page.setViewportSize({ width, height: 850 });
        await goTo(page, "Family", language);
        const lines = await page.locator(".family-card.paused h2").evaluateAll((names) => names.map((el) => [el.textContent, Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight))]));
        expect(lines.length).toBeGreaterThanOrEqual(3);
        for (const [name, count] of lines) expect.soft(count, `${name}, ${language} ${width}px`).toBeLessThanOrEqual(name.length > 20 ? 3 : 1);
      }
    }
  } finally {
    for (const id of people) await appliance(page, "DELETE", `/people/${id}`);
  }
});

test("a very long name and the person form fit a 320px phone", async ({ page }) => {
  const devices = await appliance(page, "GET", "/devices");
  const loose = devices.find((device) => !device.person_id && device.device_type !== "router");
  const { id } = await appliance(page, "POST", "/people", { name: "María Guadalupe Hernández-Villanueva Paz", role: "adult" });
  try {
    await appliance(page, "PUT", `/people/${id}/devices`, { device_ids: [loose.id] });
    for (const [width, language] of [[320, "es"], [360, "en"]]) {
      await page.setViewportSize({ width, height: 640 });
      await open(page, { language });
      await goTo(page, "Devices", language);
      await expect(page.locator(".owner-chip", { hasText: "María Guadalupe" })).toBeVisible();
      const spill = () => page.evaluate(() => document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth);
      expect.soft(await spill(), `Devices, ${width}px`).toBeLessThanOrEqual(1);
      await goTo(page, "Family", language);
      await page.locator("[data-edit-person]").first().click();
      const form = page.locator(".family-form");
      const boxes = await form.evaluate((el) => {
        const { right } = el.getBoundingClientRect();
        const edge = right - parseFloat(getComputedStyle(el).paddingRight);
        return [...el.querySelectorAll("input[type=time]")].map((input) => input.getBoundingClientRect()).map((box) => ({ left: box.left, right: box.right, top: box.top, past: Math.round(box.right - edge) }));
      });
      expect(boxes).toHaveLength(4);
      expect.soft(boxes.filter((box) => box.past > 0), `inputs past the form's edge, ${width}px`).toEqual([]);
      expect.soft(boxes.flatMap((a, i) => boxes.slice(i + 1).filter((b) => Math.abs(a.top - b.top) < 5 && b.left - a.right < 6)), `inputs that touch, ${width}px`).toEqual([]);
      expect.soft(await spill(), `person form, ${width}px`).toBeLessThanOrEqual(1);
      expect.soft(await problems(page), "person form").toEqual([]);
    }
  } finally {
    await appliance(page, "DELETE", `/people/${id}`);
  }
});

test("the pretend events on the live map say so, and all fit on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  for (const [language, title] of [["en", /pretend/i], ["es", /simulad/i]]) {
    await open(page, { language });
    await goTo(page, "Live map", language);
    const bar = page.locator(".scenario-bar");
    await expect(bar.getByText(title)).toBeVisible();
    const cut = await bar.getByRole("button").evaluateAll((all) => all.filter((el) => el.getBoundingClientRect().right > window.innerWidth - 8 || el.scrollWidth > el.clientWidth + 1).map((el) => el.textContent));
    expect(cut, language).toEqual([]);
  }
});

test("a page that lost Home Radar says so wherever you have scrolled to", async ({ page }) => {
  test.setTimeout(90_000);
  await withoutLiveConnection(page);
  let away = false;
  await page.route(/\/(dashboard|bedtime|vulnerabilities)$/, (route) => (away ? route.abort() : route.continue()));
  await open(page);
  await expect(page.getByTestId("overview")).toBeVisible();
  const note = page.getByText(/isn't answering right now/);

  // Only the live connection is missing: Home Radar answers, so nothing is wrong to report.
  await page.waitForTimeout(6500);
  await expect(note).toHaveCount(0);
  await goTo(page, "Devices");
  await goTo(page, "Home");
  await openLine(page, "This week and in total");
  await expect(page.getByTestId("bedtime-card").getByText("Kids' tablet")).toBeVisible();
  await expect(page.getByText("We couldn't load the security checks right now.")).toHaveCount(0);

  away = true;
  await expect(note).toBeVisible({ timeout: 30_000 });
  for (const size of [{ width: 1366, height: 850 }, { width: 390, height: 844 }, { width: 320, height: 640 }]) {
    await page.setViewportSize(size);
    await page.evaluate(() => window.scrollTo(0, 900));
    await expect(note).toBeInViewport({ ratio: 0.99 });
    // Below the bar at the top, not under it.
    const hidden = await note.evaluate((el) => {
      const box = el.getBoundingClientRect();
      return ![0.1, 0.5, 0.9].every((part) => el.contains(document.elementFromPoint(box.left + box.width / 2, box.top + box.height * part)));
    });
    expect(hidden, `${size.width}px`).toBe(false);
  }
  away = false;
  await expect(note).toHaveCount(0, { timeout: 30_000 });
});

test("the keyboard keeps its place on a button that was busy", async ({ page }) => {
  let answer;
  await page.route("**/internet-health/check", async (route) => {
    await new Promise((done) => { answer = done; });
    await route.fulfill({ json: await (await page.request.get("/internet-health/status")).json() });
  });
  await open(page);
  await goTo(page, "Internet health");
  await page.getByRole("button", { name: "Check now" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".protection-hero").getByRole("button", { name: "Checking…" })).toBeDisabled();
  await expect.poll(() => typeof answer).toBe("function");
  answer();
  await expect(page.getByText("Checked just now.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Check now" })).toBeFocused();
});

test("controls are at least 44px tall on a phone", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page);
  for (const place of PAGES) {
    const name = placeName(place);
    await goTo(page, name);
    if (name === "Home") await openLine(page, "This week and in total");
    if (name === "Settings") await openLine(page, "Advanced");
    const small = await page.evaluate(() => [...document.querySelectorAll("button, a[href], select, summary, input")].filter((el) => {
      // A link inside a sentence may be as tall as its line; the "?" has a larger invisible tap area.
      if (el.disabled || !el.getClientRects().length || el.matches(".inline-link, .infotip-button, .skip-link")) return false;
      const box = (el.matches("input[type=checkbox], input[type=radio]") && el.closest("label")) || el;
      return box.getBoundingClientRect().height < 43.5;
    }).map((el) => `${el.tagName.toLowerCase()}.${el.className} "${(el.innerText || el.getAttribute("aria-label") || "").slice(0, 30)}" ${Math.round(el.getBoundingClientRect().height)}px`));
    expect.soft(small, name).toEqual([]);
  }
});

// Everything written on the map that is cut off by its edge, or lies on other words or icons.
const mapProblems = (page) => page.evaluate(() => {
  const map = document.querySelector(".live-map").getBoundingClientRect();
  const seen = (selector) => [...document.querySelectorAll(selector)].filter((el) => el.getClientRects().length)
    .map((el) => ({ name: el.textContent.trim(), node: el.closest(".map-node"), box: el.getBoundingClientRect() }));
  const words = seen(".map-node .node-label, .map-node .node-meta");
  const dots = seen(".map-node .node-dot");
  const touch = (a, b, slack) => a.left < b.right - slack && b.left < a.right - slack && a.top < b.bottom - slack && b.top < a.bottom - slack;
  return [
    ...[...words, ...dots].filter(({ box }) => box.top < map.top || box.bottom > map.bottom || box.left < map.left || box.right > map.right).map(({ name }) => `cut off: ${name || "icon"}`),
    ...words.flatMap((a, i) => words.slice(i + 1).filter((b) => a.node !== b.node && touch(a.box, b.box, 1)).map((b) => `${a.name} / ${b.name}`)),
    ...words.flatMap((a) => dots.filter((b) => a.node !== b.node && touch(a.box, b.box, 4)).map((b) => `${a.name} is on the icon of ${b.node.textContent.trim()}`)),
  ];
});

for (const crowded of [false, true]) {
  test(`every name and state on the live map can be read (${crowded ? "13 devices" : "a small home"})`, async ({ page }) => {
    test.setTimeout(120_000);
    if (crowded) {
      await withoutLiveConnection(page); // it would bring the real, shorter list back
      const data = await appliance(page, "GET", "/dashboard");
      const others = data.devices.filter((device) => device.device_type !== "router");
      data.devices = [...data.devices, ...Array.from({ length: 13 - others.length }, (_, i) => ({ ...others[i % others.length], id: 900 + i, is_authorized: i % 3 }))];
      await page.route("**/dashboard", (route) => route.fulfill({ json: data }));
    }
    for (const language of ["en", "es"]) {
      await open(page, { language });
      for (const width of [1920, 1366, 1200, 1100, 1000, 920, 800]) {
        await page.setViewportSize({ width, height: 850 });
        await goTo(page, "Live map", language);
        expect(await page.locator("button.map-node .node-label:visible").count()).toBeGreaterThan(crowded ? 12 : 2);
        expect.soft(await mapProblems(page), `${language}, ${width}px`).toEqual([]);
      }
    }
  });
}

test("with wider text spacing the sidebar still shows every word", async ({ page }) => {
  for (const language of ["en", "es"]) {
    await open(page, { language });
    await expect(menu(page)).toBeVisible();
    // At normal spacing the three themes sit in one row.
    const rows = await page.locator(".sidebar .theme-toggle [role='radio']").evaluateAll((all) => new Set(all.map((el) => Math.round(el.getBoundingClientRect().top))).size);
    expect(rows, `${language}: theme picker rows`).toBe(1);
    // The spacing WCAG 1.4.12 asks a page to survive.
    await page.addStyleTag({ content: "* { line-height: 1.5 !important; letter-spacing: .12em !important; word-spacing: .16em !important }" });
    const cut = await page.evaluate(() => {
      const edge = document.querySelector(".sidebar").getBoundingClientRect().right;
      return [...document.querySelectorAll(".sidebar button, .sidebar select, .sidebar small, .sidebar span")].filter((el) => el.getClientRects().length && el.getBoundingClientRect().right > edge).map((el) => el.textContent.slice(0, 40));
    });
    expect(cut, language).toEqual([]);
  }
});

test("with a high-contrast theme the chosen page and filter stay readable under the pointer", async ({ page }) => {
  await page.emulateMedia({ forcedColors: "active", reducedMotion: "reduce" });
  await open(page);
  await goTo(page, "Devices");
  for (const chosen of [menu(page).getByRole("button", { name: /^Devices/ }), page.locator(".chip[aria-pressed='true']")]) {
    await chosen.hover();
    await page.waitForTimeout(400);
    const [text, background, expectedText, expectedBackground] = await chosen.evaluate((el) => {
      const probe = document.createElement("div");
      probe.style.cssText = "forced-color-adjust: none; color: HighlightText; background: Highlight";
      document.body.append(probe);
      const colours = [el, probe].flatMap((node) => [getComputedStyle(node).color, getComputedStyle(node).backgroundColor]);
      probe.remove();
      return colours;
    });
    expect([text, background]).toEqual([expectedText, expectedBackground]);
  }
});

test("the keyboard reaches the content, opens a device and gets back to it", async ({ page }) => {
  await open(page);
  await goTo(page, "Devices");
  await page.reload();
  await expect(menu(page)).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();

  await goTo(page, "Devices");
  const row = page.getByRole("button", { name: /Kids' tablet/ });
  await row.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  // Tab stays inside the panel.
  for (let i = 0; i < 3; i += 1) await page.keyboard.press("Shift+Tab");
  expect(await page.evaluate(() => Boolean(document.activeElement.closest("[role='dialog']")))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(row).toBeFocused();
});

for (const language of ["en", "es"]) {
  test(`the wall display passes axe (${language})`, async ({ page }) => {
    await page.goto(`/kiosk/status-display.html?lang=${language}#lan=http://192.168.1.50:8000`);
    await expect(page.locator("#protection-card")).toBeVisible();
    expect(await problems(page)).toEqual([]);
  });
}

test("the wall display fits a small screen without scrolling", async ({ page }) => {
  for (const [width, height] of [[1366, 768], [1024, 600], [800, 480]]) {
    await page.setViewportSize({ width, height });
    await page.goto("/kiosk/status-display.html?lang=es#lan=http://192.168.1.50:8000");
    await expect(page.locator("#protection-card")).toBeVisible();
    expect(await page.evaluate(() => document.scrollingElement.scrollHeight), `${width}x${height}`).toBeLessThanOrEqual(height);
  }
});
