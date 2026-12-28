import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref } from 'vue'

vi.mock('../lib/api', () => ({
  startUQ: vi.fn(async () => ({ job_id: 'j1' })),
  getUQStatus: vi.fn(),
  getUQProgress: vi.fn(),
  cancelUQ: vi.fn(async () => ({ cancelled: true })),
  getUQPosteriorPredictive: vi.fn(async () => null),
}))

import { getUQStatus, getUQProgress, getUQPosteriorPredictive } from '../lib/api'
import { useUQ } from './useUQ'

const CHAIN = {
  steps: 120,
  walkers: 4,
  walkers_shown: 4,
  num_params: 1,
  param_labels: ['a'],
  trace_steps: [0, 1],
  traces: [[[0, 1]]],
  windowed_mean: null,
  autocorrelation: null,
}

beforeEach(() => vi.clearAllMocks())

describe('useUQ chain polling', () => {
  it('fetches the chain once more after the run stops', async () => {
    // CA writes the finished chain as the last thing it does — after the poll that saw the run
    // still going. With an emulator the whole run can be shorter than one chain-poll interval,
    // so without this final fetch there was nothing to draw at all, and the Progress section
    // disappeared the moment `running` went false.
    getUQStatus.mockResolvedValueOnce({
      state: 'done', lines: [], next_offset: 0, method: 'mcmc', params: [],
    })
    // The real sequence: nothing on disk when the run starts, the whole chain only once it
    // has finished. The opening poll must not be what the assertion rests on.
    getUQProgress
      .mockResolvedValueOnce({ ...CHAIN, steps: 0 })
      .mockResolvedValueOnce(CHAIN)

    const uq = useUQ()
    await uq.start('m1', {})

    expect(getUQProgress).toHaveBeenCalledTimes(2)
    expect(uq.progress.value?.steps).toBe(120)
    expect(uq.state.value).toBe('done')
  })

  it('keeps the chain a cancelled run had already sampled', async () => {
    // Half a chain is still a chain — which is the other half of what CA #418 is for.
    getUQStatus.mockResolvedValue({ state: 'running', lines: [], next_offset: 0 })
    getUQProgress.mockResolvedValue(CHAIN)

    const uq = useUQ({ intervalMs: 10000, chainIntervalMs: 10000 })
    await uq.start('m1', {})
    getUQProgress.mockClear()
    await uq.cancel()

    expect(getUQProgress).toHaveBeenCalled()
    expect(uq.progress.value?.steps).toBe(120)
  })

  it('a chain that cannot be fetched does not fail the run', async () => {
    // The chain is a picture of a run that is otherwise fine; a stale plot beats a false error.
    getUQStatus.mockResolvedValueOnce({
      state: 'done', lines: [], next_offset: 0, method: 'mcmc', params: [],
    })
    getUQProgress.mockRejectedValue(new Error('boom'))

    const uq = useUQ()
    await uq.start('m1', {})

    expect(uq.state.value).toBe('done')
    expect(uq.error.value).toBe('')
  })

  it('does not carry one run’s chain into the next', async () => {
    getUQStatus.mockResolvedValue({
      state: 'done', lines: [], next_offset: 0, method: 'mcmc', params: [],
    })
    getUQProgress.mockResolvedValueOnce(CHAIN)

    const uq = useUQ()
    await uq.start('m1', {})
    expect(uq.progress.value?.steps).toBe(120)

    // The next run has written nothing yet: the panel must go back to empty, not show the
    // previous run's chain as if it were this one's.
    getUQProgress.mockResolvedValueOnce({ ...CHAIN, steps: 0 })
    await uq.start('m1', {})
    expect(uq.progress.value).toBeNull()
  })
})

describe('a job the server has forgotten', () => {
  it('says the run was lost, not that it failed', async () => {
    // A restarted server 404s every poll. "AxiosError: status code 404" sends someone looking
    // for a bug in their model; the run was fine, the server went away underneath it.
    getUQStatus.mockRejectedValue({ response: { status: 404, data: { detail: 'not found' } } })

    const uq = useUQ()
    await uq.start('m1', {})

    expect(uq.state.value).toBe('error')
    expect(uq.error.value).toContain('no longer tracking this run')
    expect(uq.error.value).toContain('still in the run directory')
  })
})

