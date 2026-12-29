import { describe, expect, it } from 'vitest'
import { globalsNotUsed, settingText } from './stepSettings'

const ROWS = [
  { block: null, key: 'solver', value: 'CVODE_myokit', from: 'workflow' },
  { block: null, key: 'dt', value: 0.01, from: 'default' },
  { block: 'solver_info', key: 'rtol', value: 1e-8, from: 'step' },
  { block: 'solver_info', key: 'MaximumStep', value: null, from: 'default' },
  { block: 'optimiser_options', key: 'seed', value: 3, from: 'step' },
]

describe('globalsNotUsed', () => {
  it('names the values the step does not run with, and whose it runs with instead', () => {
    expect(globalsNotUsed('c', ROWS, {
      solver: 'CVODE_myokit', dt: 0.01, rtol: 1e-6, MaximumStep: undefined, seed: 7,
    })).toEqual({ rtol: 'c runs with 1e-8 (its own)', seed: 'c runs with 3 (its own)' })
  })

  it('says when an option belongs to a solver the step does not run with', () => {
    const out = globalsNotUsed('c', ROWS, { solver: 'solve_ivp', max_step: 0.001 })
    expect(out.solver).toBe("c runs with CVODE_myokit (the workflow's)")
    expect(out.max_step).toContain('CVODE_myokit, which does not take this option')
  })

  it('fades nothing with no step open, for a step with no model, or a seed it does not name', () => {
    expect(globalsNotUsed(undefined, ROWS, { rtol: 1 })).toEqual({})
    expect(globalsNotUsed('r', [], { rtol: 1 })).toEqual({})
    expect(globalsNotUsed('r', [{ block: null, key: 'method', value: 'fim', from: 'step' }],
      { solver: 'x', rtol: 1 })).toEqual({})
    expect(globalsNotUsed('c', ROWS.slice(0, 4), { solver: 'CVODE_myokit', seed: 7 })).toEqual({})
  })
})

it('settingText says unset, on, off, and shows an object as JSON', () => {
  expect([null, true, false, 0, { a: 1 }].map(settingText)).toEqual(['not set', 'on', 'off', '0', '{"a":1}'])
})
