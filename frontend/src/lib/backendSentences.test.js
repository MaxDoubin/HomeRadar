import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import sentences from "../i18n/backend-sentences.json";
import { patterns, names } from "../i18n/es/backend-patterns";

// Every key asked of the dictionary while the sentences below are translated.
const asked = vi.hoisted(() => new Set());
vi.mock("./i18n", async (load) => {
  const real = await load();
  return { ...real, t: (key, vars) => { asked.add(key); return real.t(key, vars); } };
});

const { setLanguage } = await import("./i18n");
const { translateBackend } = await import("./backendText");

// src/i18n/backend-sentences.json holds a sample of every sentence the backend can show,
// collected by scripts/gen_backend_sentences.py (tests/test_backend_copy.py keeps it current).
// A sentence that fails here needs its Spanish in src/i18n/es/backend-*.js.

const SENTENCE_BREAK = /(?<=[.!?]\)?)\s+(?=[A-Z0-9("“])/;
// Everyday English that neither Spanish, a product name nor the sample names contain.
const ENGLISH = /\b(?:the|and|is|are|was|were|your|you|this|that|with|from|for|to|of|on|at|be|been|isn't|can't|didn't|must|should|has|have|when|which|it|its|by|not|network|device|devices)\b/i;

describe("what the backend writes, in Spanish", () => {
  const untranslated = [];
  const halfEnglish = [];

  beforeAll(() => {
    setLanguage("es");
    for (const text of sentences) {
      const spanish = translateBackend(text);
      // Either the whole text has an entry, or each of its sentences has one.
      const parts = text.split(SENTENCE_BREAK);
      const inParts = parts.map(translateBackend);
      if (spanish === text || (inParts.join(" ") === spanish && inParts.some((part, i) => part === parts[i]))) untranslated.push(text);
      else if (ENGLISH.test(spanish)) halfEnglish.push(`${text} => ${spanish}`);
    }
  });
  afterAll(() => setLanguage("en"));

  it("has a rendering for every sentence", () => {
    expect(sentences.length).toBeGreaterThan(400);
    expect(untranslated).toEqual([]);
  });

  it("leaves no English words inside a translated sentence", () => {
    expect(halfEnglish).toEqual([]);
  });

  it("keeps no entry for a sentence the backend no longer writes", () => {
    const files = import.meta.glob("../i18n/es/backend-*.js", { eager: true });
    const unused = Object.entries(files).flatMap(([path, file]) => (
      Object.keys(file.default).filter((key) => !asked.has(key)).map((key) => `${path.split("/").pop()}: ${key}`)
    ));
    expect(unused).toEqual([]);
    const pieces = [...asked];
    expect(patterns.filter(([regex]) => !pieces.some((piece) => regex.test(piece))).map(([regex]) => regex.source)).toEqual([]);
    const inside = names.map(([regex]) => new RegExp(regex.source.replace(/^\^|\$$/g, "")));
    expect(inside.filter((regex) => !sentences.some((text) => regex.test(text))).map((regex) => regex.source)).toEqual([]);
  });
});
