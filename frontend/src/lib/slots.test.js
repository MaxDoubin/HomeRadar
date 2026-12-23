import { afterEach, describe, expect, it, vi } from "vitest";
import { hasSlot, LIMITS, liveData, loadSlot, plantSlots, SLOTS } from "./slots";
import { setLanguage, t } from "./i18n";

const Part = () => null;
afterEach(() => { plantSlots(); setLanguage("en"); vi.restoreAllMocks(); });

const files = import.meta.glob("../slots/*/*.jsx", { eager: true });
const real = Object.entries(files).filter(([path]) => !path.includes(".test.")).map(([path, file]) => {
  const [slot, name] = path.split("/").slice(-2);
  return { path, slot, slug: name.replace(".jsx", ""), entry: file.default };
});

const ROLES = ["kid", "teen", "adult", "guest"];
const CHOICES = {
  person: ["zone", ["front", "more"]],
  drawer: ["group", ["overview", "activity", "rules", "security", "privacy"]],
  protection: ["card", ["status", "check", "broken", "block", "allowed", "setup"]],
  settings: ["section", ["household", "protection", "always-reachable", "email", "phones", "computer", "presentation"]],
};

// Everything that is wrong with one file, in words. [] means it fits.
function problems({ slot, slug, entry }) {
  const wrong = [];
  if (!SLOTS[slot]) return [`there is no slot called ${slot}`];
  if (!entry) return ["it has no default export"];
  if (entry.id !== slug) wrong.push(`its id is ${entry.id}, not ${slug}`);
  if (typeof entry[SLOTS[slot]] !== "function") wrong.push(`it has no ${SLOTS[slot]} component`);
  const place = slot === "home-notices" ? "priority" : "order";
  if (!["alerts", "agreement-footer"].includes(slot) && typeof entry[place] !== "number") wrong.push("it does not say where it stands");
  if (["home-notices", "check-list"].includes(slot) && typeof entry.live !== "function") wrong.push("it has no live()");
  if (slot === "alerts" && typeof entry.match !== "function") wrong.push("it has no match()");
  const [field, allowed] = CHOICES[slot] || [];
  if (field && !allowed.includes(entry[field])) wrong.push(`its ${field} is ${entry[field]}`);
  if (slot === "person") {
    if (!Array.isArray(entry.roles) || !entry.roles.length || entry.roles.some((role) => !ROLES.includes(role))) wrong.push("its roles are not known");
    if (entry.zone === "more") {
      setLanguage("es");
      if (!entry.title || t(entry.title) === entry.title) wrong.push("its title has no Spanish");
      setLanguage("en");
    }
  }
  return wrong;
}

// Too many files in a place that has a limit.
function crowded(list) {
  const lines = ROLES.map((role) => [role, list.filter(({ slot, entry }) => slot === "person" && entry.zone === "more" && entry.roles.includes(role)).length]);
  return [
    ...lines.filter(([, count]) => count > LIMITS.personMore).map(([role, count]) => `${count} lines under "More for" a ${role}`),
    ...(list.filter(({ slot }) => slot === "home-actions").length > LIMITS.homeActions ? ["too many action buttons on Home"] : []),
  ];
}

describe("the slot files", () => {
  it.each(real.map((file) => [file.path, file]))("%s fits its slot", (_, file) => {
    expect(problems(file)).toEqual([]);
  });

  it("never put more in one place than a family can take in", () => {
    expect(crowded(real)).toEqual([]);
  });

  it("the checks above can fail: a fifth line, a fourth button, a wrong place", () => {
    const line = (id) => ({ slot: "person", slug: id, entry: { id, order: 1, zone: "more", roles: ["teen"], title: "Bedtime", Section: Part } });
    const four = ["a", "b", "c", "d"].map(line);
    expect(crowded(four)).toEqual([]);
    expect(crowded([...four, line("e")])).toEqual(['5 lines under "More for" a teen']);
    const button = (id) => ({ slot: "home-actions", slug: id, entry: { id, order: 1, Button: Part } });
    expect(crowded(["a", "b", "c", "d"].map(button))).toEqual(["too many action buttons on Home"]);
    expect(problems(line("a"))).toEqual([]);
    expect(problems({ slot: "person", slug: "x", entry: { id: "y", zone: "back", roles: ["cat"] } })).toHaveLength(5);
    expect(problems({ slot: "homenotices", slug: "x", entry: { id: "x" } })).toEqual(["there is no slot called homenotices"]);
  });

  it("are only ever loaded by lib/slots.js, so they stay out of the main bundle", () => {
    const code = import.meta.glob(["../**/*.{js,jsx}", "!../**/*.test.{js,jsx}"], { eager: true, query: "?raw", import: "default" });
    const importers = Object.entries(code).filter(([, source]) => /from\s+["'][^"']*\/slots\/[^"']+\/|import\(\s*["'`][^"'`]*\/slots\//.test(source)).map(([path]) => path);
    expect(importers).toEqual([]);
  });
});

describe("loading a slot", () => {
  const entry = (id, more) => ({ id, order: 10, Card: Part, ...more });

  it("knows at once whether anybody put something there", () => {
    plantSlots({ health: [entry("outage-record")] });
    expect(hasSlot("health")).toBe(true);
    expect(hasSlot("history")).toBe(false);
  });

  it("sorts by priority, then order, then name", async () => {
    plantSlots({ health: [entry("late", { order: 30 }), entry("b"), entry("a"), entry("urgent", { priority: 90, order: 99 })] });
    expect((await loadSlot("health")).map((item) => item.id)).toEqual(["urgent", "a", "b", "late"]);
    expect(await loadSlot("history")).toEqual([]);
  });

  it("leaves out a file without the component of its slot", async () => {
    plantSlots({ health: [{ id: "wrong", order: 1, Section: Part }, entry("right")] });
    expect((await loadSlot("health")).map((item) => item.id)).toEqual(["right"]);
  });
});

describe("what an entry has to say", () => {
  it("shows without live(), is quiet without news, and survives a live() that fails", () => {
    expect(liveData({ id: "a" }, {})).toEqual({});
    expect(liveData({ id: "a", live: () => undefined }, {})).toBeNull();
    expect(liveData({ id: "a", live: (features, home) => ({ at: features.x, on: home.status }) }, { x: 1 }, { status: 2 })).toEqual({ at: 1, on: 2 });
    const said = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(liveData({ id: "a", live: (features) => features.missing.deep }, undefined)).toBeNull();
    expect(said).toHaveBeenCalledOnce();
  });
});
