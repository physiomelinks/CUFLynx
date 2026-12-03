import { describe, expect, it } from 'vitest'
import { runSteps } from './workflowRunState'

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
