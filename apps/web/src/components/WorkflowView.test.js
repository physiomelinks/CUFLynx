import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import WorkflowView from './WorkflowView.vue'
import { getWorkflowTargetModules } from '../lib/api'

vi.mock('../lib/api', async (importOriginal) => ({
  ...(await importOriginal()),
  getWorkflowTargetModules: vi.fn(async () => []),
}))

const ButtonStub = {
  props: ['label', 'disabled'],
  emits: ['click'],
  template: '<button v-bind="$attrs" :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>',
}
const stubs = {
  WorkflowPanel: { template: '<div><slot name="header" /><slot name="toolbar" /><slot name="steps" /></div>' },
  WorkflowDiagram: true,
  WorkflowEdgeDetail: true,
  WorkflowStepDetail: true,
  WorkflowLinkEditor: true,
  WorkflowDraftChoice: true,
  WorkflowSetValuesForm: true,
  WorkflowChooseParamsForm: true,
  WorkflowSweepForm: true,
  WorkflowFigureForm: true,
  WorkflowCombineForm: true,
  WorkflowSharedFitMakeForm: true,
  WorkflowStepPrep: true,
  Select: true,
  Message: { template: '<div v-bind="$attrs"><slot /></div>' },
  Button: ButtonStub,
}

function view(props) {
  return mount(WorkflowView, { props: { target: { mode: 'default' }, ...props }, global: { stubs } })
}

describe('WorkflowView: New step', () => {
  it('opens the step prep box with its two labelled groups, and places a chosen box', async () => {
    const addDraft = vi.fn().mockResolvedValue('new-3')
    const v = mount(WorkflowView, {
      props: { target: { mode: 'default' }, stepKinds: ['calibration', 'set'], editor: { addDraft },
        described: { workflow: { target: 'm.cellml', steps: [] } } },
      global: { stubs: { ...stubs, WorkflowStepPrep: false } },
      attachTo: document.body,
    })
    expect(v.find('[data-testid="workflow-step-prep"]').exists()).toBe(false)
    await v.find('[data-testid="workflow-new-step"]').trigger('click')
    const prep = v.find('[data-testid="workflow-step-prep"]')
    expect(prep.find('[data-testid="workflow-prep-group-models"] h4').text()).toBe('Analyse a model')
    expect(prep.find('[data-testid="workflow-prep-group-actions"] h4').text()).toBe('Act on results')
    await prep.find('[data-testid="workflow-prep-actions"]').trigger('click')
    expect(prep.find('[data-testid="workflow-prep-reason-action:sweep"]').text())
      .toContain("no 'sweep' step")
    await prep.find('[data-testid="workflow-prep-option-action:set"]').trigger('click')
    await prep.find('[data-testid="workflow-prep-place"]').trigger('click')
    await flushPromises()
    expect(addDraft).toHaveBeenCalledWith(null, null, false, null, 'set')
    v.unmount()
  })

  it("offers the target's module versions, asked for each time the box opens (#632)", async () => {
    const KATP = { module_type: 'Katp_SS', version: 'Katp', parameterisation: 'Katp_SS' }
    getWorkflowTargetModules.mockResolvedValueOnce([{ model: KATP, instances: ['Katp'] }])
    const v = mount(WorkflowView, {
      props: { target: { mode: 'default' }, stepKinds: ['calibration'],
        described: { workflow: { target: 'm.json', steps: [] } } },
      global: { stubs: { ...stubs, WorkflowStepPrep: false } },
      attachTo: document.body,
    })
    await v.find('[data-testid="workflow-new-step"]').trigger('click')
    await flushPromises()
    expect(getWorkflowTargetModules).toHaveBeenCalled()
    await v.find('[data-testid="workflow-prep-models"]').trigger('click')
    expect(v.find('[data-testid="workflow-prep-models-list"]').text()).toContain('in the target as Katp')
    v.unmount()
  })
})

describe("WorkflowView: the bar's buttons on a narrow bar", () => {
  it('keep a name when they show only their icons', () => {
    const v = mount(WorkflowView, {
      props: { target: { mode: 'default' }, described: { workflow: { target: 'm.cellml', steps: [] } } },
      global: { stubs: { ...stubs, Button: { ...ButtonStub,
        template: '<button v-bind="$attrs"><slot>{{ label }}</slot></button>' } } },
    })
    for (const [id, name] of [['workflow-open-menu', 'Open'], ['workflow-new-step', 'New step']]) {
      const b = v.find(`[data-testid="${id}"]`)
      expect(b.attributes('aria-label')).toBe(name)
      expect(b.attributes('title')).toBeTruthy()
    }
    // Open's own label is a span the bar's container query can hide
    expect(v.find('[data-testid="workflow-open-menu"] .wv-label').text()).toBe('Open')
  })
})

describe('WorkflowView: a simulation waiting for its obs_data', () => {
  it('says what varies, and adds the simulation once the study has an obs_data', async () => {
    const makeSweep = vi.fn().mockResolvedValue('')
    const v = view({ simulationDraft: 'new-2', studyHasObs: false, editor: { makeSweep } })
    const bar = v.find('[data-testid="workflow-simulation-waiting"]')
    expect(bar.text()).toContain('params_to_change')
    expect(bar.text()).toContain('Give it an obs_data')
    expect(v.find('[data-testid="workflow-simulation-add"]').attributes('disabled')).toBeDefined()
    await v.setProps({ studyHasObs: true })
    await v.find('[data-testid="workflow-simulation-add"]').trigger('click')
    await flushPromises()
    // the step names no parameters of its own: the obs_data's protocol says what varies
    expect(makeSweep).toHaveBeenCalledWith({ draft: 'new-2' })
    expect(v.emitted('simulation-made')).toEqual([[]])
  })

  it("shows the server's reason when the simulation is refused", async () => {
    const makeSweep = vi.fn().mockResolvedValue('a simulation needs a protocol')
    const v = view({ simulationDraft: 'new-2', studyHasObs: true, editor: { makeSweep } })
    await v.find('[data-testid="workflow-simulation-add"]').trigger('click')
    await flushPromises()
    expect(v.find('[data-testid="workflow-edit-error"]').text()).toContain('needs a protocol')
    expect(v.emitted('simulation-made')).toBeUndefined()
  })
})

