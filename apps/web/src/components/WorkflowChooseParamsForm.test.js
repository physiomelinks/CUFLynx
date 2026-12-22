import { describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import WorkflowChooseParamsForm from './WorkflowChooseParamsForm.vue'
import WorkflowDraftChoice from './WorkflowDraftChoice.vue'

const dialog = { template: '<div><slot /><slot name="footer" /></div>' }
const CANDIDATES = { params_for_id: 'lv_params_for_id.json', candidates: [
  { name: 'm/alpha', min: 0.1, max: 7 }, { name: 'm/beta', min: 0.01, max: 2 }] }

function form(props) {
  return mount(WorkflowChooseParamsForm, {
    props: { draft: 'new-1', load: vi.fn(async () => CANDIDATES), save: vi.fn(async () => ''), ...props },
    global: { plugins: [PrimeVue], stubs: { Dialog: dialog } },
  })
}

describe('WorkflowChooseParamsForm', () => {
  it("lists the study's params_for_id entries, named as CA labels them, with their bounds", async () => {
    const f = form()
    await flushPromises()
    const list = f.find('[data-testid="workflow-choose-params-list"]').text()
    expect(list).toContain('m/alpha')
    expect(list).toContain('0.1 … 7')
    expect(f.text()).toContain('lv_params_for_id.json')
  })

  it('a search box shows only the matching parameters; one ticked and hidden is still saved', async () => {
    const save = vi.fn(async () => '')
    const f = form({ save })
    await flushPromises()
    await f.find('[data-testid="workflow-choose-param-m/alpha"]').setValue(true)
    await f.find('[data-testid="workflow-choose-params-search"]').setValue('BET')
    const list = f.find('[data-testid="workflow-choose-params-list"]').text()
    expect(list).toContain('m/beta')
    expect(list).not.toContain('m/alpha')
    await f.find('[data-testid="workflow-choose-param-m/beta"]').setValue(true)
    await f.find('[data-testid="workflow-choose-params-reason"]').setValue('both')
    await f.find('[data-testid="workflow-choose-params-save"]').trigger('click')
    await flushPromises()
    expect(save.mock.calls[0][0].parameters).toEqual(['m/alpha', 'm/beta'])
  })

  it('makes the step only with a parameter ticked and a reason, and sends both', async () => {
    const save = vi.fn(async () => '')
    const f = form({ save })
    await flushPromises()
    const button = () => f.find('[data-testid="workflow-choose-params-save"]')
    expect(button().attributes('disabled')).toBeDefined()
    await f.find('[data-testid="workflow-choose-param-m/beta"]').setValue(true)
    expect(button().attributes('disabled')).toBeDefined()
    await f.find('[data-testid="workflow-choose-params-reason"]').setValue(' only beta is constrained ')
    await button().trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith({ draft: 'new-1', stepId: null, parameters: ['m/beta'],
      reason: 'only beta is constrained', calibrate: false })
    expect(f.emitted('close')).toHaveLength(1)
  })

  it("Edit settings opens on a reduction's own choice, from its own file, and rewrites it (#517)", async () => {
    const save = vi.fn(async () => '')
    const load = vi.fn(async () => CANDIDATES)
    const step = { id: 'keep', kind: 'reduction', settings: { param_reduction_options: {
      method: 'manual', parameters: ['m/alpha'], reason: 'only alpha' } } }
    const f = form({ draft: null, step, load, save })
    await flushPromises()
    expect(load).toHaveBeenCalledWith('keep')
    expect(f.find('[data-testid="workflow-choose-param-m/alpha"]').element.checked).toBe(true)
    expect(f.find('[data-testid="workflow-choose-params-reason"]').element.value).toBe('only alpha')
    await f.find('[data-testid="workflow-choose-param-m/beta"]').setValue(true)
    await f.find('[data-testid="workflow-choose-params-save"]').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith({ draft: null, stepId: 'keep', parameters: ['m/alpha', 'm/beta'],
      reason: 'only alpha', calibrate: false })
    expect(f.text()).toContain('to fix a value instead')
  })

  it("shows why it cannot list them (no params_for_id) or CA's refusal", async () => {
    const f = form({ load: async () => { throw new Error('load the params_for_id to choose from') } })
    await flushPromises()
    expect(f.find('[data-testid="workflow-choose-params-why"]').text()).toContain('load the params_for_id')
  })
})

describe('WorkflowDraftChoice: Choose parameters', () => {
  function choice(manualReduction) {
    return mount(WorkflowDraftChoice, {
      props: { draft: { id: 'new-1', model: 'm.cellml' }, manualReduction },
      global: { plugins: [PrimeVue], stubs: { Dialog: dialog } },
    })
  }
  it('is no longer a model box choice: a calibration set up ticks its parameters', () => {
    expect(choice(true).find('[data-testid="workflow-draft-choice-params"]').exists()).toBe(false)
  })

  it('Make the step and calibrate asks for a calibration of it next', async () => {
    const save = vi.fn(async () => '')
    const f = form({ save })
    await flushPromises()
    await f.find('[data-testid="workflow-choose-param-m/alpha"]').setValue(true)
    await f.find('[data-testid="workflow-choose-params-reason"]').setValue('alpha only')
    const button = f.find('[data-testid="workflow-choose-params-calibrate"]')
    expect(button.text()).toBe('Make the step and calibrate')
    await button.trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith({ draft: 'new-1', stepId: null, parameters: ['m/alpha'],
      reason: 'alpha only', calibrate: true })
  })
})
