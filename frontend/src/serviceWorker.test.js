import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";

const source = readFileSync("public/sw.js", "utf8");

// Runs the real service worker with a fake cache and returns what it stored.
async function visit(path, mode = "navigate") {
  const handlers = {};
  const stored = [];
  const cache = { put: (request) => stored.push(new URL(request.url).pathname), addAll: vi.fn() };
  const worker = { addEventListener: (name, fn) => { handlers[name] = fn; }, location: { origin: "http://radar.test" } };
  const run = new Function("self", "caches", "fetch", source);
  run(worker, { open: async () => cache, match: async () => undefined }, async () => ({ ok: true, clone: () => ({}) }));
  let answer;
  handlers.fetch({ request: { method: "GET", mode, url: `http://radar.test${path}` }, respondWith: (p) => { answer = p; } });
  await answer;
  return stored;
}

describe("service worker", () => {
  it("keeps the app itself for offline use", async () => {
    expect(await visit("/")).toEqual(["/"]);
    expect(await visit("/index.html")).toEqual(["/index.html"]);
    expect(await visit("/assets/index-1.js", "no-cors")).toEqual(["/assets/index-1.js"]);
  });

  it("never keeps private data opened in a tab", async () => {
    for (const path of ["/privacy/export", "/dashboard", "/devices", "/backups/x.db"]) {
      expect(await visit(path)).toEqual([]);
      expect(await visit(path, "cors")).toEqual([]);
    }
  });
});
