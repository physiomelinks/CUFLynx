import { describe, expect, it } from 'vitest'
import { notesTitle, stepValueNotes } from './workflowOverwrites'

describe('stepValueNotes', () => {
  it('says which later steps replace a value a step gives', () => {
    const plan = { steps: [
      { id: 'hand', overwritten_by: [{ name: 'p_mod__A', label: 'A/p', by: ['fit_a', 'refit'] }] },
      { id: 'fit_a', overwritten_by: [] },
    ] }
    expect(stepValueNotes(plan)).toEqual({
      hand: { replaced: ['A/p: replaced by fit_a, then refit'], differs: [] },
    })
  })

  it('puts a value difference on both steps, a calibrated value in words', () => {
    const plan = { steps: [{ id: 'fit_a' }, { id: 'rest' }], value_differences: [{
      name: 'p_mod__A', label: 'A/p',
      steps: [{ step: 'fit_a', value: null }, { step: 'rest', value: 1 }] }] }
    expect(stepValueNotes(plan)).toEqual({
      fit_a: { replaced: [], differs: ['A/p: calibrated here, but rest (after it) runs with 1'] },
      rest: { replaced: [], differs: ['A/p: 1 here, but calibrated in fit_a (before it)'] },
    })
  })

  it('says nothing for a plan from a libcuflynx without overwrites, or none', () => {
    expect(stepValueNotes({ steps: [{ id: 'a' }] })).toEqual({})
    expect(stepValueNotes(null)).toEqual({})
  })

  it('titles a badge with a heading and one line per parameter', () => {
    expect(notesTitle('Replaced later:', ['A/p: replaced by b'])).toBe('Replaced later:\n  A/p: replaced by b')
  })
})