describe('WorkflowView: Simulate and Sweep boxes', () => {
  const sweepForm = (v) => v.findComponent({ name: 'WorkflowSweepForm' })

  it('a new step whose analysis was chosen opens on it again; Discard goes up (#833)', async () => {
    const v = view({ kept: { 'new-1': 'uq' }, layout: { positions: {}, links: [],
      drafts: [{ id: 'new-1', model: { cellml_model_path: 'm.cellml' } }] } })
    const chart = v.findComponent({ name: 'WorkflowDiagram' })
    expect(chart.props('unsaved')).toEqual(['new-1'])
    chart.vm.$emit('select-draft', 'new-1')
    await flushPromises()
    expect(v.emitted('draft-action')).toEqual([[
      { draft: 'new-1', model: { cellml_model_path: 'm.cellml' }, panel: 'uq' }]])
    chart.vm.$emit('discard-kept', 'new-1')
    expect(v.emitted('discard-kept')).toEqual([['new-1']])
  })

  it('a Simulate box dropped or clicked waits for its obs_data; a Sweep box opens its form', async () => {
    const addDraft = vi.fn().mockResolvedValueOnce('new-4').mockResolvedValueOnce('new-5')
    const makeSweep = vi.fn().mockResolvedValue('')
    const reductionCandidates = vi.fn().mockResolvedValue({ candidates: [] })
    const v = view({ editor: { addDraft, makeSweep, reductionCandidates }, studyHasParams: true,
      studyObsData: 'lv_obs_data.json', layout: { positions: {}, links: [], drafts: [
        { id: 'new-4', on_target: true, action: 'simulate' },
        { id: 'new-5', on_target: true, action: 'sweep' }] } })
    const chart = v.findComponent({ name: 'WorkflowDiagram' })
    chart.vm.$emit('add-draft', { onTarget: true, action: 'simulate' })
    await flushPromises()
    expect(v.emitted('draft-action')).toEqual([[{ draft: 'new-4', model: null, simulation: true }]])
    chart.vm.$emit('add-draft', { onTarget: true, action: 'sweep' })
    await flushPromises()
    expect(v.emitted('draft-action')[1]).toEqual([{ draft: 'new-5', model: null, sweep: true }])
    expect(sweepForm(v).props('draft')).toBe('new-5')
    expect(sweepForm(v).props('obsData')).toBe('lv_obs_data.json')
    // the form takes the params_for_id's bounds, and makes the step through the editor
    await sweepForm(v).props('load')()
    expect(reductionCandidates).toHaveBeenCalled()
    await sweepForm(v).props('save')({ draft: 'new-5', parameters: { 'm/a': { factors: [1, 2] } } })
    expect(makeSweep).toHaveBeenCalledWith({ draft: 'new-5', parameters: { 'm/a': { factors: [1, 2] } } })
    // its obs_data button opens the study's obs_data
    sweepForm(v).vm.$emit('edit-obs-data')
    expect(v.emitted('edit-obs-data')).toHaveLength(1)
    sweepForm(v).vm.$emit('close')
    await flushPromises()
    expect(sweepForm(v).props('draft')).toBe(null)
    // clicked later, each opens again
    chart.vm.$emit('select-draft', 'new-4')
    chart.vm.$emit('select-draft', 'new-5')
    await flushPromises()
    expect(v.emitted('draft-action').slice(2)).toEqual([
      [{ draft: 'new-4', model: null, simulation: true }], [{ draft: 'new-5', model: null, sweep: true }]])
    expect(sweepForm(v).props('draft')).toBe('new-5')
  })

  it('the waiting simulation opens the obs_data, or asks for one to be written', async () => {
    const v = view({ simulationDraft: 'new-2', studyHasObs: false })
    const button = v.find('[data-testid="workflow-simulation-edit-obs"]')
    expect(button.text()).toBe('Write its obs_data')
    await button.trigger('click')
    expect(v.emitted('edit-obs-data')).toHaveLength(1)
    await v.setProps({ studyHasObs: true })
    expect(v.find('[data-testid="workflow-simulation-edit-obs"]').text()).toBe('Open the obs_data')
  })
})

describe('WorkflowView: the boxes of values by origin', () => {
  const box = (id, title, names) => ({ id, title, mark: id, to: ['model'],
    values: names.map((name) => ({ name, value: 1, units: '', note: '', calibrated_by: [] })) })

  it('keeps the opened box open as an edit moves its values, and records through the editor', async () => {
    const setValueOrigin = vi.fn().mockResolvedValue('')
    const kinds = ['measured', 'set_by_hand']
    const v = view({ editor: { setValueOrigin }, origins: { editable: true, origins: kinds, boxes: [
      box('unrecorded', 'Origin not recorded', ['m/a', 'm/b'])] } })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('origin', 'unrecorded')
    await flushPromises()
    const detail = () => v.findComponent({ name: 'WorkflowEdgeDetail' })
    expect(detail().props('originKinds')).toEqual(kinds)
    await detail().props('saveOrigin')({ name: 'm/a', origin: 'set_by_hand' })
    expect(setValueOrigin).toHaveBeenCalledWith({ name: 'm/a', origin: 'set_by_hand' })
    // described again: m/a in its new box, the opened box read again by its id
    await v.setProps({ origins: { editable: true, origins: kinds, boxes: [
      box('set_by_hand', 'Values set by hand', ['m/a']), box('unrecorded', 'Origin not recorded', ['m/b'])] } })
    expect(detail().props('origin').values.map((r) => r.name)).toEqual(['m/b'])
    expect(detail().props('boxes').map((b) => b.id)).toEqual(['set_by_hand', 'unrecorded'])
    // its last value moved too: the box stays open, empty
    await v.setProps({ origins: { editable: true, origins: kinds, boxes: [
      box('set_by_hand', 'Values set by hand', ['m/a', 'm/b'])] } })
    expect(detail().props('origin')).toMatchObject({ id: 'unrecorded', title: 'Origin not recorded', values: [] })
    detail().vm.$emit('open-origin', 'set_by_hand')
    await flushPromises()
    expect(detail().props('origin').id).toBe('set_by_hand')
  })

  it('offers no edit when the target has no parameters file', async () => {
    const v = view({ editor: {}, origins: { editable: false, boxes: [box('unrecorded', 'Origin not recorded', ['m/a'])] } })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('origin', 'unrecorded')
    await flushPromises()
    expect(v.findComponent({ name: 'WorkflowEdgeDetail' }).props('originKinds')).toEqual([])
  })
})

