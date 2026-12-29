import { describe, expect, it } from 'vitest'
import { coveredSteps, drop, dropGone, keep, keptKey, withEdits } from './keptSettings'

const entry = (over = {}) => ({ workflow: '/w', id: 'kir', draft: false, panel: 'calibration',
  kind: 'calibration', filled: { n: 1 }, now: { n: 33 }, params: null, ...over })

describe('keptSettings', () => {
  it('keeps what changed, and drops what is back to the file\'s', () => {
    const kept = keep({}, entry())
    expect(kept[keptKey('/w', 'kir')].now).toEqual({ n: 33 })
    expect(keep(kept, entry())).toBe(kept)
    expect(keep(kept, entry({ now: { n: 1 } }))).toEqual({})
    expect(drop(kept, 'none')).toBe(kept)
  })

  it('keeps a new step with nothing changed: its kind was chosen', () => {
    expect(Object.keys(keep({}, entry({ id: 'new-1', draft: true, now: { n: 1 } })))).toHaveLength(1)
  })

  it('drops the entries of steps and new steps gone, of the open workflow only', () => {
    let kept = keep({}, entry())
    kept = keep(kept, entry({ id: 'gone' }))
    kept = keep(kept, entry({ id: 'made', draft: true }))
    kept = keep(kept, entry({ id: 'gone', workflow: '/other' }))
    const described = { loaded: true, path: '/w', layout: { drafts: [] },
      workflow: { steps: [{ id: 'kir' }, { id: 'made' }] } }
    expect(Object.keys(dropGone(kept, described)))
      .toEqual([keptKey('/w', 'kir'), keptKey('/other', 'gone')])
    expect(dropGone(kept, { loaded: false })).toBe(kept)
  })

  it('lays only the edits over the settings the file gives now', () => {
    expect(withEdits({ method: 'GA', n: 5, tol: 9 }, { method: 'GA', n: 1, tol: 2 }, { method: 'GA', n: 33, tol: 2 }))
      .toEqual({ method: 'GA', n: 33, tol: 9 })
    // one key of a block; and an option the method chosen no longer has is left alone
    expect(withEdits({ ia_options: { a: 1, b: 7 }, x: 1 }, { ia_options: { a: 1, b: 2 }, x: 1 },
      { ia_options: { a: 4, b: 2 } })).toEqual({ ia_options: { a: 4, b: 7 }, x: 1 })
  })

  it('covers the steps a run may run', () => {
    const steps = [{ id: 'a' }, { id: 'b' }, { id: 'c', result_from: 'a' }, { id: 'd', start_from: 'c' }]
    expect(coveredSteps({ only: 'b' }, steps)).toEqual(['b'])
    expect(coveredSteps({ fromStep: 'c' }, steps)).toEqual(['c', 'd'])
    expect(coveredSteps({ toStep: 'd' }, steps)).toEqual(['a', 'c', 'd'])
    expect(coveredSteps({}, steps)).toEqual(['a', 'b', 'c', 'd'])
  })
})
