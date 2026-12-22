import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import WorkflowStepConfigure from './WorkflowStepConfigure.vue'

const ButtonStub = {
  props: ['label', 'disabled', 'loading'],
  emits: ['click'],
  template: '<button v-bind="$attrs" :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>',
}
// each form, as the dialog uses it: its settings built on Save
const form = (name, built) => ({
  name, props: { defaults: Object, forStep: Boolean, initial: Object },
  methods: { buildSettings: () => built },
  template: `<div data-testid="form-${name}" :data-for-step="forStep" />`,
})
const stubs = {
  Dialog: { props: ['visible', 'header'], template: '<div v-if="visible"><h3>{{ header }}</h3><slot /><slot name="footer" /></div>' },
  Button: ButtonStub,
  Select: { props: ['modelValue', 'options'], emits: ['update:modelValue'],
    template: '<select v-bind="$attrs" :value="modelValue" @change="$emit(\'update:modelValue\', $event.target.value)"><option v-for="o in options" :key="o.value" :value="o.value">{{ o.label }}</option></select>' },
  CalibrationSettingsForm: form('calibration', { param_id_method: 'CMA-ES' }),
  SensitivitySettingsForm: form('sensitivity', { method: 'sobol' }),
  UQSettingsForm: form('uq', { method: 'mcmc' }),
  EmulatorSettingsForm: form('emulation', {}),
  IASettingsForm: form('identifiability', { method: 'laplace' }),
  ReductionSettingsForm: form('reduction', { source: 'sobol_first' }),
}

function dialog(props) {
  return mount(WorkflowStepConfigure, {
    props: { box: null, save: vi.fn(async () => ''), ...props },
    global: { stubs },
  })
}

describe('WorkflowStepConfigure', () => {
  it("shows a box's calibration form as a step's, what it takes and its arrows", () => {
    const d = dialog({
      box: { id: 'new-2', form: 'calibration', mode: 'draft', tab: 'calibration' },
      inputs: { obsData: 'obs.json', params: 'p.json' },
      arrows: [{ key: 'start_from', source: 'calibration-1' }],
    })
    expect(d.text()).toContain('Set up new-2: Calibration')
    expect(d.find('[data-testid="form-calibration"]').attributes('data-for-step')).toBe('true')
    expect(d.find('[data-testid="workflow-configure-inputs"]').text()).toContain('obs.json')
    expect(d.find('[data-testid="workflow-configure-arrow-start_from"]').text())
      .toContain('starts from calibration-1')
    expect(d.text()).toContain('Run workflow')
  })

  it('names the orange box it fits instead of the params_for_id', () => {
    const d = dialog({
      box: { id: 'new-2', form: 'calibration', mode: 'draft' },
      inputs: { obsData: 'obs.json', params: 'p.json',
        fits: { from: 'new-1', parameters: ['instance_parameters/K__OC'] } },
    })
    expect(d.find('[data-testid="workflow-configure-fits"]').text())
      .toBe('only K__OC, chosen in new-1')
    expect(d.find('[data-testid="workflow-configure-params"]').exists()).toBe(false)
  })

  it('Save sends the form and its start point, not running; Save and run now runs', async () => {
    const save = vi.fn(async () => '')
    const d = dialog({ box: { id: 'new-2', form: 'calibration', mode: 'draft' }, save })
    await d.find('[data-testid="workflow-configure-start"]').setValue('current')
    await d.find('[data-testid="workflow-configure-save"]').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith({ form: 'calibration', run: false, fit: null,
      settings: { param_id_method: 'CMA-ES', start_from: 'current' } })
    expect(d.emitted('close')).toHaveLength(1)
    await d.find('[data-testid="workflow-configure-run"]').trigger('click')
    await flushPromises()
    expect(save.mock.calls[1][0].run).toBe(true)
  })

  it("asks for a start-point arrow when it continues a best fit and none is drawn", async () => {
    const d = dialog({ box: { id: 'new-2', form: 'calibration', mode: 'draft' } })
    await d.find('[data-testid="workflow-configure-start"]').setValue('best_fit')
    expect(d.text()).toContain('Draw a start-point arrow into new-2')
  })

  it("keeps the dialog open with the server's reason when refused", async () => {
    const save = vi.fn(async () => 'draw an arrow from the calibration it starts from')
    const d = dialog({ box: { id: 'new-2', form: 'uq', mode: 'draft' }, save })
    await d.find('[data-testid="workflow-configure-save"]').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith({ form: 'uq', run: false, fit: null,
      settings: { method: 'mcmc' } })
    expect(d.find('[data-testid="workflow-configure-why"]').text()).toContain('draw an arrow')
    expect(d.emitted('close')).toBeUndefined()
  })

  it("a box's Identifiability chooses which of its two analyses it is", async () => {
    const save = vi.fn(async () => '')
    const d = dialog({ box: { id: 'new-3', form: 'ia', mode: 'draft', tab: 'ia' }, save })
    expect(d.find('[data-testid="form-identifiability"]').exists()).toBe(true)
    await d.find('[data-testid="workflow-configure-ia-choice"] input[value="reduction"]')
      .setValue(true)
    expect(d.find('[data-testid="form-reduction"]').exists()).toBe(true)
    await d.find('[data-testid="workflow-configure-save"]').trigger('click')
    await flushPromises()
    expect(save.mock.calls[0][0].form).toBe('reduction')
  })

  it('Change… picks a file to take instead; Open in the tab is the caller’s', async () => {
    const d = dialog({ box: { id: 'new-2', form: 'sensitivity', mode: 'draft', tab: 'sensitivity' } })
    expect(d.text()).toContain('params_for_id')
    const pick = async (id, name) => {
      const input = d.find(`[data-testid="${id}"]`)
      const file = new File(['{}'], name)
      Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
      await input.trigger('change')
      return file
    }
    const obs = await pick('workflow-configure-obs-file', 'obs.json')
    const params = await pick('workflow-configure-params-file', 'p.json')
    expect(d.emitted('change-input')).toEqual([[{ role: 'obs_data', file: obs }],
      [{ role: 'params_for_id', file: params }]])
    const open = d.find('[data-testid="workflow-configure-open-tab"]')
    expect(open.text()).toBe('Open in the sensitivity tab')
    await open.trigger('click')
    expect(d.emitted('open-tab')).toHaveLength(1)
  })
})

