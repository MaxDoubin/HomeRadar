// What this browser remembers for the "What moved, and 3 things to check" card on Home:
// whether Home Radar was used here before an update, and which tasks are finished. It is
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

// Called when this browser turns out to have used an older version (components/WhatsNew.jsx).
export const markUpdated = (version) => write(UPDATED_KEY, version);
export const wasUpdated = () => read(UPDATED_KEY) !== null;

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
