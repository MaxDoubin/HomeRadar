// The one place that puts text written by the appliance into the interface language:
// alerts, the timeline, the weekly summary, trust reasons, check results, refusals...
//
// The backend writes English, built from a known set of sentence shapes. Each language
// supplies them in src/i18n/<lang>/backend-*.js, which are ordinary dictionaries:
//   - a fixed sentence is a plain entry;
//   - an entry with {placeholders} matches any sentence of that shape. The placeholder's
//     name says what may stand there and how it is treated (see SLOTS);
//   - `patterns` (backend-patterns.js) cover the few cases that need code.
//
// A description is usually several sentences glued together, so what isn't known as a
// whole is translated sentence by sentence. Three promises, each with tests:
//   - text nobody has translated comes back exactly as it was sent;
//   - a name the family or the device chose is never translated. Only the backend knows
//     which names it made up itself ("Nintendo game console"), so it sends the device
//     beside the sentence, and the caller passes it on: translateBackend(text, device);
//   - a sentence with one unknown part stays whole rather than half and half.
// tests/test_backend_copy.py fails when the backend gains a sentence with no entry here.
import { describedAs, deviceTypeLabel, isNameOf } from "../insights";
import { getLanguage, t } from "./i18n";

const MAX_DEPTH = 4;
// Far longer than anything the backend writes; keeps odd input from costing time.
const MAX_LENGTH = 4000;