describe('WorkflowView: New workflow (#479)', () => {
  const STEPS = [{ id: 'calibration-1' }, { id: 'mcmc-1', kind: 'uq', result_from: 'calibration-1' }]
  const LAYOUT = { positions: {}, links: [{ source: 'calibration-1', target: 'new-3', key: 'fixed_from' }],
    drafts: [{ id: 'new-3' }] }

  it('blanks the chart and says what happens next; Cancel shows the open workflow again', async () => {
    const v = view({ steps: STEPS, layout: LAYOUT, editing: 'calibration-1',
      workflowTarget: { cellml_model_path: 'lv.cellml' },
      figures: [{ id: 'fig' }], origins: { boxes: [{ id: 'given' }] } })
    const chart = () => v.findComponent({ name: 'WorkflowDiagram' })
    expect(chart().props('steps')).toEqual(STEPS)
    expect(v.find('[data-testid="workflow-new-blank"]').exists()).toBe(false)

    // "New workflow…" is one of the picker's actions
    v.findComponent({ name: 'Select' }).vm.$emit('update:modelValue', 'action:new')
    await v.vm.$nextTick()
    expect(v.emitted('new-workflow')).toEqual([[]])
    expect(v.emitted('open-workflow')).toBeUndefined()
    // the store sets the target; the view follows it
    await v.setProps({ target: { mode: 'new_workflow' } })
    expect(chart().props()).toMatchObject({ steps: [], layout: null, figures: [], origins: null,
      target: null, editing: null, busy: false })
    expect(v.find('[data-testid="workflow-new-blank"]').text())
      .toContain('put boxes on it with New step, or run a panel (Calibration, Sensitivity')

    await v.find('[data-testid="workflow-new-cancel"]').trigger('click')
    expect(v.emitted('cancel-new-workflow')).toEqual([[]])
    await v.setProps({ target: { mode: 'default' } })
    expect(chart().props('steps')).toEqual(STEPS)
    expect(chart().props('layout')).toEqual(LAYOUT)
    expect(chart().props('busy')).toBe(false)
    expect(v.find('[data-testid="workflow-new-blank"]').exists()).toBe(false)
  })

  it('a blank chart takes boxes from New step (#512) but runs nothing', async () => {
    const v = mount(WorkflowView, {
      props: { target: { mode: 'new_workflow' }, steps: STEPS, studyModel: 'lv' },
      global: { stubs: { ...stubs, WorkflowPanel: {
        props: ['runBlocked'],
        template: '<div :data-run-blocked="String(runBlocked)"><slot name="header" /><slot name="toolbar" /><slot name="steps" /></div>',
      } } },
    })
    expect(v.find('[data-testid="workflow-new-step"]').attributes('disabled')).toBeUndefined()
    expect(v.find('[data-run-blocked]').attributes('data-run-blocked')).toBe('true')
    // the dashed New step box on the chart opens the box menu, as the button does
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('choose-step')
    await v.vm.$nextTick()
    expect(v.findComponent({ name: 'WorkflowStepPrep' }).exists()).toBe(true)
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('choose-step')
    await v.vm.$nextTick()
    // the box menu offers the study's model, not the models of the workflow that is open
    const prep = v.findComponent({ name: 'WorkflowStepPrep' })
    expect(prep.exists()).toBe(true)
    expect(prep.props('workflow')).toEqual({ target: 'lv', steps: [] })
    await v.setProps({ target: { mode: 'default' } })
    expect(v.find('[data-run-blocked]').attributes('data-run-blocked')).toBe('false')
  })

  it('a new workflow with boxes but no step yet runs nothing (#512)', async () => {
    const v = mount(WorkflowView, {
      props: { target: { mode: 'default' }, steps: [] },
      attrs: { described: { loaded: true, empty: true, workflow: { steps: [] } } },
      global: { stubs: { ...stubs, WorkflowPanel: {
        props: ['runBlocked'],
        template: '<div :data-run-blocked="String(runBlocked)"><slot name="header" /><slot name="toolbar" /><slot name="steps" /></div>',
      } } },
    })
    expect(v.find('[data-run-blocked]').attributes('data-run-blocked')).toBe('true')
  })
})

describe('WorkflowView: Edit settings on a set step or a reduction chosen by hand (#517)', () => {
  it('opens its own form on the step, not a panel', async () => {
    const hand = { id: 'hand', kind: 'set', set: [{ parameter: 'm/a', value: 1, reason: 'r' }] }
    const keep = { id: 'keep', kind: 'reduction', settings: { param_reduction_options: {
      method: 'manual', parameters: ['m/a'], reason: 'r' } } }
    const v = view({ steps: [{ id: 'calibration-1' }, hand, keep], editor: {} })
    const chart = v.findComponent({ name: 'WorkflowDiagram' })
    chart.vm.$emit('edit-step', 'hand')
    await flushPromises()
    expect(v.findComponent({ name: 'WorkflowSetValuesForm' }).props('step')).toEqual(hand)
    chart.vm.$emit('edit-step', 'keep')
    await flushPromises()
    expect(v.findComponent({ name: 'WorkflowChooseParamsForm' }).props('step')).toEqual(keep)
    chart.vm.$emit('edit-step', 'calibration-1')
    await flushPromises()
    // an analysis step's settings are the Configure dialog's (App)
    expect(v.emitted('configure-step')).toEqual([['calibration-1']])
    expect(v.emitted('select-step')).toBeUndefined()
  })
})

