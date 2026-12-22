"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { PAGE_TEXT, pickLanguage } = require("../page-text");

const read = (name) => fs.readFileSync(path.join(__dirname, "..", name), "utf8");
const shape = (value) =>
  value && typeof value === "object"
    ? Object.fromEntries(Object.entries(value).map(([key, inner]) => [key, shape(inner)]))
    : typeof value;

test("both languages say everything", () => {
  assert.deepEqual(shape(PAGE_TEXT.es), shape(PAGE_TEXT.en));
});

test("the page follows the computer's language", () => {
  assert.equal(pickLanguage("es-MX"), "es");
  assert.equal(pickLanguage("ES"), "es");
  assert.equal(pickLanguage("fr-FR"), "en");
  assert.equal(pickLanguage(undefined), "en");
});

test("every marked element has words", () => {
  for (const page of ["loading.html", "error.html"]) {
    for (const [, key] of read(page).matchAll(/data-t(?:-label)?="([^"]+)"/g)) {
      assert.equal(typeof PAGE_TEXT.en[key], "string", `${page}: ${key}`);
    }
  }
});

test("every problem the app reports has a sentence", () => {
  const source = read("main.js") + read("lib.js");
  const problems = new Set([...source.matchAll(/startupError\("([^"]+)"/g), ...source.matchAll(/return "([a-z]+-[a-z]+)";/g)].map((m) => m[1]));
  assert.deepEqual([...problems].sort(), Object.keys(PAGE_TEXT.en.problems).sort());
});

test("everything the app loads is packed into it", () => {
  const packed = JSON.parse(read("package.json")).build.files;
  for (const name of ["main.js", "lib.js", "page-text.js", "loading.html", "error.html"]) {
    assert.ok(packed.includes(name), name);
  }
});
