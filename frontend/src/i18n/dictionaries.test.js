// Guards the Spanish dictionaries in ./es/*.js. They are merged alphabetically
// (last file wins), so a key translated two different ways in two files means
// one wording silently disappears. This test keeps them consistent, and checks
// that every string the code asks for actually has a translation.
import { describe, it, expect } from 'vitest'

const modules = import.meta.glob('./es/*.js', { eager: true })
const sources = import.meta.glob('./es/*.js', { eager: true, query: '?raw', import: 'default' })
const files = Object.keys(modules)
  .sort()
  .map((path) => ({ name: path.replace('./es/', ''), dict: modules[path].default, source: sources[path] }))
const merged = Object.assign({}, ...files.map((file) => file.dict))

// App code (not tests, not the dictionaries themselves).
const code = Object.entries(import.meta.glob('../**/*.{js,jsx}', { eager: true, query: '?raw', import: 'default' }))
  .filter(([path]) => !/\.test\.jsx?$/.test(path) && !path.includes('/i18n/'))
  .map(([path, source]) => ({ name: path.replace(/^(?:\.\.\/)+/, ''), source: source.replace(/^\s*\/\/.*$/gm, '') }))

// {Type} is {type} with a capital, for a word that opens the Spanish phrase.
const placeholders = (text) => (String(text).match(/\{[^{}]*\}/g) || []).map((name) => name.toLowerCase()).sort()
// "device|blocked" is the word "blocked" in the "device" context (see tc() in lib/i18n.js).
const CONTEXT = /^([a-z][a-z-]*)\|(.+)$/s
const english = (key) => (CONTEXT.test(key) ? key.match(CONTEXT)[2] : key)
const STRING = `"(?:[^"\\\\\\n]|\\\\.)*"|'(?:[^'\\\\\\n]|\\\\.)*'`
// Turns a source literal into its text. Escapes are read as pairs, so a backslash
// before a quote is never mistaken for the start of another escape.
const asJson = { '"': '\\"', "\\'": "'" }
const unquote = (literal) =>
  JSON.parse(literal.startsWith("'") ? `"${literal.slice(1, -1).replace(/\\[^]|"/g, (part) => asJson[part] ?? part)}"` : literal)
const edge = (text) => [/^\s*/.exec(text)[0], /\s*$/.exec(text)[0]].join('|')