describe('WorkflowView: an output step edited with its own form', () => {
  const STEPS = [{ id: 'calibration-1' },
    { id: 'run', kind: 'simulate', on_target: true, simulate: { outputs: ['m/x'] } },
    { id: 'scan', kind: 'sweep', on_target: true, sweep: { parameters: { 'm/a': { values: [1] } } } },
    { id: 'fig16', kind: 'figure', function: 'figures/mine.py:draw', inputs: {} }]
  const sweepForm = (v) => v.findComponent({ name: 'WorkflowSweepForm' })
  const figureForm = (v) => v.findComponent({ name: 'WorkflowFigureForm' })

  it("the step window's Change its settings opens an output step's form, an analysis step's dialog", async () => {
    const v = view({ steps: STEPS, editor: { makeSweep: vi.fn(), makeFigure: vi.fn() } })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('inspect', 'run')
    await flushPromises()
    v.findComponent({ name: 'WorkflowStepDetail' }).vm.$emit('select', 'run')
    await flushPromises()
    expect(sweepForm(v).props('step')).toEqual(STEPS[1])
    expect(v.findComponent({ name: 'WorkflowStepDetail' }).props('step')).toBe(null)
    expect(v.emitted('select-step')).toBeUndefined()
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('inspect', 'calibration-1')
    await flushPromises()
    v.findComponent({ name: 'WorkflowStepDetail' }).vm.$emit('select', 'calibration-1')
    expect(v.emitted('configure-step')).toEqual([['calibration-1']])
    expect(v.emitted('select-step')).toBeUndefined()
  })

  it("Edit settings (the box's menu) on a figure, simulate or sweep step opens its form; an analysis its dialog", async () => {
    const makeSweep = vi.fn().mockResolvedValue('')
    const makeFigure = vi.fn().mockResolvedValue('')
    const v = view({ steps: STEPS, editor: { makeSweep, makeFigure } })
    const chart = v.findComponent({ name: 'WorkflowDiagram' })

    chart.vm.$emit('select', 'fig16')
    await flushPromises()
    expect(figureForm(v).props('step')).toEqual(STEPS[3])
    expect(figureForm(v).props('draft')).toBe(null)
    expect(v.emitted('select-step')).toBeUndefined()
    await figureForm(v).props('save')({ stepId: 'fig16', function: 'f.py:g', inputs: {} })
    expect(makeFigure).toHaveBeenCalledWith({ stepId: 'fig16', function: 'f.py:g', inputs: {} })
    figureForm(v).vm.$emit('close')
    await flushPromises()
    expect(figureForm(v).props('step')).toBe(null)

    for (const id of ['run', 'scan']) {
      chart.vm.$emit('select', id)
      await flushPromises()
      expect(sweepForm(v).props('step')).toEqual(STEPS.find((s) => s.id === id))
      sweepForm(v).vm.$emit('close')
      await flushPromises()
      expect(sweepForm(v).props('step')).toBe(null)
    }
    expect(v.emitted('select-step')).toBeUndefined()

    // a calibration is set up in the Configure dialog (App), and no form here opens
    chart.vm.$emit('select', 'calibration-1')
    await flushPromises()
    expect(v.emitted('configure-step')).toEqual([['calibration-1']])
    expect(v.emitted('select-step')).toBeUndefined()
    expect(sweepForm(v).props('step')).toBe(null)
    expect(figureForm(v).props('step')).toBe(null)
  })

  it('editStep is the one entry: the chart can ask for it by event, and it is exposed', async () => {
    const v = view({ steps: STEPS })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('edit-step', 'scan')
    await flushPromises()
    expect(sweepForm(v).props('step').id).toBe('scan')
    expect(v.vm.editStep('fig16')).toBe('figure')
    expect(v.vm.editStep('calibration-1')).toBe(null)
    expect(v.emitted('configure-step')).toEqual([['calibration-1']])
  })

  it("Edit settings on a shared fit step opens its detail, where its ties are edited", async () => {
    const shared = { id: 'shared', kind: 'shared_fit',
                     parts: [{ id: 'a', obs_data: 'o.json', params_for_id: 'p.json' },
                             { id: 'b', obs_data: 'o.json', params_for_id: 'p.json' }] }
    const v = view({ steps: [...STEPS, shared] })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('edit-step', 'shared')
    await flushPromises()
    expect(v.findComponent({ name: 'WorkflowStepDetail' }).props('step')?.id).toBe('shared')
    expect(v.emitted('select-step')).toBeUndefined()
    expect(v.emitted('configure-step')).toBeUndefined()
  })
})

describe("WorkflowView: a step's dialog configures it", () => {
  it('hands the dialog what the Calibration panel has, and passes on what it asks for', async () => {
    const saveStepSettings = vi.fn()
    const calibrationDefaults = { methods: [{ value: 'CMA-ES' }] }
    const v = view({ steps: [{ id: 'calibration-1', settings: {} }], saveStepSettings,
      calibrationDefaults, adAvailable: true })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('inspect', 'calibration-1')
    await flushPromises()
    const dialog = v.findComponent({ name: 'WorkflowStepDetail' })
    expect(dialog.props('step').id).toBe('calibration-1')
    expect(dialog.props('saveSettings')).toBe(saveStepSettings)
    expect(dialog.props('calibrationDefaults')).toEqual(calibrationDefaults)
    expect(dialog.props('adAvailable')).toBe(true)
    dialog.vm.$emit('edit-input', { stepId: 'calibration-1', role: 'obs_data', preselect: [] })
    await flushPromises()
    expect(v.emitted('edit-input')).toEqual([[{ stepId: 'calibration-1', role: 'obs_data', preselect: [] }]])
  })
})

