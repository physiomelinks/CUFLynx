import { describe, expect, it } from 'vitest'
import { runSteps, showsRunningProgress } from './workflowRunState'

describe('runSteps', () => {
  it("is the run's steps in the workflow's order, with what CA said of each", () => {
    const steps = runSteps(['a', 'b', 'c'], { c: 'queued', a: 'done' },
      { a: { kind: 'calibration', best_cost: 0.5, duration_s: 3 } })
    expect(steps).toEqual([
      { id: 'a', state: 'done', kind: 'calibration', best_cost: 0.5, duration_s: 3 },
      { id: 'c', state: 'queued' },
    ])
  })

  it('keeps a step the workflow no longer lists, at the end', () => {
    expect(runSteps(['a'], { gone: 'done', a: 'running' }).map((s) => s.id)).toEqual(['a', 'gone'])
  })
})

describe('showsRunningProgress', () => {
  const progress = { step: 'fit_a' }
  it('shows the running step outside a step', () => {
    expect(showsRunningProgress(null, null, progress)).toBe(true)
    expect(showsRunningProgress('chart', null, progress)).toBe(true)
  })
  it('inside a step, shows only that step running', () => {
    expect(showsRunningProgress('step', 'fit_a', progress)).toBe(true)
    expect(showsRunningProgress('step', 'fit_b', progress)).toBe(false)
  })
  it('shows nothing without progress', () => {
    expect(showsRunningProgress(null, null, null)).toBe(false)
  })
})
