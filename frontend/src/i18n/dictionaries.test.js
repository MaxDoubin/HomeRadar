// Guards the Spanish dictionaries in ./es/*.js. They are merged alphabetically
// (last file wins), so a key translated two different ways in two files means
// one wording silently disappears. This test keeps them consistent.
import { describe, it, expect } from 'vitest'

const modules = import.meta.glob('./es/*.js', { eager: true })
const files = Object.keys(modules)
  .sort()
  .map((path) => ({ name: path.replace('./es/', ''), dict: modules[path].default }))

const placeholders = (text) => (String(text).match(/\{[^{}]*\}/g) || []).sort()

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

  it('keeps the same {placeholders} in every translation', () => {
    const problems = []
    for (const { name, dict } of files) {
      for (const [key, value] of Object.entries(dict)) {
        const want = placeholders(key)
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
})
