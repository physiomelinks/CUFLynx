import { describe, expect, it } from 'vitest'
import { planDrop } from './workflowDrop'
import { layoutSteps } from './workflowTarget'

// stage 1: sliders-1, sobol-1; stage 2: calibration-1 (starts from sliders-1);
// stage 3: mcmc-1 (fixed from sliders-1)
const steps = [
  { id: 'sliders-1', kind: 'set', point: true, set: [{ parameter: 'm/alpha', value: 2 }] },
  { id: 'calibration-1', start_from: 'sliders-1', settings: { param_id_method: 'CMA-ES' } },
  { id: 'sobol-1', kind: 'sensitivity', settings: { sa_options: { method: 'sobol' } } },
  { id: 'mcmc-1', kind: 'uq', result_from: 'calibration-1', fixed_from: ['sliders-1'] },
]
const placed = layoutSteps(steps, {}, [])
const ctx = { main: steps, placed, steps, links: [], stepCols: 3 }

describe('planDrop', () => {
  it('a box dropped in a column is placed there, at the row it is between', () => {
    const plan = planDrop({ kind: 'cell', col: 2, row: 7, index: 1 }, { id: 'sobol-1' }, ctx)
    expect(plan).toMatchObject({ ok: true, action: 'place', pushed: [], notice: null, event: 'place',
      label: 'Move sobol-1 to Stage 3, row 2',
      payload: { node: 'sobol-1', col: placed['mcmc-1'].raw, row: 7 } })
  })

  it('a box dropped in a gap makes a new stage, and pushes on the steps that take from it', () => {
    const plan = planDrop({ kind: 'gap', g: 2 }, { id: 'sliders-1' }, ctx)
    expect(plan.ok).toBe(true)
    expect(plan.action).toBe('new-stage')
    // mcmc-1 is in stage 3, which shifts anyway: only calibration-1 is pushed by the move
    expect(plan.pushed).toEqual(['calibration-1'])
    expect(plan.label).toBe('New Stage 3 with sliders-1 (Stage 3 shifts right) · ' +
      'calibration-1 moves right too (it takes from sliders-1)')
    expect(plan.event).toBe('place-many')
    // where the new column goes, for the column names right of it to move on with their boxes
    expect(plan.fromRaw).toBe(placed['mcmc-1'].raw)
    expect(plan.payload).toEqual({
      'mcmc-1': { col: placed['mcmc-1'].raw + 1, row: placed['mcmc-1'].key },
      'sliders-1': { col: placed['mcmc-1'].raw, row: 0 },
    })
    expect(plan.notice).toContain('calibration-1 takes from sliders-1')
    // two pushed: both named
    const both = planDrop({ kind: 'cell', col: 2, row: 0, index: 0 }, { id: 'sliders-1' }, ctx)
    expect(both.label).toBe('Move sliders-1 to Stage 3, row 1 · calibration-1, mcmc-1 move right too ' +
      '(they take from sliders-1)')
    // a new step in the first gap: every stage shifts
    expect(planDrop({ kind: 'gap', g: 0 }, { kind: 'new' }, ctx).label)
      .toBe('New Stage 1 with a new step (Stage 1–3 shift right)')
  })

  it('refuses a box after the target, and every new step but a simulation there', () => {
    const move = planDrop({ kind: 'after' }, { id: 'sobol-1' }, ctx)
    expect(move).toMatchObject({ ok: false, action: 'refuse', event: 'refused', pushed: [] })
    expect(move.label).toBe(`Can't drop here: ${move.payload}`)
    expect(move.payload).toContain('sobol-1 stays where it was')
    expect(planDrop({ kind: 'after' }, { kind: 'model' }, ctx).ok).toBe(false)
    expect(planDrop({ kind: 'after' }, { kind: 'new' }, ctx)).toMatchObject(
      { ok: true, event: 'add-draft', payload: { onTarget: true } })
    // Draw figures goes after the target wherever it is dropped, and says so
    const fig = planDrop({ kind: 'cell', col: 0, row: 0, index: 0 }, { action: 'figure' }, ctx)
    expect(fig).toMatchObject({ ok: true, payload: { onTarget: true, action: 'figure' } })
    expect(fig.label).toContain('after the target')
    expect(fig.notice).toContain('Draw figures goes after the target')
  })
})
