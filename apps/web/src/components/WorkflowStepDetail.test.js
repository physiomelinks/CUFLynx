import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import WorkflowStepDetail from './WorkflowStepDetail.vue'
import CalibrationSettingsForm from './CalibrationSettingsForm.vue'

const DialogStub = {
  props: ['visible', 'header'],
  template: '<div v-if="visible"><h2>{{ header }}</h2><slot /><slot name="footer" /></div>',
}
const ButtonStub = {
  props: ['label', 'disabled'],
  emits: ['click'],
  template: '<button v-bind="$attrs" :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>',
}

const steps = [
  { id: 'sliders-1', kind: 'set', point: true, set: [{ parameter: 'm/a', value: 2, reason: 'slider values in CUFLynx' }] },
  { id: 'calibration-1', start_from: 'sliders-1', obs_data: '../../inputs/obs_data/s/o.json',
    params_for_id: '../../inputs/params_for_id/s/p.json',
    settings: { param_id_method: 'CMA-ES', optimiser_options: { num_calls_to_function: 30 } } },
]

function detail(step, extra = {}) {
  return mount(WorkflowStepDetail, {
    props: { step, steps, detail: { viewable: true, calibrates: [{ model_name: 'm/a' }] },
             result: { status: 'done', best_cost: 0.25, duration_s: 9.4, finished: '2026-11-18T12:00' },
             state: 'done', ...extra },
    global: { stubs: { Dialog: DialogStub, Button: ButtonStub, Select: true, InputNumber: true,
      InputText: true, Checkbox: true } },
  })
}

