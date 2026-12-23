"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { PROBLEMS, startupError } = require("../lib");
const { PAGE_TEXT, fillPage, pickLanguage } = require("../page-text");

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

test("every problem the app reports has its words", () => {
  assert.deepEqual(Object.keys(PAGE_TEXT.en.problems).sort(), [...PROBLEMS].sort());
  assert.throws(() => startupError("no-such-problem", "x"), TypeError);
});

// The page as a browser would build it, without a browser: its own script, a tiny document.
function openErrorPage(language, problem) {
  const elements = {};
  const element = (id) => (elements[id] ??= { id, hidden: false, children: [], appendChild(child) { this.children.push(child); return child; } });
  const document = { documentElement: {}, querySelectorAll: () => [], getElementById: element, createElement: () => ({}) };
  const script = read("error.html").split("<script>")[1].split("</script>")[0];
  vm.runInNewContext(script, {
    URLSearchParams, Object, document, fillPage,
    navigator: { language }, window: { location: { search: `?problem=${problem}&details=x&logPath=/x` } },
  });
  return elements;
}

test("each problem offers what can help, and nothing that cannot", () => {
  for (const [language, words] of Object.entries(PAGE_TEXT)) {
    for (const problem of PROBLEMS) {
      const page = openErrorPage(language, problem);
      const reinstall = problem === "missing" || problem === "newer-data";
      assert.equal(page.retry.hidden, reinstall, `${language} ${problem}`);
      assert.equal(page.download.hidden, !reinstall, `${language} ${problem}`);
      const said = [page.message.textContent, ...page.steps.children.map((step) => step.textContent)];
      assert.ok(said.length >= 2 && said.every((line) => line?.length > 20), said.join("|"));
      assert.equal(said.some((line) => line.includes(words.retry)), problem === "crashed" || problem === "disk-full");
    }
  }
});

test("everything the app loads is packed into it", () => {
  const packed = JSON.parse(read("package.json")).build.files;
  for (const name of ["main.js", "lib.js", "page-text.js", "loading.html", "error.html"]) {
    assert.ok(packed.includes(name), name);
  }
});
