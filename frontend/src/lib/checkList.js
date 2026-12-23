// What this browser remembers for the "What moved, and 3 things to check" card on Home:
// which older version it knew before an update, and which tasks are finished. It is
// about what somebody has read, so it stays in the browser and is never sent anywhere.
const UPDATED_KEY = "homeradar-updated";
const DONE_KEY = "homeradar-check-list";

// Private windows can refuse storage. Then the card remembers until the page is closed.
const memory = new Map();
function read(key) {
  try { return window.localStorage.getItem(key) ?? memory.get(key) ?? null; } catch { return memory.get(key) ?? null; }
}
function write(key, value) {
  memory.set(key, value);
  try { window.localStorage.setItem(key, value); } catch { /* memory has it */ }
}

// "2.0" before "2.1" before "2.10". Anything that is no version counts as the oldest.
function isOlder(version, other) {
  const [a, b] = [version, other].map((text) => String(text).split(".").map((part) => parseInt(part, 10) || 0));
  const at = [0, 1, 2].find((index) => (a[index] || 0) !== (b[index] || 0));
  return at !== undefined && (a[at] || 0) < (b[at] || 0);
}

// Called with the version this browser knew when it turns out to be older than the one that
// runs now (components/WhatsNew.jsx); "0" when it did not remember one. The oldest is kept:
// somebody may come back after two updates.
export function markUpdated(from) {
  const known = read(UPDATED_KEY);
  if (known === null || isOlder(from, known)) write(UPDATED_KEY, from);
}
// wasUpdated("2.0"): did this browser know a version before 2.0? A card about something that
// changed in 2.0 asks this way, so it never explains a change to somebody who came later.
export function wasUpdated(since) {
  const from = read(UPDATED_KEY);
  return from !== null && (!since || isOlder(from, since));
}

const today = () => { const now = new Date(); return `${now.getFullYear()}-${now.getMonth() + 1}-${now.getDate()}`; };

function progress() {
  try {
    const saved = JSON.parse(read(DONE_KEY)) || {};
    return { done: Array.isArray(saved.done) ? saved.done : [], day: String(saved.day || "") };
  } catch {
    return { done: [], day: "" };
  }
}

export const isDone = (id) => progress().done.includes(id);
// One task a day: after one was finished the next comes tomorrow.
export const doneForToday = () => progress().day === today();
export const markDone = (...ids) => write(DONE_KEY, JSON.stringify({ done: [...new Set([...progress().done, ...ids])], day: today() }));

// Tests only.
export function forgetCheckList() {
  memory.clear();
  try { [UPDATED_KEY, DONE_KEY].forEach((key) => window.localStorage.removeItem(key)); } catch { /* nothing to forget */ }
}
