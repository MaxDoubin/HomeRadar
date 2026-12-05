// Translates text the backend sends in English (alert titles and descriptions,
// timeline items, protection and internet-health headlines) for the current
// interface language. Fixed sentences and patterns live in
// src/i18n/<lang>/backend-text.js. Anything unknown is returned unchanged, so a
// new backend sentence simply stays in English until someone translates it.
import { getLanguage, t } from "./i18n";
import { patterns as es } from "../i18n/es/backend-text";

const PATTERNS = { es };

function translateWhole(text, patterns, depth) {
  const exact = t(text);
  if (exact !== text) return exact;
  if (depth > 3) return text;
  for (const [regex, render] of patterns) {
    const match = regex.exec(text);
    if (match) return render(match, (piece) => translateWhole(piece, patterns, depth + 1));
  }
  return text;
}

export function translateBackend(text) {
  if (typeof text !== "string" || !text) return text;
  const patterns = PATTERNS[getLanguage()];
  if (!patterns) return text;
  const whole = translateWhole(text, patterns, 0);
  if (whole !== text) return whole;
  // Descriptions are often several known sentences glued together (plus the odd
  // free-form note): translate the sentences we know and keep the rest as is.
  const sentences = text.split(/(?<=[.!?])\s+/);
  if (sentences.length < 2) return text;
  return sentences.map((sentence) => translateWhole(sentence, patterns, 0)).join(" ");
}
