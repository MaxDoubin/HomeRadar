import { test, expect } from "@playwright/test";
import { inflateSync } from "node:zlib";

// The rescue card has to fit on one sheet of paper, whatever the paper and the language.
// Runs against the same demo-mode appliance as smoke.spec.js, and its name sorts after that
// one because smoke.spec.js has to meet the first-run wizard.

const nav = (page, name) => page.getByRole("navigation").first().getByRole("button", { name });

async function openProtection(page) {
  await page.addInitScript(() => localStorage.setItem("homeradar-language", "en"));
  await page.goto("/");
  const { complete } = await (await page.request.get("/setup")).json();
  if (!complete) { // this file on its own: get past the first-run wizard
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByRole("button", { name: /Open Home Radar/ }).click();
  }
  await nav(page, "Protection").click();
}

// Counts the pages Chromium wrote: page objects may sit inside compressed object streams.
function pageCount(pdf) {
  const raw = pdf.toString("latin1");
  let text = raw;
  for (const match of raw.matchAll(/stream\r?\n/g)) {
    try {
      text += inflateSync(pdf.subarray(match.index + match[0].length), { finishFlush: 2 }).toString("latin1");
    } catch {
      // Not a compressed stream (a font or an image): no page objects in it.
    }
  }
  return (text.match(/\/Type\s*\/Page(?![a-zA-Z])/g) || []).length;
}

for (const language of ["English", "Español"]) {
  test(`the rescue card prints on one page in ${language}`, async ({ page }) => {
    await page.addInitScript(() => { window.print = () => {}; });
    await openProtection(page);
    await page.getByRole("button", { name: "Open the rescue card" }).first().click();
    const dialog = page.getByRole("dialog", { name: "Rescue card for the fridge" });
    await dialog.getByRole("button", { name: language, exact: true }).click();
    const sheet = page.getByTestId("rescue-print");
    for (const format of ["Letter", "A4"]) {
      await page.emulateMedia({ media: null });
      await dialog.getByRole("button", { name: "Print the card" }).click();
      // The undo steps of the router and of all six kinds of device are on it.
      await expect(sheet.locator("[data-device] ol li")).toHaveCount(12);
      await page.emulateMedia({ media: "print" });
      await expect(sheet).toBeVisible();
      await expect(dialog).toBeHidden();
      // Writing the PDF fires "afterprint", which takes the sheet away again.
      const pdf = await page.pdf({ format, path: test.info().outputPath(`${format}.pdf`) });
      expect(pageCount(pdf), `${language} on ${format}`).toBe(1);
      await expect(sheet).not.toBeAttached();
    }
  });
}
