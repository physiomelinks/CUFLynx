import { describe, expect, it } from 'vitest'
import {
  changedKeys,
  edgesOf,
  effectiveSettings,
  figureInputs,
  fixedFromAll,
  linkChoices,
  linkEntry,
  referencesOf,
  modeSummary,
  panelSettings,
  runTargetFor,
  stepPanel,
  targetAfterRun,
} from './workflowTarget'

const described = {
  loaded: true,
  path: '/w/workflow/study/calibration_workflow.json',
  workflow: {
    workflow_name: 'study',
    steps: [
      { id: 'sliders-1', kind: 'set', set: [{ parameter: 'a', value: 1, reason: 'slider values in CUFLynx' }] },
      {
        id: 'calibration-1',
        start_from: 'sliders-1',
        settings: {
          param_id_method: 'CMA-ES',
          optimiser_options: { num_calls_to_function: 50, seed: 3 },
        },
      },
      { id: 'calibration-3', description: 'calibrated first for step local-sa-1', settings: {} },
      {
        id: 'local-sa-1',
        kind: 'sensitivity',
        result_from: 'calibration-3',
        settings: { sa_options: { method: 'local', fd_rel_step: 0.02, output_dir: 'x' } },
      },
      { id: 'calibration-2', settings: {} },
      {
        id: 'mcmc-1',
        kind: 'uq',
        result_from: 'calibration-2',
        settings: { UQ_options: { method: 'mcmc', num_steps: 20, seed: 1 } },
      },
    ],
  },
}

describe('runTargetFor', () => {
  it('sends the default, naming the open workflow', () => {
    expect(runTargetFor({ mode: 'default' }, 'calibration', described)).toEqual({
      mode: 'default',
      workflow: described.path,
    })
  })

  it('sends a new step only for the kind it was chosen for', () => {
    const target = { mode: 'new_step', kind: 'sensitivity' }
    expect(runTargetFor(target, 'sensitivity', described).mode).toBe('new_step')
    expect(runTargetFor(target, 'calibration', described).mode).toBe('default')
  })

  it('sends an edit only to the panel of that step', () => {
    const target = { mode: 'edit', step: 'mcmc-1' }
    expect(runTargetFor(target, 'uq', described)).toEqual({
      mode: 'edit',
      step: 'mcmc-1',
      workflow: described.path,
    })
  })

  it('a run of another kind than the open step starts from it (#826)', () => {
    expect(runTargetFor({ mode: 'edit', step: 'calibration-1' }, 'uq', described)).toEqual({
      mode: 'from_step', step: 'calibration-1', workflow: described.path })
  })

  it('a new workflow names none', () => {
    expect(runTargetFor({ mode: 'new_workflow' }, 'uq', described)).toEqual({
      mode: 'new_workflow',
    })
  })
})

describe('targetAfterRun', () => {
  it('makes a new step or workflow once, and keeps an edit', () => {
    expect(targetAfterRun({ mode: 'new_workflow' }, 'uq')).toEqual({ mode: 'default' })
    expect(targetAfterRun({ mode: 'new_step', kind: 'uq' }, 'uq')).toEqual({ mode: 'default' })
    const other = { mode: 'new_step', kind: 'uq' }
    expect(targetAfterRun(other, 'calibration')).toBe(other)
    const edit = { mode: 'edit', step: 'mcmc-1' }
    expect(targetAfterRun(edit, 'uq')).toBe(edit)
  })
})

describe('modeSummary', () => {
  it('by default the latest step of the kind is changed', () => {
    expect(modeSummary({ mode: 'default' }, 'calibration', described)).toMatchObject({
      mode: 'edit',
      step: 'calibration-2',
    })
  })

  it('a kind with no step yet gets a new one', () => {
    const only = { ...described, workflow: { ...described.workflow, steps: [described.workflow.steps[1]] } }
    expect(modeSummary({ mode: 'default' }, 'uq', only).mode).toBe('new_step')
  })

  it('from a step of another kind, the step the server says is changed (#826)', () => {
    expect(modeSummary({ mode: 'edit', step: 'calibration-2' }, 'uq', described, 'mcmc-1')).toEqual({
      mode: 'edit', step: 'mcmc-1', text: 'Changing step mcmc-1 of study' })
    expect(modeSummary({ mode: 'edit', step: 'calibration-1' }, 'uq', described)).toEqual({
      mode: 'new_step', step: null, text: 'A UQ step for calibration-1 in study' })
  })

  it('no workflow open means a new one', () => {
    expect(modeSummary({ mode: 'default' }, 'calibration', { loaded: false }).mode).toBe(
      'new_workflow',
    )
  })
})

