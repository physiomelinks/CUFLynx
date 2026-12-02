import { describe, expect, it } from 'vitest'
import { deleteLines, revertWords } from './workflowDelete.js'

describe('the delete dialog', () => {
  it('names the steps that go and, per step that stays, the values that revert', () => {
    const lines = deleteLines({
      step: 'calibration-1',
      deleted: ['calibration-1', 'reduce-1'],
      dropped: [
        { step: 'mcmc-1', key: 'result_from', from: 'calibration-1', parameters: ['alpha', 'beta'] },
        { step: 'mcmc-1', key: 'priors_from', from: 'calibration-1', parameters: ['beta'] },
        { step: 'calibration-2', key: 'fixed_from', from: 'calibration-1', parameters: [] },
      ],
    })
    expect(lines.also).toEqual(['reduce-1'])
    expect(lines.reverts).toEqual([
      { step: 'mcmc-1', from: ['calibration-1'], parameters: ['alpha', 'beta'] },
      { step: 'calibration-2', from: ['calibration-1'], parameters: [] },
    ])
    expect(revertWords(lines.reverts[0])).toBe(
      "mcmc-1 uses the model's own values for alpha, beta (from calibration-1 until now).")
    expect(revertWords(lines.reverts[1])).toBe(
      "calibration-2 uses the model's own values in place of calibration-1's (none recorded yet).")
  })

  it('says nothing with no pending delete', () => {
    expect(deleteLines(null)).toEqual({ also: [], reverts: [] })
  })
})