describe("WorkflowView: the chart's right-click menu", () => {
  it("runs a step alone or from it through the panel's own run, and renames in the inspect dialog", async () => {
    const run = vi.fn()
    const panel = { setup: () => ({ run }),
      template: '<div><slot name="steps" :run="run" :can-run="true" /></div>' }
    const steps = [{ id: 'calibration-1' }]
    const v = mount(WorkflowView, {
      props: { target: { mode: 'default' }, steps, renameStep: vi.fn() },
      global: { stubs: { ...stubs, WorkflowPanel: panel } },
    })
    const chart = v.findComponent({ name: 'WorkflowDiagram' })
    expect(chart.props('canRun')).toBe(true)
    expect(chart.props('canRename')).toBe(true)
    chart.vm.$emit('run-only', 'calibration-1')
    chart.vm.$emit('run-from', 'calibration-1')
    expect(run.mock.calls).toEqual([[{ only: 'calibration-1' }], [{ fromStep: 'calibration-1' }]])
    chart.vm.$emit('rename', 'calibration-1')
    await flushPromises()
    expect(v.findComponent({ name: 'WorkflowStepDetail' }).props('step')).toEqual(steps[0])
  })
})

describe('WorkflowView: running a step from its window', () => {
  it("runs through the panel's run, and closes the window to show the chart run", async () => {
    const run = vi.fn()
    const cancel = vi.fn()
    const v = mount(WorkflowView, {
      props: { target: { mode: 'default' }, steps: [{ id: 'fit' }] },
      global: { stubs: { ...stubs,
        WorkflowPanel: {
          setup: () => ({ run, cancel }),
          template: '<div><slot name="steps" :run="run" :can-run="true" :running="true" :cancel="cancel" /></div>',
        } } },
    })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('inspect', 'fit')
    await flushPromises()
    const detail = v.findComponent({ name: 'WorkflowStepDetail' })
    expect(detail.props('step')).toEqual({ id: 'fit' })
    expect(detail.props('canRun')).toBe(true)
    expect(detail.props('running')).toBe(true)
    detail.vm.$emit('cancel')
    expect(cancel).toHaveBeenCalled()
    detail.vm.$emit('run', { toStep: 'fit' })
    await flushPromises()
    expect(run).toHaveBeenCalledWith({ toStep: 'fit' })
    expect(detail.props('step')).toBe(null)
  })
})

describe('WorkflowView: copy and paste a step, and what a delete changes', () => {
  const steps = [{ id: 'calibration-1' }, { id: 'mcmc-1', kind: 'uq' }]

  it("the box's Copy pastes a copy; Ctrl+C then Ctrl+V on a selected box does too", async () => {
    const copyStep = vi.fn().mockResolvedValue('')
    const v = mount(WorkflowView, { attachTo: document.body, props: {
      target: { mode: 'default' }, steps, copyStep, selected: 'calibration-1' }, global: { stubs } })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('copy', 'mcmc-1')
    await flushPromises()
    expect(copyStep).toHaveBeenLastCalledWith('mcmc-1')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'c', ctrlKey: true }))
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'v', ctrlKey: true }))
    await flushPromises()
    expect(copyStep).toHaveBeenLastCalledWith('calibration-1')
    expect(copyStep).toHaveBeenCalledTimes(2)
    v.unmount()
    // unmounted, the keys do nothing
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'v', ctrlKey: true }))
    expect(copyStep).toHaveBeenCalledTimes(2)
  })

  it('a paste with nothing copied does nothing, and a refused copy says why', async () => {
    const copyStep = vi.fn().mockResolvedValue('CA says no')
    const v = mount(WorkflowView, { attachTo: document.body, props: {
      target: { mode: 'default' }, steps, copyStep }, global: { stubs } })
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'v', metaKey: true }))
    expect(copyStep).not.toHaveBeenCalled()
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('copy', 'calibration-1')
    await flushPromises()
    expect(v.find('[data-testid="workflow-edit-error"]').text()).toContain('CA says no')
    v.unmount()
  })

  it('the delete dialog names the parameters that revert and the steps that go', () => {
    const v = view({ steps, pendingDelete: { step: 'calibration-1', deleted: ['calibration-1'],
      dropped: [{ step: 'mcmc-1', key: 'result_from', from: 'calibration-1', parameters: ['alpha'] }] } })
    expect(v.find('[data-testid="workflow-delete-revert"]').text()).toBe(
      "mcmc-1 uses the model's own value for alpha (from calibration-1 until now).")
    expect(v.find('[data-testid="workflow-delete-also"]').exists()).toBe(false)
    expect(v.find('[data-testid="workflow-confirm-delete-yes"]').text()).toBe('Delete')
  })
})

describe('WorkflowView: going into a step (#467)', () => {
  const steps = [{ id: 'calib-1' }, { id: 'sobol-1', kind: 'sensitivity' }]

  it('a step double-clicked in the chart is opened, not inspected', async () => {
    const v = view({ steps })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('open', 'calib-1')
    await flushPromises()
    expect(v.emitted('open-step')).toEqual([['calib-1']])
    expect(v.findComponent({ name: 'WorkflowStepDetail' }).props('step')).toBe(null)
  })

  it('a real double-click (two clicks, then dblclick) asks once to open, and never to edit', async () => {
    const v = mount(WorkflowView, {
      props: { target: { mode: 'default' }, steps },
      global: { stubs: { ...stubs, WorkflowDiagram: false } },
    })
    const box = v.find('[data-testid="workflow-node-calib-1"]')
    await box.trigger('click')
    await box.trigger('click')
    await box.trigger('dblclick')
    expect(v.emitted('open-step')).toEqual([['calib-1']])
    expect(v.emitted('select-step')).toBeUndefined()
  })

  it('a step named in an origin is opened, not marked for editing', async () => {
    const v = view({ steps })
    v.findComponent({ name: 'WorkflowEdgeDetail' }).vm.$emit('step', 'calib-1')
    await flushPromises()
    expect(v.emitted('open-step')).toEqual([['calib-1']])
    expect(v.emitted('select-step')).toBeUndefined()
  })

  it("shows the details of the step asked for (the bar's Details)", () => {
    const v = view({ steps, inspect: 'sobol-1' })
    expect(v.findComponent({ name: 'WorkflowStepDetail' }).props('step')).toEqual(steps[1])
  })
})

