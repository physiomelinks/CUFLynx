import { describe, expect, it } from 'vitest'
import { createStepRuns } from './stepRuns.js'

describe('createStepRuns', () => {
  it("gives a step's run back only at the values it ran at", () => {
    const runs = createStepRuns()
    const run = { experiments: [{ time: [0, 1] }] }
    runs.remember('calibration-1', 'a', run)
    expect(runs.recall('calibration-1', 'a')).toBe(run)
    expect(runs.recall('calibration-2', 'a')).toBeNull()
    expect(runs.recall('calibration-1', 'b')).toBeNull()
    // a run at other values is dropped, not kept for later
    expect(runs.recall('calibration-1', 'a')).toBeNull()
  })

  it('keeps at most `limit` steps, dropping the least recently used', () => {
    const runs = createStepRuns(2)
    runs.remember('s1', 'x', 1)
    runs.remember('s2', 'x', 2)
    expect(runs.recall('s1', 'x')).toBe(1)
    runs.remember('s3', 'x', 3)
    expect(runs.recall('s2', 'x')).toBeNull()
    expect([runs.recall('s1', 'x'), runs.recall('s3', 'x')]).toEqual([1, 3])
  })

  it('ignores a run with no step and forgets all on clear', () => {
    const runs = createStepRuns()
    runs.remember(null, 'x', 1)
    runs.remember('s1', 'x', 1)
    runs.clear()
    expect(runs.recall('s1', 'x')).toBeNull()
  })
})