describe('panelSettings', () => {
  const steps = Object.fromEntries(described.workflow.steps.map((s) => [s.id, s]))

  it('a calibration gives its method, options and start point, not the seed', () => {
    expect(panelSettings(steps['calibration-1'], described)).toEqual({
      num_calls_to_function: 50,
      param_id_method: 'CMA-ES',
      start_from: 'current',
      DEBUG: false,
    })
    expect(panelSettings(steps['calibration-2'], described).start_from).toBe('model')
  })

  it('a local analysis at the calibration made first for it says so', () => {
    // calibration-3's description says the run made it for local-sa-1
    expect(panelSettings(steps['local-sa-1'], described)).toMatchObject({
      method: 'local',
      rel_step: 0.02,
      run_calibration_first: true,
    })
  })

  it('a reduction gives its options and the Sobol run of the step it reduces', () => {
    const step = { id: 'reduction-1', kind: 'reduction', sensitivity_from: 'sobol-1',
      settings: { param_reduction_options: { method: 'sobol', n_params: 2 } } }
    const run = { ...described, output_dir: '/w/workflows/study/' }
    expect(panelSettings(step, run)).toEqual({ param_reduction_options: {
      method: 'sobol', n_params: 2, sensitivity_dir: '/w/workflows/study/sobol-1/sensitivity' } })
    const windows = { ...described, output_dir: 'C:\\w\\workflows\\study' }
    expect(panelSettings(step, windows).param_reduction_options.sensitivity_dir).toBe(
      'C:\\w\\workflows\\study\\sobol-1\\sensitivity')
    // a reduction chosen by hand reads no Sobol run
    const manual = { id: 'r', kind: 'reduction',
      settings: { param_reduction_options: { method: 'manual' } } }
    expect(panelSettings(manual, run)).toEqual({ param_reduction_options: { method: 'manual' } })
  })

  it("a step at a calibration of the user's own is at its best fit, not after a fresh one", () => {
    const local = { ...steps['local-sa-1'], result_from: 'calibration-1' }
    expect(panelSettings(local, described)).toMatchObject({
      run_calibration_first: false,
      nominal: 'best_fit',
    })
  })

  it('a uq step gives its options; the only step at a calibration is not its maker', () => {
    expect(panelSettings(steps['mcmc-1'], described)).toEqual({
      method: 'mcmc',
      num_steps: 20,
      run_calibration_first: false,
      DEBUG: false,
    })
  })

  it('maps kinds to panels: a surrogate to its tab, identifiability and reduction to theirs', () => {
    expect(stepPanel(undefined)).toBe('calibration')
    expect(stepPanel('uq')).toBe('uq')
    expect(stepPanel('emulation')).toBe('emulator')
    expect(stepPanel('identifiability')).toBe('ia')
    expect(stepPanel('reduction')).toBe('ia')
    expect(stepPanel('set')).toBeNull()
  })

  it('a surrogate step gives its training options, not the seed or the bundle dir', () => {
    const step = { id: 'surrogate-1', kind: 'emulation', settings: { emulator_settings: {
      models: ['RBF'], num_train_samples: 64, random_seed: 1, emulator_dir: 'x' } } }
    expect(panelSettings(step, described)).toEqual({ models: ['RBF'], num_train_samples: 64, DEBUG: false })
  })
})

describe('the settings a step runs with (T-2224)', () => {
  const inherits = {
    workflow: {
      settings: { param_id_method: 'genetic_algorithm', dt: 0.01,
        optimiser_options: { num_calls_to_function: 6400, cost_convergence: 1e-12 } },
      steps: [],
    },
  }
  const step = { id: 'kir', settings: { param_id_method: 'CMA-ES',
    optimiser_options: { num_calls_to_function: 6000 } } }

  it('are the workflow\'s with the step\'s on top, blocks merged one level', () => {
    expect(effectiveSettings(step, inherits)).toEqual({
      param_id_method: 'CMA-ES', dt: 0.01,
      optimiser_options: { num_calls_to_function: 6000, cost_convergence: 1e-12 },
    })
    expect(effectiveSettings({ id: 'x' }, {})).toEqual({})
  })

  it('fill the panel, so it shows the workflow\'s cost convergence, not its own default', () => {
    expect(panelSettings(step, inherits)).toMatchObject({
      param_id_method: 'CMA-ES', num_calls_to_function: 6000, cost_convergence: 1e-12,
    })
  })

  it('changedKeys names only the settings whose value changed', () => {
    expect(changedKeys({ a: 1, b: { c: 2, f: 6 }, d: 3 }, { a: 1, b: { c: 4, f: 6 }, e: 5 }))
      .toEqual(['b.c', 'd', 'e'])
    expect(changedKeys({ a: 1 }, { a: 1 })).toEqual([])
  })

  it('changedKeys names the changed options of a block, not the block (T-2224)', () => {
    const before = { ia_options: { method: 'Laplace', sub_method: 'a', gradient_source: 'fd' } }
    const now = { ia_options: { method: 'Laplace', sub_method: 'b', gradient_source: 'fd' } }
    expect(changedKeys(before, now)).toEqual(['ia_options.sub_method'])
    // a block that appears, goes or stops being one is named whole
    expect(changedKeys({}, now)).toEqual(['ia_options'])
    expect(changedKeys({ ia_options: null }, now)).toEqual(['ia_options'])
  })
})