describe('WorkflowStepDetail', () => {
  it('lists a shared fit step\'s parts and edits its shared constants in place', () => {
    const shared = { id: 'shared', kind: 'shared_fit', tie: [['A/k', 'B/k']],
                     parts: [{ id: 'a', model: 'a.cellml', obs_data: 'a_obs.json', params_for_id: 'a_p.json' },
                             { id: 'b', obs_data: 'b_obs.json', params_for_id: 'b_p.json' }] }
    const saveSharedFit = vi.fn(async () => '')
    const d = detail(shared, { saveSharedFit, detail: { viewable: false },
                               described: { plan: { steps: [] } } })
    expect(d.text()).toContain('one shared fit')
    expect(d.find('.sd-origin').text()).toMatch(/· shared fit$/)
    expect(d.find('[data-testid="workflow-step-detail-part-a"]').text()).toContain('a_obs.json')
    expect(d.find('[data-testid="workflow-step-detail-part-b"]').text()).toContain('the target')
    expect(d.find('[data-testid="workflow-step-detail-tie"]').text()).toBe('A/k = B/k')
    expect(d.find('[data-testid="workflow-shared-fit"]').exists()).toBe(true)
    // no model or data of its own: its parts have them
    expect(d.findAll('dt').map((t) => t.text())).not.toContain('obs_data')
    expect(d.findAll('dt').map((t) => t.text())).not.toContain('Model')
    expect(d.find('.sd-settings').exists()).toBe(false)
  })

  it('shows what set the values, the data, what it takes from, the result and settings', () => {
    const d = detail(steps[1])
    const text = d.text()
    expect(text).toContain('Step calibration-1')
    expect(text).toContain('Calibrated: an optimiser fits these values')
    expect(text).toContain('../../inputs/obs_data/s/o.json')
    expect(text).toContain('start_from sliders-1')
    expect(d.find('[data-testid="workflow-step-detail-result"]').text()).toContain('cost 0.250000')
    expect(text).toContain('"num_calls_to_function": 30')
  })

  it('runs the step alone, up to it, or from it', async () => {
    const d = detail(steps[1], { canRun: true })
    for (const id of ['only', 'to', 'from']) {
      await d.find(`[data-testid="workflow-step-run-${id}"]`).trigger('click')
    }
    expect(d.emitted('run').map(([w]) => w)).toEqual([
      { only: 'calibration-1' }, { toStep: 'calibration-1' }, { fromStep: 'calibration-1' }])
    expect(d.find('[data-testid="workflow-step-cancel"]').exists()).toBe(false)
  })

  it('cannot start a run while one runs, and can cancel it', async () => {
    const d = detail(steps[1], { canRun: false, running: true })
    expect(d.find('[data-testid="workflow-step-run-only"]').attributes('disabled')).toBeDefined()
    await d.find('[data-testid="workflow-step-cancel"]').trigger('click')
    expect(d.emitted('cancel')).toHaveLength(1)
  })

  it('changes the settings, opens the model, or deletes', async () => {
    const d = detail(steps[1])
    await d.find('[data-testid="workflow-step-detail-edit"]').trigger('click')
    await d.find('[data-testid="workflow-step-detail-open"]').trigger('click')
    await d.find('[data-testid="workflow-step-detail-delete"]').trigger('click')
    expect(d.emitted('select')).toEqual([['calibration-1']])
    expect(d.emitted('open-view')).toEqual([['calibration-1']])
    expect(d.emitted('delete')).toEqual([['calibration-1']])
  })

  it('renames the step, and says why when the name is refused', async () => {
    const rename = vi.fn().mockResolvedValueOnce("another step is already called 'sliders-1'")
      .mockResolvedValueOnce('')
    const d = detail(steps[1], { rename })
    const input = d.find('[data-testid="workflow-step-rename-input"]')
    expect(input.element.value).toBe('calibration-1')
    // unchanged: nothing to rename
    expect(d.find('[data-testid="workflow-step-rename"]').attributes('disabled')).toBeDefined()
    await input.setValue('sliders-1')
    await d.find('form').trigger('submit')
    await flushPromises()
    expect(rename).toHaveBeenLastCalledWith('calibration-1', 'sliders-1')
    expect(d.find('[data-testid="workflow-step-rename-error"]').text()).toContain('already called')
    await input.setValue(' fit_lv ')
    await d.find('form').trigger('submit')
    await flushPromises()
    expect(rename).toHaveBeenLastCalledWith('calibration-1', 'fit_lv')
    expect(d.find('[data-testid="workflow-step-rename-error"]').exists()).toBe(false)
  })

  describe("a calibration step's settings, configured here", () => {
    const calibrationDefaults = {
      methods: [
        { value: 'genetic_algorithm', label: 'GA', options: [
          { name: 'num_calls_to_function', type: 'int', default: 100 }] },
        { value: 'CMA-ES', label: 'CMA-ES', options: [
          { name: 'num_calls_to_function', type: 'int', default: 100 },
          { name: 'sigma0', type: 'float', default: 0.3 }] },
      ],
    }
    const configured = (extra = {}) => detail(steps[1], {
      saveSettings: vi.fn().mockResolvedValue(''), calibrationDefaults,
      described: { workflow: { steps } }, ...extra })
    const form = (d) => d.findComponent(CalibrationSettingsForm)

    it('shows the form seeded from the step, not the raw settings', () => {
      const d = configured()
      expect(d.find('[data-testid="workflow-step-config"]').exists()).toBe(true)
      expect(d.find('.sd-settings').exists()).toBe(false)
      expect(form(d).vm.buildSettings()).toMatchObject({
        param_id_method: 'CMA-ES', num_calls_to_function: 30, sigma0: 0.3 })
      // where it starts is the arrow from sliders-1, not a setting here
      expect(d.find('[data-testid="calib-start-from"]').exists()).toBe(false)
    })

    it('Save posts the settings as the form has them, and runs nothing', async () => {
      const saveSettings = vi.fn().mockResolvedValue('')
      const d = configured({ saveSettings })
      form(d).vm.applySettings({ num_calls_to_function: 250 })
      await d.vm.$nextTick()
      await d.find('[data-testid="workflow-step-save"]').trigger('click')
      await flushPromises()
      expect(saveSettings).toHaveBeenCalledWith('calibration-1', expect.objectContaining({
        param_id_method: 'CMA-ES', num_calls_to_function: 250, sigma0: 0.3, DEBUG: false }))
      expect(d.emitted('run')).toBeFalsy()
    })

    it("Save & run saves, then runs from the step; a refusal says why and runs nothing", async () => {
      const saveSettings = vi.fn().mockResolvedValueOnce('CA says no').mockResolvedValueOnce('')
      const d = configured({ saveSettings })
      await d.find('[data-testid="workflow-step-save-run"]').trigger('click')
      await flushPromises()
      expect(d.find('[data-testid="workflow-step-save-error"]').text()).toBe('CA says no')
      expect(d.emitted('run')).toBeFalsy()
      await d.find('[data-testid="workflow-step-save-run"]').trigger('click')
      await flushPromises()
      expect(saveSettings).toHaveBeenCalledTimes(2)
      expect(d.emitted('run')).toEqual([[{ fromStep: 'calibration-1' }]])
    })

    it('edits its obs_data in the protocol editor, and takes a params_for_id file', async () => {
      const d = configured()
      await d.find('[data-testid="workflow-step-edit-obs"]').trigger('click')
      expect(d.emitted('edit-input')).toEqual([[
        { stepId: 'calibration-1', role: 'obs_data', preselect: [] }]])
      const input = d.find('[data-testid="workflow-step-params-file"]')
      const file = new File(['{}'], 'p.json')
      Object.defineProperty(input.element, 'files', { value: [file] })
      await input.trigger('change')
      expect(d.emitted('pick-input')).toEqual([[
        { stepId: 'calibration-1', role: 'params_for_id', file }]])
      // the same row's Edit sets the step up again (its Configure dialog)
      await d.find('[data-testid="workflow-step-edit-params"]').trigger('click')
      expect(d.emitted('select')).toEqual([['calibration-1']])
      // Change… on the obs_data row takes a file too
      const obs = d.find('[data-testid="workflow-step-obs-file"]')
      const obsFile = new File(['{}'], 'o.json')
      Object.defineProperty(obs.element, 'files', { value: [obsFile] })
      await obs.trigger('change')
      expect(d.emitted('pick-input')[1]).toEqual([{ stepId: 'calibration-1', role: 'obs_data', file: obsFile }])
      // both rows carry their buttons
      expect(d.find('[data-testid="workflow-step-change-obs"]').exists()).toBe(true)
      expect(d.find('[data-testid="workflow-step-change-params"]').exists()).toBe(true)
    })

    it('a step with an analytic gradient keeps it, rather than saving FD', () => {
      const grad = { value: 'sp_minimize', label: 'GD', gradient_based: true, options: [] }
      const step = { ...steps[1], settings: { param_id_method: 'sp_minimize', do_ad: true } }
      const d = detail(step, { saveSettings: vi.fn(), described: { workflow: { steps } },
        calibrationDefaults: { methods: [grad] },
        gradientSources: [{ value: 'FD', label: 'FD' }, { value: 'FSA', label: 'FSA' }] })
      expect(form(d).vm.buildSettings().gradient_method).toBe('FSA')
    })

    it('other kinds keep the raw settings', () => {
      const d = detail(steps[0], { saveSettings: vi.fn(), calibrationDefaults })
      expect(d.find('[data-testid="workflow-step-config"]').exists()).toBe(false)
    })
  })

  it('a set step lists its values and has no panel to change them in', () => {
    const d = detail(steps[0])
    expect(d.text()).toContain('Set by hand')
    expect(d.text()).toContain('A point only: not merged into the target.')
    expect(d.find('[data-testid="workflow-step-detail-edit"]').exists()).toBe(false)
  })

  it('a figure step shows its function, what it reads and what it drew, and no model', () => {
    const fig = { id: 'traces', kind: 'figure', function: 'figures/standard_figures.py:sweep_traces',
                  inputs: { sweep: { sweep: 'run' } } }
    const d = detail(fig, { detail: { viewable: false }, result: { status: 'done',
      finished: 't1', figures: ['figure/traces_exp_0.png', 'figure/scores.csv'] } })
    expect(d.text()).toContain("Figures drawn from other steps' results")
    expect(d.text()).not.toContain('Model')
    expect(d.find('[data-testid="workflow-step-detail-inputs"]').text()).toBe('sweep ← sweep of run')
    const drawn = d.find('[data-testid="workflow-step-detail-figures"]')
    expect(drawn.find('img').attributes('src')).toContain('name=figure%2Ftraces_exp_0.png')
    expect(drawn.text()).toContain('scores.csv')
    expect(d.find('[data-testid="workflow-step-detail-open"]').exists()).toBe(false)
  })
})

describe('WorkflowStepDetail: the bounds a step fits within', () => {
  it("reads its own params_for_id's bounds, and names steps sharing the file", async () => {
    const doc = { version: 1, params: [{ targets: ['ip/K__OC'], min: 0.0001, max: 1000000 }] }
    const readInput = vi.fn(async () => ({ path: 'p.json', content: JSON.stringify(doc) }))
    const uq = { id: 'mcmc-1', kind: 'uq', params_for_id: steps[1].params_for_id }
    const d = mount(WorkflowStepDetail, {
      props: { step: steps[1], steps: [...steps, uq], readInput, state: 'done' },
      global: { stubs: { Dialog: DialogStub, Button: ButtonStub, Select: true, InputNumber: true,
        InputText: true, Checkbox: true } },
    })
    await flushPromises()
    expect(readInput).toHaveBeenCalledWith('calibration-1', 'params_for_id')
    expect(d.find('[data-testid="workflow-step-bounds"]').text()).toContain('K__OC 0.0001 … 1000000')
    expect(d.find('[data-testid="workflow-step-shared"]').text()).toContain('mcmc-1')
  })
})
