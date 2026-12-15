import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import WorkflowJointEditor from './WorkflowJointEditor.vue'

const step = {
  id: 'shared', kind: 'joint', joint_from: ['sglt1', 'nka'],
  tie: [['SGLT1/K_Na_i', 'NKA/K_Nai']],
  settings: { param_id_method: 'CMA-ES', optimiser_options: { num_calls_to_function: 3000 } },
}
const planSteps = [
  { id: 'sglt1', calibrates: [{ target_parameterisation_name: 'SGLT1/K_Na_i' },
                               { target_parameterisation_name: 'SGLT1/kappa' }] },
  { id: 'nka', calibrates: [{ target_parameterisation_name: 'NKA/K_Nai' },
                             { target_parameterisation_name: 'NKA/K_Ki' }] },
]
const methods = [{ value: 'CMA-ES' }, { value: 'genetic_algorithm' },
                 { value: 'sp_minimize', gradient_based: true }]

function editor(props = {}) {
  return mount(WorkflowJointEditor, {
    props: { step, planSteps, methods, save: vi.fn(async () => ''), ...props },
    global: { plugins: [PrimeVue] },
  })
}

describe('WorkflowJointEditor', () => {
  it('says what it refits and shows each shared constant as an equation', () => {
    const e = editor()
    expect(e.find('[data-testid="workflow-joint-about"]').text()).toContain('sglt1, nka')
    expect(e.find('[data-testid="workflow-joint-tie-0"]').text()).toMatch(/SGLT1\/K_Na_i.*=.*NKA\/K_Nai/)
    // only optimisation methods: a joint step takes no gradient
    const offered = e.findAll('[data-testid="workflow-joint-method"] option').map((o) => o.element.value)
    expect(offered).toContain('genetic_algorithm')
    expect(offered).not.toContain('sp_minimize')
    expect(e.find('[data-testid="workflow-joint-save"]').attributes('disabled')).toBeDefined()
  })

  it('offers the values the parts fit that no constant has, by part', async () => {
    const e = editor()
    await e.find('[data-testid="workflow-joint-new"]').trigger('click')
    const add = e.find('[data-testid="workflow-joint-add-1"]')
    const groups = add.findAll('optgroup').map((g) => g.attributes('label'))
    expect(groups).toEqual(['sglt1', 'nka'])
    expect(add.text()).toContain('NKA/K_Ki')
    expect(add.text()).not.toContain('NKA/K_Nai')
  })

  it('saves a new constant and the optimiser, and refuses a constant of one value', async () => {
    const save = vi.fn(async () => '')
    const e = editor({ save })
    await e.find('[data-testid="workflow-joint-new"]').trigger('click')
    await e.find('[data-testid="workflow-joint-add-1"]').setValue('SGLT1/kappa')
    expect(e.find('[data-testid="workflow-joint-save"]').attributes('disabled')).toBeDefined()
    await e.find('[data-testid="workflow-joint-add-1"]').setValue('NKA/K_Ki')
    await e.find('[data-testid="workflow-joint-patience"]').setValue('200')
    await e.find('[data-testid="workflow-joint-save"]').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith({
      stepId: 'shared',
      tie: [['SGLT1/K_Na_i', 'NKA/K_Nai'], ['SGLT1/kappa', 'NKA/K_Ki']],
      paramIdMethod: 'CMA-ES',
      optimiserOptions: { num_calls_to_function: 3000, max_patience: 200 },
    })
    expect(e.emitted('saved')).toHaveLength(1)
  })

  it("takes a value out, a group left empty going, and shows CA's refusal", async () => {
    const e = editor({ save: vi.fn(async () => 'CA says no') })
    await e.find('[data-testid="workflow-joint-remove-0-1"]').trigger('click')
    await e.find('[data-testid="workflow-joint-remove-0-0"]').trigger('click')
    expect(e.find('[data-testid="workflow-joint-tie-0"]').exists()).toBe(false)
    expect(e.find('[data-testid="workflow-joint-none"]').exists()).toBe(true)
    await e.find('[data-testid="workflow-joint-save"]').trigger('click')
    await flushPromises()
    expect(e.find('[data-testid="workflow-joint-why"]').text()).toBe('CA says no')
  })
})