describe('WorkflowView: copy follows the box last clicked', () => {
  it('Ctrl+C copies the box clicked in the chart, not the step being edited', async () => {
    const copyStep = vi.fn().mockResolvedValue('')
    const v = mount(WorkflowView, { attachTo: document.body, props: {
      target: { mode: 'default' }, steps: [{ id: 'calibration-1' }, { id: 'mcmc-1', kind: 'uq' }],
      copyStep, selected: 'calibration-1' }, global: { stubs } })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('pick', 'mcmc-1')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'c', ctrlKey: true }))
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'v', ctrlKey: true }))
    await flushPromises()
    expect(copyStep).toHaveBeenCalledWith('mcmc-1')
    v.unmount()
  })
})

describe('WorkflowView: New workflow blanks the menu run and paste too', () => {
  it('with New workflow chosen, the chart menu cannot run and Ctrl+V pastes nothing', async () => {
    const copyStep = vi.fn().mockResolvedValue('')
    const panel = { setup: () => ({ run: vi.fn() }),
      template: '<div><slot name="steps" :run="run" :can-run="true" /></div>' }
    const v = mount(WorkflowView, { attachTo: document.body, props: {
      target: { mode: 'default' }, steps: [{ id: 'calibration-1' }], copyStep },
      global: { stubs: { ...stubs, WorkflowPanel: panel } } })
    const chart = () => v.findComponent({ name: 'WorkflowDiagram' })
    expect(chart().props('canRun')).toBe(true)
    chart().vm.$emit('pick', 'calibration-1')
    // App hears of it too: the picked box is the left Step tab's step
    expect(v.emitted('pick')).toEqual([['calibration-1']])
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'c', ctrlKey: true }))
    await v.setProps({ target: { mode: 'new_workflow' } })
    expect(chart().props('canRun')).toBe(false)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'v', ctrlKey: true }))
    await flushPromises()
    expect(copyStep).not.toHaveBeenCalled()
    v.unmount()
  })
})

describe('WorkflowView: forms that open by themselves', () => {
  it('a model box placed on the chart asks straight away what it does', async () => {
    const model = { cellml_model_path: 'm.cellml' }
    const addDraft = vi.fn().mockResolvedValue('new-3')
    const v = view({ editor: { addDraft } })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('add-draft', { col: 0, row: 0, model })
    await flushPromises()
    expect(v.findComponent({ name: 'WorkflowDraftChoice' }).props('draft')).toEqual({ id: 'new-3', model })
  })

  it('an action box placed on the chart does not ask', async () => {
    const addDraft = vi.fn().mockResolvedValue('new-3')
    const v = view({ editor: { addDraft } })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('add-draft', { col: 0, row: 0, action: 'combine' })
    await flushPromises()
    expect(v.findComponent({ name: 'WorkflowDraftChoice' }).props('draft')).toBe(null)
  })

  it('Choose parameters opens its form once the study has a params_for_id, and only once', async () => {
    const form = (v) => v.findComponent({ name: 'WorkflowChooseParamsForm' })
    const v = view({ reductionDraft: 'new-2', studyHasParams: false })
    expect(form(v).props('draft')).toBe(null)
    await v.setProps({ studyHasParams: true })
    expect(form(v).props('draft')).toBe('new-2')
    form(v).vm.$emit('close')
    await v.setProps({ studyHasParams: false })
    await v.setProps({ studyHasParams: true })
    // closed, it stays closed: the waiting message's button opens it again
    expect(form(v).props('draft')).toBe(null)
    await v.find('[data-testid="workflow-reduction-choose"]').trigger('click')
    expect(form(v).props('draft')).toBe('new-2')
  })
})

describe('WorkflowView: action boxes open their forms', () => {
  const layout = (links = []) => ({ positions: {}, links,
    drafts: [{ id: 'new-1', action: 'combine' }, { id: 'new-0', action: 'combine' }] })
  const arrow = (source, target = 'new-1') => ({ source, target, key: 'combine_from' })

  it('a Set values by hand or Draw figures box placed opens its form', async () => {
    const addDraft = vi.fn().mockResolvedValueOnce('new-3').mockResolvedValueOnce('new-4')
    const v = view({ editor: { addDraft } })
    const chart = v.findComponent({ name: 'WorkflowDiagram' })
    chart.vm.$emit('add-draft', { col: 1, row: 0, action: 'set' })
    await flushPromises()
    expect(v.findComponent({ name: 'WorkflowSetValuesForm' }).props('draft')).toBe('new-3')
    chart.vm.$emit('add-draft', { col: 2, row: 0, action: 'figure' })
    await flushPromises()
    expect(v.findComponent({ name: 'WorkflowFigureForm' }).props('draft')).toBe('new-4')
  })

  it('a Choose a parameter set by cost box opens its form when its second input is drawn', async () => {
    const form = (v) => v.findComponent({ name: 'WorkflowCombineForm' })
    // new-0 had two inputs already when the workflow opened: it stays shut
    const v = view({ layout: layout([arrow('a', 'new-0'), arrow('b', 'new-0')]) })
    await v.setProps({ layout: layout([arrow('a', 'new-0'), arrow('b', 'new-0'), arrow('calibration-1')]) })
    expect(form(v).props('draft')).toBe(null)
    await v.setProps({ layout: layout([arrow('a', 'new-0'), arrow('b', 'new-0'), arrow('calibration-1'),
      arrow('calibration-2')]) })
    expect(form(v).props('draft')).toBe('new-1')
    expect(form(v).props('inputs')).toEqual(['calibration-1', 'calibration-2'])
  })
})