describe('WorkflowStepConfigure: what a calibration fits', () => {
  const CHOICES = [{ key: 'ip/K__OC', label: 'ip/K__OC', min: 1e-5, max: 1e6 },
    { key: 'ip/kappa', label: 'ip/kappa', min: 1e-4, max: 1e6 }]

  it('ticks every entry; unticking some sends those it keeps, all ticked sends none', async () => {
    const save = vi.fn(async () => '')
    const d = dialog({ box: { id: 'new-2', form: 'calibration', mode: 'draft' }, save,
      fitChoices: CHOICES, inputs: { obsData: 'o.json', params: 'p.json' } })
    expect(d.find('[data-testid="workflow-configure-ticks"]').text()).toContain('ip/kappa')
    await d.find('[data-testid="workflow-configure-save"]').trigger('click')
    await flushPromises()
    expect(save.mock.calls[0][0].fit).toBe(null)
    await d.setProps({ box: { id: 'new-3', form: 'calibration', mode: 'draft' } })
    await d.find('[data-testid="workflow-configure-tick-ip/kappa"]').setValue(false)
    await d.find('[data-testid="workflow-configure-save"]').trigger('click')
    await flushPromises()
    expect(save.mock.calls[1][0].fit).toEqual(['ip/K__OC'])
  })

  it('a search box shows only the matching entries; one it hides keeps its tick', async () => {
    const save = vi.fn(async () => '')
    const d = dialog({ box: { id: 'new-2', form: 'calibration', mode: 'draft' }, save,
      fitChoices: CHOICES, inputs: { obsData: 'o.json', params: 'p.json' } })
    await d.find('[data-testid="workflow-configure-ticks-search"]').setValue('KAPPA')
    const ticks = d.find('[data-testid="workflow-configure-ticks"]').text()
    expect(ticks).toContain('ip/kappa')
    expect(ticks).not.toContain('ip/K__OC')
    await d.find('[data-testid="workflow-configure-tick-ip/kappa"]').setValue(false)
    await d.find('[data-testid="workflow-configure-save"]').trigger('click')
    await flushPromises()
    expect(save.mock.calls[0][0].fit).toEqual(['ip/K__OC'])
    await d.setProps({ box: { id: 'new-3', form: 'calibration', mode: 'draft' } })
    expect(d.find('[data-testid="workflow-configure-ticks-search"]').element.value).toBe('')
  })

  it('refuses none ticked, and shows no ticks when an orange box chooses them', async () => {
    const save = vi.fn(async () => '')
    const d = dialog({ box: { id: 'new-2', form: 'calibration', mode: 'draft' }, save,
      fitChoices: CHOICES })
    for (const c of CHOICES) {
      await d.find(`[data-testid="workflow-configure-tick-${c.key}"]`).setValue(false)
    }
    await d.find('[data-testid="workflow-configure-save"]').trigger('click')
    expect(save).not.toHaveBeenCalled()
    expect(d.find('[data-testid="workflow-configure-why"]').text()).toContain('tick at least one')
    await d.setProps({ inputs: { fits: { from: 'new-1', parameters: ['ip/K__OC'] } } })
    expect(d.find('[data-testid="workflow-configure-ticks"]').exists()).toBe(false)
  })

  it('Edit opens the study file’s editor', async () => {
    const d = dialog({ box: { id: 'new-2', form: 'calibration', mode: 'draft' },
      inputs: { obsData: 'o.json', params: 'p.json' } })
    await d.find('[data-testid="workflow-configure-obs-edit"]').trigger('click')
    await d.find('[data-testid="workflow-configure-params-edit"]').trigger('click')
    expect(d.emitted('edit-input')).toEqual([['obs_data'], ['params_for_id']])
  })

  it('offers Create while a file is missing, and Edit once one is set', async () => {
    const d = dialog({ box: { id: 'new-2', form: 'calibration', mode: 'draft' }, inputs: {} })
    const obs = () => d.find('[data-testid="workflow-configure-obs-edit"]')
    const params = () => d.find('[data-testid="workflow-configure-params-edit"]')
    expect([obs().text(), params().text()]).toEqual(['Create', 'Create'])
    expect(obs().attributes('disabled')).toBeUndefined()
    await obs().trigger('click')
    await params().trigger('click')
    expect(d.emitted('edit-input')).toEqual([['obs_data'], ['params_for_id']])
    await d.setProps({ inputs: { obsData: 'o.json', params: 'p.json' } })
    expect([obs().text(), params().text()]).toEqual(['Edit', 'Edit'])
  })
})

describe('WorkflowStepConfigure: a step set up again', () => {
  it('says an edited params_for_id is the step\'s only once saved, and who shares its file', () => {
    const d = dialog({ box: { id: 'calibration-3', form: 'calibration', mode: 'step' },
      inputs: { obsData: 'o.json', params: 'p.json', paramsEdited: true, sharedWith: ['mcmc-1'] } })
    expect(d.find('[data-testid="workflow-configure-params-edited"]').text())
      .toContain('Save gives calibration-3 the new one')
    expect(d.find('[data-testid="workflow-configure-params-shared"]').text())
      .toContain('mcmc-1 uses the same params_for_id')
  })
})
