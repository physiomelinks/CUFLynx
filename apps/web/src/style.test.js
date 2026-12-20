// A native <select>'s popup draws its options with their own colours, so the
// global stylesheet sets both for each theme; otherwise dark mode's light text
// lands on the browser's white popup and the options look blank.
import { describe, it, expect } from 'vitest'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const SRC = path.dirname(fileURLToPath(import.meta.url))
const css = fs.readFileSync(path.join(SRC, 'style.css'), 'utf8')

function rule(selector) {
  const m = css.match(new RegExp(`(?:^|\\n)${selector.replace('.', '\\.')}\\s*\\{([^}]*)\\}`))
  return m && Object.fromEntries(
    m[1].split(';').map((d) => d.split(':').map((x) => x.trim())).filter(([k]) => k),
  )
}

function vueFiles(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const full = path.join(dir, e.name)
    if (e.isDirectory()) return e.name === 'node_modules' ? [] : vueFiles(full)
    return e.name.endsWith('.vue') ? [full] : []
  })
}

describe('native select options', () => {
  it('have their own background and text colour in each theme', () => {
    const light = rule('option')
    const dark = rule('html.cellml-dark option')
    for (const r of [light, dark]) {
      expect(r?.['background-color']).toBeTruthy()
      expect(r?.color).toBeTruthy()
    }
    expect(dark.color).not.toBe(dark['background-color'])
    expect(dark['background-color']).not.toBe(light['background-color'])
  })

  it('are not reset to the browser colours by a component', () => {
    const resets = vueFiles(SRC).filter((f) =>
      /option\s*\{[^}]*color:\s*initial/.test(fs.readFileSync(f, 'utf8')))
    expect(resets.map((f) => path.relative(SRC, f))).toEqual([])
  })
})