// A sentence ends at . ! or ? (optionally inside a closing bracket) when the next
// one starts with a capital, a digit, a quote or a bracket. "vs. about" is not a break.
const SENTENCE_BREAK = /(?<=[.!?]\)?)\s+(?=[A-Z0-9("“])/;

// What the backend calls a device, person or place it has no name for.
const STAND_INS = new Set([
  "A device", "A device on your network", "a device on your network", "Unknown device", "Unrecognized device",
  "this appliance's IP address", "one device", "everyone at home",
]);

const upperFirst = (text) => text.charAt(0).toUpperCase() + text.slice(1);
// "NAS" and "TV" keep their capitals.
const lowerFirst = (text) => (/^[A-ZÁÉÍÓÚÑ][a-záéíóúñ]/.test(text) ? text.charAt(0).toLowerCase() + text.slice(1) : text);
const escapeRegex = (text) => String(text).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

const NUMBER = "-?[\\d,.]+?";
const ANYTHING = "[\\s\\S]+?";
// How each {placeholder} is matched and shown. One that isn't listed takes anything
// and is copied as it is (an address, a website, a person's name).
const SLOTS = {
  ...Object.fromEntries([
    "count", "total", "covered", "open", "opened", "enabled", "percent", "score", "before", "after", "limit",
    "amount", "usual", "ratio", "port", "internal", "code", "status", "id", "min", "max", "more",
  ].map((name) => [name, { match: NUMBER }])),
  // This computer's address before and after it changed; never the sentences that follow.
  old: { match: "\\S+?" },
  new: { match: "\\S+?" },
  who: { show: (value, h, opens) => h.called(value, opens) },
  address: { show: (value, h, opens) => h.called(value, opens) },
  // "Den TV, Espressif smart device ×2"
  list: { show: (value, h) => value.split(", ").map((item) => { const times = / ×\d+$/.exec(item)?.[0] || ""; return h.name(item.slice(0, item.length - times.length)) + times; }).join(", ") },
  // A kind of website ("Social media"), in the words of the "What to block" list.
  category: { show: (value) => t(value) },
  title: { show: (value, h) => h.tr(value) },
  message: { show: (value, h) => h.tr(value) },
  // One kind of device, never the "(80% sure)" or the sentences that may follow it.
  a_type: { match: "an? [^.()]+?", show: (value, h) => lowerFirst(h.type(value.replace(/^an? /, ""))) },
};

function compile(template) {
  const slots = [];
  const parts = template.split(/\{(\w+)\}/);
  const source = parts.map((part, index) => {
    if (index % 2 === 0) return escapeRegex(part);
    const seen = slots.indexOf(part);
    if (seen !== -1) return `\\${seen + 1}`; // the same value again
    slots.push(part);
    return `(${SLOTS[part]?.match || ANYTHING})`;
  }).join("");
  return {
    template, slots, regex: new RegExp(`^${source}$`), anchored: parts[0] !== "",
    literal: parts.reduce((sum, part, index) => sum + (index % 2 ? 0 : part.length), 0),
  };
}

// The most telling shape is tried first: "Simulated: Tablet was blocked" is a simulated
// something, not a device called "Simulated: Tablet".
const mostSpecificFirst = (a, b) => (b.anchored - a.anchored) || (b.literal - a.literal);

const LANGUAGES = {};
for (const [path, mod] of Object.entries(import.meta.glob("../i18n/*/backend-*.js", { eager: true }))) {
  const code = path.split("/").at(-2);
  const language = (LANGUAGES[code] ??= { templates: [], patterns: [], withArticle: (preposition, words) => `${preposition} ${words}` });
  language.templates.push(...Object.keys(mod.default).filter((key) => /\{\w+\}/.test(key)).map(compile));
  language.patterns.push(...(mod.patterns || []));
  if (mod.withArticle) language.withArticle = mod.withArticle;
}
Object.values(LANGUAGES).forEach((language) => language.templates.sort(mostSpecificFirst));

// `language` carries `about` from here on: the devices the text may name.
function helpers(language, depth) {
  const tr = (piece) => translate(piece, language, depth + 1);
  const h = {
    // A nested piece of backend text (an alert title inside a timeline entry).
    tr,
    // Every piece translated, or null if any is not recognised, so a pattern can give up.
    all: (pieces) => { const out = pieces.map((piece) => translateWhole(piece, language, depth + 1)); return out.every((value, index) => value !== pieces[index]) ? out : null; },
    name: (piece) => {
      if (STAND_INS.has(piece)) return t(piece);
      // When one device was given the very words that describe another, they stay a name.
      if (language.about.some((device) => isNameOf(device, piece))) return piece;
      return language.about.map((device) => describedAs(device, piece)).find(Boolean) || piece;
    },
    // The same, with the capital it needs where it stands: "Se bloqueó: un dispositivo".
    called: (piece, opens) => { const out = h.name(piece); return out === piece ? piece : (opens ? upperFirst : lowerFirst)(out); },
    // "smart TV" / "iot device" -> the device type as shown elsewhere in the app.
    type: (words) => deviceTypeLabel(String(words).trim().toLowerCase().replace(/\s+/g, "_")),
    // "9:05 PM" -> "9:05 p.m.", as lib/clock.js writes it.
    clock: (text) => text.replace(/\b([AP]M)\b/g, (suffix) => t(suffix)),
    upperFirst,
    lowerFirst,
  };
  return h;
}

function fromPatterns(text, patterns, h) {
  for (const [regex, render] of patterns) {
    const match = regex.exec(text);
    const out = match && render(match, h);
    if (typeof out === "string") return out;
  }
  return null;
}

function fromTemplates(text, language, h) {
  for (const { template, slots, regex } of language.templates) {
    const match = regex.exec(text);
    if (!match) continue;
    let sentence = t(template);
    const shown = {};
    slots.forEach((slot, index) => {
      const value = match[index + 1];
      shown[slot] = SLOTS[slot]?.show?.(value, h, sentence.startsWith(`{${slot}}`)) ?? value;
      if (slot !== "who" || shown.who === value) return;
      // "de {who}" with a description of ours: "del dispositivo Nintendo".
      sentence = sentence.replace(/(?<=\s)(de|a|en|para|hacia) \{who\}/, (_, preposition) => {
        shown.who = language.withArticle(preposition, shown.who);
        return "{who}";
      });
    });
    return t(sentence, shown);
  }
  return null;
}

function translateWhole(text, language, depth) {
  const exact = t(text);
  if (exact !== text || depth > MAX_DEPTH) return exact;
  const h = helpers(language, depth);
  const matched = fromTemplates(text, language, h) ?? fromPatterns(text, language.patterns, h);
  if (matched !== null) return matched;
  // "Telnet management exposed." is the title "Telnet management exposed" plus a full stop.
  if (text.endsWith(".") && !text.endsWith("..")) {
    const bare = translateWhole(text.slice(0, -1), language, depth + 1);
    if (bare !== text.slice(0, -1)) return `${bare}.`;
  }
  // "First finding; Second finding": translated only when every part is known.
  if (text.includes("; ")) {
    const parts = h.all(text.split("; "));
    if (parts) return parts.join("; ");
  }
  return text;
}

function translate(text, language, depth) {
  const whole = translateWhole(text, language, depth);
  if (whole !== text) return whole;
  const sentences = text.split(SENTENCE_BREAK);
  return sentences.length < 2 ? text : sentences.map((sentence) => translateWhole(sentence, language, depth)).join(" ");
}

// `about`: the device the text is about, or several, as the backend sends them with it.
export function translateBackend(text, about) {
  const language = LANGUAGES[getLanguage()];
  if (!language || typeof text !== "string" || !text || text.length > MAX_LENGTH) return text;
  return translate(text, { ...language, about: [about].flat().filter(Boolean) }, 0);
}

// For text that arrives with values the caller already knows baked in ("Enter
// 192.168.1.50 as the Preferred DNS and save."). If translateBackend() has no entry,
// each known value is swapped back to its {placeholder}, which also finds entries
// kept in the other dictionaries. Text with no entry at all is returned as it was sent.
// `say` is t() unless the text has to appear in another language than the dashboard,
// as on the rescue card; then only this swap is used.
export function tServer(text, vars, say = t) {
  const known = say === t ? translateBackend(text) : text;
  if (known !== text || typeof text !== "string") return known;
  if (!vars) return say(text);
  let key = text;
  const used = {};
  for (const [name, value] of Object.entries(vars)) {
    if (value === null || value === undefined || value === "") continue;
    // Whole values only: 1 must not match inside 12, nor 192.168.1.5 inside 192.168.1.50.
    const next = key.replace(new RegExp(`(?<![\\w.])${escapeRegex(value)}(?![\\w]|\\.\\w)`, "g"), `{${name}}`);
    // A value can itself be words of ours ("this appliance's IP address").
    if (next !== key) used[name] = STAND_INS.has(value) ? say(value) : value;
    key = next;
  }
  return say(key, used);
}