describe('Spanish dictionaries', () => {
  it('finds dictionary files, each exporting a plain object', () => {
    expect(files.length).toBeGreaterThan(0)
    for (const { name, dict } of files) {
      expect(dict && typeof dict === 'object' && !Array.isArray(dict), name).toBe(true)
    }
  })

  it('never translates the same English key two different ways', () => {
    const seen = new Map() // key -> [{ name, value }]
    for (const { name, dict } of files) {
      for (const [key, value] of Object.entries(dict)) {
        if (!seen.has(key)) seen.set(key, [])
        seen.get(key).push({ name, value })
      }
    }
    const conflicts = []
    for (const [key, uses] of seen) {
      if (new Set(uses.map((u) => u.value)).size > 1) {
        conflicts.push(`"${key}":\n` + uses.map((u) => `    ${u.name}: "${u.value}"`).join('\n'))
      }
    }
    expect(conflicts, `\n${conflicts.join('\n')}\n`).toEqual([])
  })

  it('never lists the same key twice in one file', () => {
    // A repeated key in an object literal is legal JavaScript: the later line wins quietly.
    const repeated = []
    for (const { name, source } of files) {
      const seen = new Set()
      // Walk every double-quoted string in order; the ones followed by a colon are keys.
      const dictionary = source.slice(source.indexOf('export default')).split(/^\};/m)[0]
      for (const match of dictionary.replace(/^\s*\/\/.*$/gm, '').matchAll(/("(?:[^"\\\n]|\\.)*")(\s*:)?/g)) {
        if (!match[2]) continue
        const key = unquote(match[1])
        if (seen.has(key)) repeated.push(`${name}: "${key}"`)
        seen.add(key)
      }
      expect(seen.size, `${name}: could not read its keys`).toBe(Object.keys(modules[`./es/${name}`].default).length)
    }
    expect(repeated, `\n${repeated.join('\n')}\n`).toEqual([])
  })

  it('keeps the same {placeholders} in every translation', () => {
    const problems = []
    for (const { name, dict } of files) {
      for (const [key, value] of Object.entries(dict)) {
        const want = placeholders(english(key))
        const got = placeholders(value)
        if (want.join('|') !== got.join('|')) {
          problems.push(`${name}: "${key}" expects [${want}] but "${value}" has [${got}]`)
        }
      }
    }
    expect(problems, `\n${problems.join('\n')}\n`).toEqual([])
  })

  it('has no empty translations', () => {
    const empty = []
    for (const { name, dict } of files) {
      for (const [key, value] of Object.entries(dict)) {
        if (typeof value !== 'string' || value.trim() === '') empty.push(`${name}: "${key}"`)
      }
    }
    expect(empty, `\n${empty.join('\n')}\n`).toEqual([])
  })

  it('writes Wi-Fi one way, and gives the trust score one name', () => {
    const values = files.flatMap(({ name, dict }) => Object.values(dict).map((text) => `${name}: ${text}`))
    // "Panoramic Wifi" is how one internet provider writes the name of its router.
    const wrong = (text) => (text.replaceAll('Panoramic Wifi', '').match(/wi-?fi/gi) || []).some((word) => word !== 'Wi-Fi')
    expect(values.filter(wrong)).toEqual([])
    expect(values.filter((text) => /puntaje de confianza|puntuación de seguridad/i.test(text))).toEqual([])
  })

  it('keeps the spaces around a fragment, so joined sentences do not run together', () => {
    const problems = []
    for (const { name, dict } of files) {
      for (const [key, value] of Object.entries(dict)) {
        if (typeof value === 'string' && edge(english(key)) !== edge(value)) problems.push(`${name}: "${key}" -> "${value}"`)
      }
    }
    expect(problems, `\n${problems.join('\n')}\n`).toEqual([])
  })

  it('has a translation for every string the code passes to t()', () => {
    const missing = []
    for (const { name, source } of code) {
      for (const match of source.matchAll(new RegExp(`\\bt\\(\\s*(${STRING})`, 'g'))) {
        const key = unquote(match[1])
        if (!(key in merged)) missing.push(`${name}: "${key}"`)
      }
    }
    expect([...new Set(missing)], `\nNo Spanish entry for:\n${missing.join('\n')}\n`).toEqual([])
  })

  it('has both wordings for every tc(context, text) call, and no unused context entries', () => {
    const missing = []
    const contexts = new Set()
    for (const { name, source } of code) {
      for (const match of source.matchAll(new RegExp(`\\btc\\(\\s*(${STRING})\\s*,\\s*(${STRING})?`, 'g'))) {
        const context = unquote(match[1])
        contexts.add(context)
        if (!match[2]) continue // tc("glossary", variable): checked by the context name only
        const text = unquote(match[2])
        if (!(`${context}|${text}` in merged)) missing.push(`${name}: "${context}|${text}"`)
      }
    }
    expect(missing, `\nNo Spanish entry for:\n${missing.join('\n')}\n`).toEqual([])
    const unused = Object.keys(merged).filter((key) => CONTEXT.test(key) && !contexts.has(key.match(CONTEXT)[1]))
    expect(unused, `\nNo tc() call uses the context of:\n${unused.join('\n')}\n`).toEqual([])
  })

  it('keeps each sentence the appliance writes in one place', () => {
    // backend-*.js holds what the backend writes; anything also listed elsewhere is a leftover copy.
    const owners = new Map()
    for (const { name, dict } of files) for (const key of Object.keys(dict)) owners.set(key, [...(owners.get(key) || []), name])
    const copies = [...owners].filter(([, names]) => names.length > 1 && names.some((name) => name.startsWith('backend-')))
    expect(copies.map(([key, names]) => `"${key}": ${names.join(', ')}`)).toEqual([])
  })
})
