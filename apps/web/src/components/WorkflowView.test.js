import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import WorkflowView from './WorkflowView.vue'

const ButtonStub = {
  props: ['label', 'disabled'],
  emits: ['click'],
  template: '<button v-bind="$attrs" :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>',
}
const stubs = {
  WorkflowPanel: { template: '<div><slot name="header" /><slot name="steps" /></div>' },
  WorkflowDiagram: true,
  WorkflowEdgeDetail: true,
  WorkflowStepDetail: true,
  WorkflowLinkEditor: true,
  WorkflowDraftChoice: true,
  WorkflowSetValuesForm: true,
  WorkflowSweepForm: true,
  WorkflowStepPrep: true,
  Select: true,
  Message: { template: '<div v-bind="$attrs"><slot /></div>' },
  Button: ButtonStub,
}

function view(props) {
  return mount(WorkflowView, { props: { target: { mode: 'default' }, ...props }, global: { stubs } })
}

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

    await v.find('[data-testid="workflow-new"]').trigger('click')
    expect(v.emitted('new-workflow')).toEqual([[]])
    // the store sets the target; the view follows it
    await v.setProps({ target: { mode: 'new_workflow' } })
    expect(chart().props()).toMatchObject({ steps: [], layout: null, figures: [], origins: null,
      target: null, editing: null, busy: true })
    expect(v.find('[data-testid="workflow-new-blank"]').text())
      .toContain('run a panel (Calibration, Sensitivity, Uncertainty')

    await v.find('[data-testid="workflow-new-cancel"]').trigger('click')
    expect(v.emitted('cancel-new-workflow')).toEqual([[]])
    await v.setProps({ target: { mode: 'default' } })
    expect(chart().props('steps')).toEqual(STEPS)
    expect(chart().props('layout')).toEqual(LAYOUT)
    expect(chart().props('busy')).toBe(false)
    expect(v.find('[data-testid="workflow-new-blank"]').exists()).toBe(false)
  })

  it('nothing acts on the open workflow while the chart is blank: no New step, no run', async () => {
    const v = mount(WorkflowView, {
      props: { target: { mode: 'new_workflow' }, steps: STEPS },
      global: { stubs: { ...stubs, WorkflowPanel: {
        props: ['runBlocked'],
        template: '<div :data-run-blocked="String(runBlocked)"><slot name="header" /><slot name="steps" /></div>',
      } } },
    })
    expect(v.find('[data-testid="workflow-new-step"]').attributes('disabled')).toBeDefined()
    expect(v.find('[data-run-blocked]').attributes('data-run-blocked')).toBe('true')
    await v.setProps({ target: { mode: 'default' } })
    expect(v.find('[data-testid="workflow-new-step"]').attributes('disabled')).toBeUndefined()
    expect(v.find('[data-run-blocked]').attributes('data-run-blocked')).toBe('false')
  })
})
