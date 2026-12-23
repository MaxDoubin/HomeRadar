import { useEffect, useState } from "react";

// Places on the pages where a feature can put something of its own without editing the page.
// A feature adds one file, src/slots/<slot>/<slug>.jsx, whose default export is one object:
// see slots/README.md. The files are separate chunks that only load with the page that shows
// them, so a new feature never makes the first page heavier. Nothing is ever loaded by a name
// that comes from data: the list below is made when the dashboard is built.
const BUILT_IN = import.meta.glob(["../slots/*/*.jsx", "!../slots/*/*.test.jsx"]);

// Every slot, and the name of the component its files bring. A new slot is one line here
// and one <Slot name="..."> on a page.
export const SLOTS = {
  shell: "Bar", // one line above every page
  "home-notices": "Card",
  "check-list": "Task",
  "home-actions": "Button",
  person: "Section",
  family: "Card",
  drawer: "Section",
  settings: "Card",
  protection: "Section",
  privacy: "Card",
  history: "Card",
  health: "Card",
  alerts: "Extra",
  "agreement-footer": "Card",
};

// How much may appear at once. The pages use these numbers, and slots.test.js counts the files.
export const LIMITS = { homeNotices: 2, homeActions: 3, personMore: 4 };

let files = BUILT_IN;
let ready = new Map(); // slot -> its entries, once loaded
const NONE = [];

const inSlot = (name) => Object.keys(files).filter((path) => path.split("/").at(-2) === name);

// True when at least one file exists for this slot. Known at once, without loading anything.
export const hasSlot = (name) => inSlot(name).length > 0;

const byPlace = (a, b) => (b.priority ?? 0) - (a.priority ?? 0) || (a.order ?? 0) - (b.order ?? 0) || String(a.id).localeCompare(String(b.id));

// The entries of one slot, in the order they are shown. A file that can't be loaded (an open
// page after an update, for example) is left out, and asked for again next time.
export async function loadSlot(name) {
  if (ready.has(name)) return ready.get(name);
  const from = files;
  const found = await Promise.all(inSlot(name).map((path) => from[path]().then((file) => file.default).catch((err) => {
    console.error(`Home Radar: ${path} could not be loaded`, err);
    return null;
  })));
  const entries = found.filter((entry) => entry && typeof entry[SLOTS[name]] === "function").sort(byPlace);
  if (from === files && entries.length === found.length) ready.set(name, entries);
  return entries;
}

// The entries of a slot for a component: [] until they are loaded.
export function useSlot(name) {
  const [entries, setEntries] = useState(() => ready.get(name) || NONE);
  useEffect(() => {
    if (!hasSlot(name)) return undefined;
    let wanted = true;
    loadSlot(name).then((list) => { if (wanted) setEntries(list); });
    return () => { wanted = false; };
  }, [name]);
  return entries;
}

// What an entry has to say right now. Entries without live() always show; one whose live()
// fails is quiet, so a surprise in the data of one feature never takes the page away.
export function liveData(entry, features, home) {
  if (!entry.live) return {};
  try {
    return entry.live(features || {}, home || {}) || null;
  } catch (err) {
    console.error(`Home Radar: ${entry.id} could not read its data`, err);
    return null;
  }
}

// Tests only: use these entries instead of the built-in files, for example
// plantSlots({ person: [entry] }). Without an argument the built-in files are back.
export function plantSlots(planted) {
  ready = new Map();
  files = planted
    ? Object.fromEntries(Object.entries(planted).flatMap(([name, list]) => list.map((entry) => [`../slots/${name}/${entry.id}.jsx`, async () => ({ default: entry })])))
    : BUILT_IN;
}
