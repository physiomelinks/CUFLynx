import { describe, expect, it } from 'vitest'
import { onlyPage } from './onlyPage'

/** The browser's locks, for one name: requests wait in line while a page holds it. */
function fakeLocks() {
  const line = []
  let holder = null
  const next = () => {
    if (holder || !line.length) return
    const { page, held } = line.shift()
    holder = page
    held({})
  }
  return {
    page: (page) => ({
      request: async (name, options, held) => {
        if (typeof options === 'function') { line.push({ page, held: options }); next(); return }
        if (holder) { held(null); return }
        holder = page
        await held({})
      },
    }),
    close: (page) => { if (holder === page) { holder = null; next() } },
    holder: () => holder,
  }
}

describe('onlyPage', () => {
  it('is true for the first page and after a reload, false beside another page', async () => {
    const locks = fakeLocks()
    expect(await onlyPage(locks.page('a'))).toBe(true)
    expect(await onlyPage(locks.page('b'))).toBe(false)
    // the page left takes over, so a third page still finds one open
    locks.close('a')
    expect(locks.holder()).toBe('b')
    expect(await onlyPage(locks.page('c'))).toBe(false)
    locks.close('b')
    locks.close('c')
    expect(await onlyPage(locks.page('d'))).toBe(true)
  })

  it('is true where the browser has no locks, or refuses them', async () => {
    expect(await onlyPage(null)).toBe(true)
    expect(await onlyPage({ request: () => Promise.reject(new Error('refused')) })).toBe(true)
  })
})
