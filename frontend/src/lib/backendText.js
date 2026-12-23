// Translates text the backend writes in English (alert titles and descriptions,
// trust-score reasons, exposure findings, timeline items, protection and
// internet-health headlines) into the interface language.
//
// The backend builds these from a small set of sentence shapes, so each
// language supplies, in src/i18n/<lang>/backend-text.js:
//   - fixed sentences, in its default export (the normal dictionary), and
//   - `patterns` for sentences that carry a name, a number or an address.
// A description is usually several such sentences glued together, so it is
// translated sentence by sentence. Anything not recognised is returned as it
// came: a new backend sentence stays in English until someone translates it,
// and a device name the family chose is never run through the dictionary.
//
// "Espressif smart device" is a name when someone typed it and our own description when
// nobody did, and the words alone don't say which. The appliance sends the device beside
// the sentence, so callers pass it on and the name reads as it does on every other page.
import { deviceName, deviceTypeLabel } from "../insights";
import { getLanguage, t } from "./i18n";
import { names as esNames, patterns as esPatterns } from "../i18n/es/backend-text";

const LANGUAGES = { es: { patterns: esPatterns, names: esNames } };
const MAX_DEPTH = 4;

// A sentence ends at . ! or ? (optionally inside a closing bracket) when the next
// one starts with a capital, a digit, a quote or a bracket. "vs. about" is not a break.
const SENTENCE_BREAK = /(?<=[.!?]\)?)\s+(?=[A-Z0-9("«])/;

const upperFirst = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const lowerFirst = (text) => (/^[A-ZÁÉÍÓÚÑ][a-záéíóúñ]/.test(text) ? text.charAt(0).toLowerCase() + text.slice(1) : text);

const nameOf = (devices, piece) => {
  const device = devices.find((entry) => entry.display_name === piece);
  return device ? deviceName(device) : null;
};

// "Lamp, Espressif smart device": a name may hold a comma itself, so the text is read
// name by known name, longest first.
function nameList(devices, piece) {
  const known = devices.map((entry) => entry.display_name).sort((a, b) => b.length - a.length);
  const out = [];
  for (let rest = piece; rest;) {
    const next = known.find((name) => rest === name || rest.startsWith(`${name}, `));
    if (!next) return piece;
    out.push(nameOf(devices, next));
    rest = rest.slice(next.length + 2);
  }
  return out.join(", ");
}

function helpers(language, depth) {
  const { devices } = language;
  const tr = (piece) => translateWhole(piece, language, depth + 1);
  return {
    // Translate a nested piece of backend text (an alert title inside a timeline item).
    tr,
    // Every piece translated, or null if any is not recognised, so a pattern can give up.
    all: (pieces) => { const out = pieces.map(tr); return out.every((value, index) => value !== pieces[index]) ? out : null; },
    // A device name: as the rest of the app shows that device when it is known, else only
    // the backend's own stand-ins ("A device", "Unknown device", "Phone (private address)")
    // are translated; real names are kept exactly.
    name: (piece) => nameOf(devices, piece) ?? translateFrom(piece, language.names, language, depth + 1) ?? piece,
    names: (piece) => nameList(devices, piece),
    // "smart tv" / "iot_device" -> the device type as shown elsewhere in the app.
    type: (words) => deviceTypeLabel(String(words).trim().toLowerCase().replace(/\s+/g, "_")),
    upperFirst,
    lowerFirst,
  };
}

function translateFrom(text, patterns, language, depth) {
  for (const [regex, render] of patterns) {
    const match = regex.exec(text);
    if (!match) continue;
    const out = render(match, helpers(language, depth));
    if (typeof out === "string") return out;
  }
  return null;
}

function translateWhole(text, language, depth) {
  const exact = t(text);
  if (exact !== text || depth > MAX_DEPTH) return exact;
  const matched = translateFrom(text, language.patterns, language, depth);
  if (matched !== null) return matched;
  // "Telnet management exposed." is the title "Telnet management exposed" plus a full stop.
  if (text.endsWith(".") && !text.endsWith("..")) {
    const bare = translateWhole(text.slice(0, -1), language, depth + 1);
    if (bare !== text.slice(0, -1)) return `${bare}.`;
  }
  // "First finding; Second finding": translated only when every part is known.
  if (text.includes("; ")) {
    const parts = helpers(language, depth).all(text.split("; "));
    if (parts) return parts.join("; ");
  }
  return text;
}

function forDevices(devices) {
  const language = LANGUAGES[getLanguage()];
  return language && { ...language, devices: [devices ?? []].flat().filter((entry) => entry?.display_name) };
}

// One device name out of such a sentence, for text that is matched elsewhere (serverText).
export function translateName(piece, devices) {
  const language = forDevices(devices);
  return language ? helpers(language, 0).name(piece) : piece;
}

// `devices` is the device (or devices) the sentence is about, as the appliance sent them.
export function translateBackend(text, devices) {
  if (typeof text !== "string" || !text) return text;
  const language = forDevices(devices);
  if (!language) return text;
  const whole = translateWhole(text, language, 0);
  if (whole !== text) return whole;
  const sentences = text.split(SENTENCE_BREAK);
  if (sentences.length < 2) return text;
  return sentences.map((sentence) => translateWhole(sentence, language, 0)).join(" ");
}
