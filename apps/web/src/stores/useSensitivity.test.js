import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ref } from 'vue'

vi.mock('../lib/api', () => ({
  startSensitivity: vi.fn(),
  getSensitivityStatus: vi.fn(),
  cancelSensitivity: vi.fn(),
  getSobolProgress: vi.fn(),
}))

import { startSensitivity, getSensitivityStatus, getSobolProgress } from '../lib/api'
import { useSensitivity } from './useSensitivity'

const INDICES = { local: { 'y^{0,0} [max]': { 'a/x': 0.5 } } }

/** A finished local-SA status payload, as the manager reports it. */
function done(extra = {}) {
  return {
    state: 'done',
    lines: [],
    next_offset: 0,
    indices: INDICES,
    param_names: ['a/x'],
    output_names: ['y^{0,0} [max]'],
    nominal: [1.0],
    nominal_source: 'current parameter values (from sliders)',
    ...extra,
  }
}

async function runWith(settings, statusExtra) {
  startSensitivity.mockResolvedValue({ job_id: 'j1' })
  getSensitivityStatus.mockResolvedValue(done(statusExtra))
  const sa = useSensitivity({ intervalMs: 0 })
  await sa.start('m1', settings)
  return sa
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('the saved run label names the gradient method that actually ran', () => {
  it('uses the resolved arm, not the request, when the request said auto', async () => {
    // circulatory_autogen's own default spelling is 'auto', which names no arm.
    // Labelling the run "Local · auto" tells the user nothing about what
    // produced the numbers; the backend reports what it resolved to.
    const sa = await runWith(
      { method: 'local', gradient_method: 'auto', nominal: 'current' },
      { gradient_method: 'FSA' },
    )
    expect(sa.results.value).toHaveLength(1)
    expect(sa.results.value[0].label).toContain('FSA')
    expect(sa.results.value[0].label).not.toContain('auto')
  })

  it.each(['FD', 'AD', 'FSA'])('names %s when that is what ran', async (arm) => {
    const sa = await runWith(
      { method: 'local', gradient_method: 'auto', nominal: 'current' },
      { gradient_method: arm },
    )
    expect(sa.results.value[0].label).toBe(`#1 Local · ${arm} · current`)
  })

  it('falls back to the request when the run reported nothing', async () => {
    // An older backend, or a run that failed before reporting: the request is
    // still better than inventing a default.
    const sa = await runWith(
      { method: 'local', gradient_method: 'FD', nominal: 'midpoint' },
      { gradient_method: undefined },
    )
    expect(sa.results.value[0].label).toBe('#1 Local · FD · midpoint')
  })

  it('leaves the Sobol label alone', async () => {
    const sa = await runWith(
      { method: 'sobol', sample_type: 'saltelli', num_samples: 64 },
      { gradient_method: undefined },
    )
    expect(sa.results.value[0].label).toBe('#1 Sobol · saltelli · n64')
  })

  it('says when a Sobol run included the prediction features', async () => {
    // Its outputs are not the same set as a run without them, so the comparison
    // selector must tell the two apart.
    const sa = await runWith(
      { method: 'sobol', sample_type: 'saltelli', num_samples: 64, include_prediction_items: true },
      { gradient_method: undefined },
    )
    expect(sa.results.value[0].label).toBe('#1 Sobol · saltelli · n64 · +predictions')
  })

  it('says so for a local run too, and keeps which outputs were prediction features', async () => {
    const sa = await runWith(
      { method: 'local', gradient_method: 'FD', nominal: 'current', include_prediction_items: true },
      { gradient_method: 'FD', prediction_outputs: ['v_max'] },
    )
    expect(sa.results.value[0].label).toBe('#1 Local · FD · current · +predictions')
    expect(sa.predictionOutputs.value).toEqual(['v_max'])
  })
})

// Loading a run off disk (#255). The panel reads its heatmap out of the selected
// *saved* result -- `indices` is a computed over it -- so a loader that assigned
// to `indices` wrote to a read-only ref and left the panel empty while every
// other panel filled.
describe('a run loaded from a working dir', () => {
  const LOADED = {
    indices: { S1: { 'y [max]': { 'a/x': 0.4 } } },
    param_names: ['a/x'],
    output_names: ['y [max]'],
  }

  it('reaches the panel, which reads the selected saved run', () => {
    const sa = useSensitivity()
    sa.addLoadedResult(LOADED, { label: 'Loaded · Sobol', source: '/out:sobol' })
    expect(sa.indices.value).toEqual(LOADED.indices)
    expect(sa.paramNames.value).toEqual(['a/x'])
    expect(sa.outputNames.value).toEqual(['y [max]'])
    expect(sa.results.value).toHaveLength(1)
    expect(sa.results.value[0].label).toBe('Loaded · Sobol')
  })

  it('reloading one directory refreshes its entry instead of stacking copies', () => {
    const sa = useSensitivity()
    sa.addLoadedResult(LOADED, { source: '/out:sobol' })
    sa.addLoadedResult(LOADED, { source: '/out:sobol' })
    expect(sa.results.value).toHaveLength(1)
  })

  it('a different run is kept beside it, which is what saved runs are for', () => {
    const sa = useSensitivity()
    sa.addLoadedResult(LOADED, { source: '/out/run-a:sobol', label: 'A' })
    sa.addLoadedResult(LOADED, { source: '/out/run-b:sobol', label: 'B' })
    expect(sa.results.value.map((r) => r.label)).toEqual(['A', 'B'])
    // The newest is the one shown.
    expect(sa.results.value.at(-1).id).toBe(sa.selectedId.value)
  })

  it('carries whether the loaded result can be wrong, per saved run (#747)', () => {
    const sa = useSensitivity()
    sa.addLoadedResult({ ...LOADED, may_be_wrong: true }, { source: '/old:local' })
    expect(sa.mayBeWrong.value).toBe(true)
    sa.addLoadedResult(LOADED, { source: '/new:local' })
    expect(sa.mayBeWrong.value).toBe(false)
  })

  it('a payload with no indices adds nothing to compare against', () => {
    const sa = useSensitivity()
    expect(sa.addLoadedResult({ param_names: [] }, {})).toBeNull()
    expect(sa.results.value).toHaveLength(0)
  })
})

describe('useSensitivity progress (CA #702)', () => {
  it("keeps the run's progress file and reads its Sobol design once more at the end", async () => {
    const progress = { kind: 'sobol', state: 'done', phases: [] }
    getSobolProgress.mockResolvedValue({ design: { names: ['a/x'] }, convergence: { n: [4] } })
    const sa = await runWith({ method: 'sobol' }, { progress })
    expect(sa.progress.value).toEqual(progress)
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(getSobolProgress).toHaveBeenCalledWith('j1')
    expect(sa.sobolProgress.value.convergence).toEqual({ n: [4] })
  })

  it('forgets both when a new run starts', async () => {
    getSobolProgress.mockResolvedValue({ design: null, convergence: null })
    const sa = await runWith({ method: 'sobol' }, { progress: { kind: 'sobol', phases: [] } })
    startSensitivity.mockReturnValue(new Promise(() => {}))
    sa.start('m1', { method: 'sobol' })
    expect(sa.progress.value).toBe(null)
    expect(sa.sobolProgress.value).toBe(null)
  })
})

describe('a run saved as a study step (#836)', () => {
  it('shows its result only where showWhen says; other results go to the other record', async () => {
    const sa = await runWith({ method: 'local' }, { study_step: { step: 'sens-1', workflow: '/w.json' } })
    const shown = ref(true)
    sa.showWhen(shown)
    expect(sa.studyStep.value).toEqual({ step: 'sens-1', workflow: '/w.json' })
    expect(sa.indices.value).toEqual(INDICES)
    shown.value = false
    expect(sa.indices.value).toBeNull()
    expect(sa.shownState.value).toBe('idle')
    sa.addLoadedResult({ indices: { sobol: {} } }, { label: 'sens-2', source: '/d2' })
    expect(sa.results.value.map((r) => r.label)).toEqual(['sens-2'])
    sa.reset()
    expect(sa.results.value).toEqual([])
    shown.value = true
    expect(sa.indices.value).toEqual(INDICES)
    expect(sa.state.value).toBe('done')
  })

  it("starts its history afresh, while runs saved as no step accumulate", async () => {
    const sa = await runWith({ method: 'local' })
    getSensitivityStatus.mockResolvedValue(done())
    await sa.start('m1', { method: 'local' })
    expect(sa.results.value).toHaveLength(2)
    getSensitivityStatus.mockResolvedValue(done({ study_step: { step: 'sens-1', workflow: '/w' } }))
    await sa.start('m1', { method: 'local' })
    expect(sa.results.value).toHaveLength(1)
  })

  it('lists and selects every run saved as one step of one workflow (review-gui on #837)', async () => {
    const step = (name, workflow = '/w') => ({ study_step: { step: name, workflow } })
    const second = { local: { 'y^{0,0} [max]': { 'a/x': 0.9 } } }
    const sa = await runWith({ method: 'local' }, step('sobol-1'))
    getSensitivityStatus.mockResolvedValue(done({ ...step('sobol-1'), indices: second }))
    await sa.start('m1', { method: 'local' })
    expect(sa.results.value).toHaveLength(2)
    expect(sa.indices.value).toEqual(second)
    sa.selectResult(sa.results.value[0].id)
    expect(sa.indices.value).toEqual(INDICES)
    // another workflow's step of the same name, then another step: each starts its own list
    getSensitivityStatus.mockResolvedValue(done(step('sobol-1', '/other')))
    await sa.start('m1', { method: 'local' })
    expect(sa.results.value).toHaveLength(1)
    getSensitivityStatus.mockResolvedValue(done(step('sobol-2', '/other')))
    await sa.start('m1', { method: 'local' })
    expect(sa.results.value).toHaveLength(1)
    // a workflow run of the step replaces the panel runs: the list goes with them
    sa.dropRun()
    expect([sa.studyStep.value, sa.results.value]).toEqual([null, []])
  })

  it("drops the answer to a run's status that comes after a new run started", async () => {
    startSensitivity.mockResolvedValueOnce({ job_id: 'old' }).mockResolvedValueOnce({ job_id: 'new' })
    let answer
    getSensitivityStatus.mockImplementationOnce(() => new Promise((r) => { answer = r }))
      .mockResolvedValue({ state: 'running', lines: [] })
    const sa = useSensitivity({ intervalMs: 60000 })
    const first = sa.start('m1', { method: 'local' })
    await vi.waitFor(() => expect(answer).toBeTypeOf('function'))
    await sa.start('m1', { method: 'local' })
    answer(done())
    await first
    expect([sa.state.value, sa.results.value]).toEqual(['running', []])
    sa.reset()
  })
})