describe('New step: whatever runs next', () => {
  it('applies to a run of any kind, once', () => {
    const target = { mode: 'new_step' }
    for (const kind of ['calibration', 'sensitivity', 'uq', 'emulation']) {
      expect(runTargetFor(target, kind, described).mode).toBe('new_step')
    }
    expect(targetAfterRun(target, 'emulation')).toEqual({ mode: 'default' })
    expect(modeSummary(target, 'uq', described).text).toContain('whatever you run next')
  })
})

describe('figure steps (CA #705)', () => {
  it('a figure step takes from each step it reads, as the file or the plan writes its inputs', () => {
    const file = { id: 'f', kind: 'figure', inputs: { curves: { sweep: 'scan' }, fit: { values: 'cal' } } }
    expect(referencesOf(file)).toEqual([['input:curves', 'scan'], ['input:fit', 'cal']])
    const plan = { id: 'f', kind: 'figure', figure: { inputs: { curves: { kind: 'sweep', step: 'scan' } } } }
    expect(figureInputs(plan)).toEqual({ curves: { kind: 'sweep', step: 'scan' } })
    // only a figure step's inputs are inputs
    expect(referencesOf({ id: 'c', inputs: { x: { sweep: 'scan' } } })).toEqual([])
  })
})

describe('combine steps (CA #685)', () => {
  const linkKinds = {
    fixed_from: { sources: ['calibration', 'set', 'combine'], users: ['calibration', 'uq'] },
    combine_from: { sources: ['calibration', 'set', 'combine'], users: ['combine'] },
  }
  it('a combine step takes from each step it combines', () => {
    expect(referencesOf({ id: 'best', kind: 'combine', combine_from: ['a', 'b'] }))
      .toEqual([['combine_from', 'a'], ['combine_from', 'b']])
  })
  it('an arrow into a combine box can only be combined; a plain new step is never offered it', () => {
    const fit = { id: 'a' }
    expect(linkChoices(linkKinds, fit, { id: 'new-1', draft: true, action: 'combine' })).toEqual(['combine_from'])
    expect(linkChoices(linkKinds, fit, { id: 'new-2', draft: true })).toEqual(['fixed_from'])
    expect(linkChoices(linkKinds, { id: 'new-1', draft: true, action: 'combine' }, { id: 'c' }))
      .toEqual(['fixed_from'])
  })
})

describe('arrows into a Fit calibrations together box', () => {
  const linkKinds = {
    fixed_from: { sources: ['calibration', 'shared_fit'], users: ['calibration', 'shared_fit'] },
    parts: { sources: ['calibration'], users: ['shared_fit'] },
  }
  const fit = { id: 'a' }
  it('makes a calibration a part, and passes nothing else', () => {
    const box = { id: 'new-1', draft: true, action: 'shared_fit' }
    expect(linkChoices(linkKinds, fit, box)).toEqual(['parts'])
    expect(linkChoices(linkKinds, { id: 's', kind: 'set' }, box)).toEqual([])
  })
  it('is offered nowhere else: not to a shared fit already made, nor a plain new step', () => {
    expect(linkChoices(linkKinds, fit, { id: 'both', kind: 'shared_fit' })).toEqual(['fixed_from'])
    expect(linkChoices(linkKinds, fit, { id: 'new-2', draft: true })).toEqual(['fixed_from'])
  })
})

describe('"fixed_from": "all" (CA #856)', () => {
  const steps = [
    { id: 'a' },
    { id: 'pt', kind: 'set', point: true },
    { id: 'b', kind: 'set' },
    { id: 'red', kind: 'reduction' },
    { id: 't', fixed_from: 'all' },
    { id: 'later' },
    { id: 'new-1', draft: true },
  ]
  const t = steps[4]

  it('names every earlier value step but points and the inputs of a combine step', () => {
    expect(fixedFromAll(t, steps)).toEqual(['a', 'b'])
    const combined = [steps[0], steps[2], { id: 'c', kind: 'combine', combine_from: ['a', 'b'] }, t]
    expect(fixedFromAll(t, combined)).toEqual(['c'])
    expect(fixedFromAll(t, [{ id: 'both', kind: 'shared_fit' }, t])).toEqual(['both'])
  })

  it('is read as those steps\' arrows, never as a step called "all" or its letters', () => {
    expect(referencesOf(t, steps)).toEqual([['fixed_from', 'a'], ['fixed_from', 'b']])
    expect(referencesOf(t)).toEqual([])
    expect(edgesOf(steps).filter((e) => e.to === 4)).toEqual([
      { from: 0, to: 4, key: 'fixed_from' }, { from: 2, to: 4, key: 'fixed_from' }])
    expect(linkEntry(t, 'a', 'fixed_from', steps)).toEqual({ all: true })
    expect(linkEntry(t, 'later', 'fixed_from', steps)).toBeNull()
  })
})