describe('WorkflowView: Fit calibrations together', () => {
  const part = (source) => ({ source, target: 'new-5', key: 'parts' })
  const layout = (links = []) => ({ positions: {}, links, drafts: [{ id: 'new-5', action: 'shared_fit' }] })

  it('opens its form when its second calibration is drawn, and makes the step through the editor', async () => {
    const form = (v) => v.findComponent({ name: 'WorkflowSharedFitMakeForm' })
    const makeSharedFit = vi.fn().mockResolvedValue('')
    const v = view({ layout: layout(), editor: { makeSharedFit } })
    await v.setProps({ layout: layout([part('kir')]) })
    expect(form(v).props('draft')).toBe(null)
    await v.setProps({ layout: layout([part('kir'), part('katp')]) })
    expect(form(v).props('draft')).toBe('new-5')
    expect(form(v).props('inputs')).toEqual(['kir', 'katp'])
    expect(await form(v).props('save')({ draft: 'new-5' })).toBe('')
    expect(makeSharedFit).toHaveBeenCalledWith({ draft: 'new-5' })
  })

  it("tells the arrow editor the box is one, so it offers 'a part of one shared fit'", () => {
    const v = view({ layout: layout() })
    const steps = v.findComponent({ name: 'WorkflowLinkEditor' }).props('steps')
    expect(steps.find((s) => s.id === 'new-5')).toMatchObject({ draft: true, action: 'shared_fit' })
  })
})

describe('WorkflowView: Calibrate these', () => {
  it("an orange box's Calibrate these goes through the editor, its refusal shown", async () => {
    const calibrateReduction = vi.fn().mockResolvedValueOnce('').mockResolvedValueOnce('no model')
    const v = view({ editor: { calibrateReduction } })
    const chart = v.findComponent({ name: 'WorkflowDiagram' })
    chart.vm.$emit('calibrate-reduction', 'keep')
    await flushPromises()
    expect(calibrateReduction).toHaveBeenCalledWith('keep')
    expect(v.find('[data-testid="workflow-edit-error"]').exists()).toBe(false)
    chart.vm.$emit('calibrate-reduction', 'keep')
    await flushPromises()
    expect(v.find('[data-testid="workflow-edit-error"]').text()).toContain('no model')
  })

  it('Make the step and calibrate makes the reduction, then a calibration of it', async () => {
    const chooseParameters = vi.fn().mockResolvedValue('')
    const calibrateReduction = vi.fn().mockResolvedValue('')
    const v = view({ editor: { chooseParameters, calibrateReduction }, reductionDraft: 'new-2',
      studyHasParams: true })
    const form = v.findComponent({ name: 'WorkflowChooseParamsForm' })
    const why = await form.props('save')({ draft: 'new-2', stepId: null, parameters: ['m/a'],
      reason: 'x', calibrate: true })
    expect(why).toBe('')
    expect(chooseParameters).toHaveBeenCalled()
    expect(calibrateReduction).toHaveBeenCalledWith('new-2')
    expect(v.emitted('reduction-made')).toEqual([[]])
    // a plain save makes no calibration
    await form.props('save')({ draft: null, stepId: 'keep', parameters: ['m/a'], reason: 'x' })
    expect(calibrateReduction).toHaveBeenCalledTimes(1)
  })
})

describe('WorkflowView: the picked step\'s views', () => {
  it("a box picked on the chart offers its Output plots, Progress, Analysis and details", async () => {
    const steps = [{ id: 'calibration-3' }, { id: 'hand', kind: 'set', set: [] }]
    const v = mount(WorkflowView, {
      props: { target: { mode: 'default' }, steps, states: { 'calibration-3': 'running' } },
      // the chart's row above it carries the view's tools for the picked step
      global: { stubs: { ...stubs, WorkflowDiagram: { name: 'WorkflowDiagram', template: '<div><slot name="bar" /></div>' } } },
    })
    // nothing until a step is picked
    expect(v.find('[data-testid="workflow-picked-bar"]').exists()).toBe(false)
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('pick', 'calibration-3')
    await flushPromises()
    // the bar acts on the picked box, which the chart marks: it does not name it again
    expect(v.find('[data-testid="workflow-picked-bar"]').text()).not.toContain('calibration-3')
    await v.find('[data-testid="workflow-picked-progress"]').trigger('click')
    await v.find('[data-testid="workflow-picked-analysis"]').trigger('click')
    expect(v.emitted('open-step')).toEqual([['calibration-3', 'progress'], ['calibration-3', 'analysis']])
    await v.find('[data-testid="workflow-picked-details"]').trigger('click')
    expect(v.findComponent({ name: 'WorkflowStepDetail' }).props('step')).toEqual(steps[0])
    // a set step has no plots of its own: only its details
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('pick', 'hand')
    await flushPromises()
    expect(v.find('[data-testid="workflow-picked-progress"]').exists()).toBe(false)
    expect(v.find('[data-testid="workflow-picked-details"]').exists()).toBe(true)
  })
})

describe('WorkflowView: the colour key', () => {
  it("sits in the chart's corner overlay, not in a strip below it", async () => {
    const v = mount(WorkflowView, {
      props: { target: { mode: 'default' }, steps: [{ id: 'calibration-3' }], described: { loaded: true } },
      global: { stubs: { ...stubs, WorkflowDiagram: { name: 'WorkflowDiagram',
        template: '<div data-testid="chart"><slot name="overlay" /></div>' } } },
    })
    v.findComponent({ name: 'WorkflowDiagram' }).vm.$emit('key', ['cal'])
    await flushPromises()
    expect(v.find('[data-testid="chart"] [data-testid="workflow-key"]').exists()).toBe(true)
    expect(v.findAll('[data-testid="workflow-key"]')).toHaveLength(1)
  })
})

describe('WorkflowView: New workflow in the bottom-right corner', () => {
  const corner = (props) => mount(WorkflowView, {
    props: { target: { mode: 'default' }, steps: [{ id: 'calibration-3' }], ...props },
    global: { stubs: { ...stubs, WorkflowDiagram: { name: 'WorkflowDiagram',
      template: '<div data-testid="chart"><slot name="corner" /></div>' } } },
  })

  it('starts a blank chart, as the picker\'s New workflow does', async () => {
    const v = corner({ described: { loaded: true } })
    const btn = v.find('[data-testid="chart"] [data-testid="workflow-new-corner"]')
    expect(btn.text()).toBe('New workflow')
    await btn.trigger('click')
    expect(v.emitted('new-workflow')).toEqual([[]])
  })

  it('is not shown with no workflow loaded, or on the blank chart already', async () => {
    expect(corner({ described: { loaded: false } }).find('[data-testid="workflow-new-corner"]').exists()).toBe(false)
    const blank = corner({ described: { loaded: true }, target: { mode: 'new_workflow' } })
    expect(blank.find('[data-testid="workflow-new-corner"]').exists()).toBe(false)
  })
})