describe('cancelling keeps what was sampled', () => {
  it('picks up the posterior the server salvages from the partial chain', async () => {
    // Cancelling used to throw the run away: the posterior is derived from a file the runner
    // writes only on a clean finish, so Analysis stayed empty with thousands of usable draws
    // on disk. The salvage happens as the runner exits, i.e. after cancel() returns.
    getUQStatus
      .mockResolvedValueOnce({ state: 'running', lines: [], next_offset: 0 })
      .mockResolvedValueOnce({ state: 'cancelled', lines: [], next_offset: 0, params: null })
      .mockResolvedValue({
        state: 'cancelled', lines: [], next_offset: 0, method: 'mcmc',
        params: [{ qname: 'a', mean: 1 }], warning: 'Posterior from a partial chain.',
      })
    getUQProgress.mockResolvedValue(CHAIN)

    const uq = useUQ({ intervalMs: 10000, chainIntervalMs: 10000 })
    await uq.start('m1', {})
    await uq.cancel()

    expect(uq.state.value).toBe('cancelled')
    expect(uq.params.value).toHaveLength(1)
    // Labelled, because it is not the posterior that was asked for.
    expect(uq.warning.value).toContain('partial chain')
  })

  it('a cancel with nothing to salvage is still a clean cancel', async () => {
    getUQStatus.mockResolvedValue({ state: 'cancelled', lines: [], next_offset: 0, params: null })
    getUQProgress.mockResolvedValue({ ...CHAIN, steps: 0 })

    const uq = useUQ({ intervalMs: 10000, chainIntervalMs: 10000 })
    await uq.start('m1', {})
    await uq.cancel()

    expect(uq.state.value).toBe('cancelled')
    expect(uq.error.value).toBe('')
  })
})

describe('useUQ medianParams', () => {
  it('is null until a posterior is on screen', () => {
    const uq = useUQ()
    expect(uq.medianParams.value).toBeNull()
  })

  it('is the q50 of every parameter, keyed by qname', () => {
    const uq = useUQ()
    uq.params.value = [
      { qname: 'a/k', q05: 1, q50: 2, q95: 3 },
      { qname: 'b/C', q05: 10, q50: 20, q95: 30 },
    ]
    expect(uq.medianParams.value).toEqual({ 'a/k': 2, 'b/C': 20 })
  })

  it('drops a parameter with no usable median rather than writing a zero', () => {
    // A fabricated value would land on a slider and be simulated as if it were the
    // posterior's; a short point is honest about what the chain answered for.
    const uq = useUQ()
    uq.params.value = [
      { qname: 'a/k', q50: 2 },
      { qname: 'b/C', q50: null },
      { qname: 'c/g', q50: NaN },
      { qname: 'd/x' },
    ]
    expect(uq.medianParams.value).toEqual({ 'a/k': 2 })
  })

  it('goes back to null when the run is reset', () => {
    const uq = useUQ()
    uq.params.value = [{ qname: 'a/k', q50: 2 }]
    uq.reset()
    expect(uq.medianParams.value).toBeNull()
  })
})

describe('useUQ Laplace draws outside the bounds', () => {
  it('reads the count from the status and clears it for the next run', async () => {
    getUQStatus.mockResolvedValueOnce({
      state: 'done', lines: [], next_offset: 0, method: 'laplace', params: [],
      outside_bounds: { count: 1179, of: 2000 },
    })
    getUQProgress.mockResolvedValue({ ...CHAIN, steps: 0 })

    const uq = useUQ()
    await uq.start('m1', {})
    expect(uq.outsideBounds.value).toEqual({ count: 1179, of: 2000 })

    getUQStatus.mockResolvedValueOnce({
      state: 'done', lines: [], next_offset: 0, method: 'mcmc', params: [],
    })
    await uq.start('m1', {})
    expect(uq.outsideBounds.value).toBe(null)
  })
})

describe('a run saved as a study step (#739)', () => {
  it('shows its posterior only where showWhen says; results from disk go to the other record', async () => {
    getUQStatus.mockResolvedValueOnce({ state: 'done', lines: [], next_offset: 0, method: 'mcmc',
      params: [{ qname: 'a/x', q50: 2 }], study_step: { step: 'uq-1', workflow: '/w.json' } })
    getUQProgress.mockResolvedValue(null)
    const uq = useUQ()
    const shown = ref(true)
    uq.showWhen(shown)
    await uq.start('m1', {})
    expect(uq.studyStep.value).toEqual({ step: 'uq-1', workflow: '/w.json' })
    expect(uq.medianParams.value).toEqual({ 'a/x': 2 })
    shown.value = false
    expect(uq.params.value).toEqual([])
    expect(uq.shownState.value).toBe('idle')
    uq.params.value = [{ qname: 'a/x', q50: 5 }]
    expect(uq.medianParams.value).toEqual({ 'a/x': 5 })
    uq.reset()
    expect(uq.params.value).toEqual([])
    shown.value = true
    expect(uq.medianParams.value).toEqual({ 'a/x': 2 })
  })

  it('a finished run dropped while its check and chain still load gets none of them', async () => {
    getUQStatus.mockResolvedValueOnce({ state: 'done', lines: [], next_offset: 0, method: 'mcmc',
      params: [], study_step: { step: 'uq-1', workflow: '/w.json' } })
    let answer
    getUQPosteriorPredictive.mockImplementationOnce(() => new Promise((r) => { answer = r }))
    getUQProgress.mockResolvedValue(CHAIN)
    const uq = useUQ()
    const started = uq.start('m1', {})
    await vi.waitFor(() => expect(answer).toBeTypeOf('function'))
    uq.dropRun()
    answer({ bands: [1] })
    await started
    expect([uq.studyStep.value, uq.posteriorPredictive.value, uq.progress.value])
      .toEqual([null, null, null])
  })
})