describe('WorkflowView: the workflow picker and Open', () => {
  it('opens a picked workflow or starts one; Open ▾ opens one from elsewhere', async () => {
    const file = { openFile: vi.fn(), upload: vi.fn(), history: vi.fn() }
    const v = mount(WorkflowView, {
      props: { target: { mode: 'default' }, openPath: '/w/a.json',
        workflows: [{ path: '/w/a.json', name: 'a', steps: [] }, { path: '/w/b.json', name: 'b', steps: [] }] },
      global: { stubs: { ...stubs, WorkflowPanel: {
        setup: () => ({ file }),
        template: '<div><slot name="header" v-bind="file" /></div>',
      } } },
      attachTo: document.body,
    })
    const pick = () => v.findComponent({ name: 'Select' })
    expect((pick().props('options') ?? pick().vm.$attrs.options).map((o) => o.value)).toEqual([
      '/w/a.json', '/w/b.json', 'action:new'])
    pick().vm.$emit('update:modelValue', '/w/b.json')
    pick().vm.$emit('update:modelValue', '/w/a.json')
    expect(v.emitted('open-workflow')).toEqual([['/w/b.json']])
    for (const id of ['workflow-open-path', 'workflow-upload-pick', 'workflow-reopen-run']) {
      expect(v.find(`[data-testid="${id}"]`).exists()).toBe(false)
      await v.find('[data-testid="workflow-open-menu"]').trigger('click')
      await v.find(`[data-testid="${id}"]`).trigger('click')
      // each closes the menu
      expect(v.find(`[data-testid="${id}"]`).exists()).toBe(false)
    }
    expect(file.openFile).toHaveBeenCalledTimes(1)
    expect(file.upload).toHaveBeenCalledTimes(1)
    expect(file.history).toHaveBeenCalledTimes(1)
    // a click elsewhere closes it too
    await v.find('[data-testid="workflow-open-menu"]').trigger('click')
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await v.vm.$nextTick()
    expect(v.find('[data-testid="workflow-open-path"]').exists()).toBe(false)
    v.unmount()
  })
})

describe("WorkflowView: an arrow's Remove", () => {
  const diagramStub = { emits: ['remove-edge'], template: '<div data-testid="diagram" />' }
  const mountView = (props) => mount(WorkflowView, {
    props: { target: { mode: 'default' }, ...props },
    global: { stubs: { ...stubs, WorkflowDiagram: diagramStub } },
  })

  it('asks first, listing what the arrow passes, then stops each through the editor', async () => {
    const unlink = vi.fn().mockResolvedValue('')
    const v = mountView({ editor: { unlink } })
    v.findComponent(diagramStub).vm.$emit('remove-edge',
      { source: 'calibration-1', target: 'mcmc-1', keys: ['priors_from', 'start_from'] })
    await flushPromises()
    const ask = v.find('[data-testid="workflow-confirm-unlink"]')
    expect(ask.text()).toContain('calibration-1 → mcmc-1')
    expect(v.find('[data-testid="workflow-unlink-keys"]').text()).toBe('a prior, a start point')
    expect(unlink).not.toHaveBeenCalled()
    await v.find('[data-testid="workflow-confirm-unlink-yes"]').trigger('click')
    await flushPromises()
    expect(unlink.mock.calls).toEqual([
      [{ source: 'calibration-1', target: 'mcmc-1', key: 'priors_from' }],
      [{ source: 'calibration-1', target: 'mcmc-1', key: 'start_from' }],
    ])
    expect(v.find('[data-testid="workflow-confirm-unlink"]').exists()).toBe(false)
    expect(v.find('[data-testid="workflow-edit-error"]').exists()).toBe(false)
  })

  it('removes nothing when cancelled, and stops at a refusal, showing why', async () => {
    const unlink = vi.fn().mockResolvedValue('mcmc-1 needs a start point')
    const v = mountView({ editor: { unlink } })
    const arrow = { source: 'a', target: 'b', keys: ['start_from', 'fixed_from'] }
    v.findComponent(diagramStub).vm.$emit('remove-edge', arrow)
    await flushPromises()
    await v.find('[data-testid="workflow-confirm-unlink-no"]').trigger('click')
    expect(v.find('[data-testid="workflow-confirm-unlink"]').exists()).toBe(false)
    expect(unlink).not.toHaveBeenCalled()
    v.findComponent(diagramStub).vm.$emit('remove-edge', arrow)
    await flushPromises()
    await v.find('[data-testid="workflow-confirm-unlink-yes"]').trigger('click')
    await flushPromises()
    expect(unlink).toHaveBeenCalledTimes(1)
    expect(v.find('[data-testid="workflow-edit-error"]').text()).toContain('needs a start point')
  })

  it('cannot remove while busy', async () => {
    const v = mountView({ editor: { unlink: vi.fn() }, busy: true })
    v.findComponent(diagramStub).vm.$emit('remove-edge', { source: 'a', target: 'b', keys: ['start_from'] })
    await flushPromises()
    expect(v.find('[data-testid="workflow-confirm-unlink-yes"]').attributes('disabled')).toBeDefined()
  })
})

describe('WorkflowView: what it is waiting on (#585)', () => {
  it('says it over the chart, and dims the chart a workflow opening replaces', () => {
    const quiet = view({})
    expect(quiet.find('[data-testid="workflow-activity"]').exists()).toBe(false)

    const loading = view({ activity: 'Loading the target: building its model…' })
    expect(loading.find('[data-testid="workflow-activity"]').text())
      .toBe('Loading the target: building its model…')
    expect(loading.find('workflow-diagram-stub').classes()).not.toContain('wv-dimmed')

    const opening = view({ activity: 'Opening enterocyte…', opening: true })
    expect(opening.find('workflow-diagram-stub').classes()).toContain('wv-dimmed')
  })
})
