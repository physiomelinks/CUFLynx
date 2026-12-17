import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import WorkflowSharedFitMakeForm from './WorkflowSharedFitMakeForm.vue'

function form(props) {
  return mount(WorkflowSharedFitMakeForm, {
    props: { draft: 'new-1', inputs: [], save: vi.fn(async () => ''), ...props },
    global: { plugins: [PrimeVue], stubs: { Dialog: { template: '<div><slot /><slot name="footer" /></div>' } } },
  })
}

describe('WorkflowSharedFitMakeForm', () => {
  it('asks for two or more calibrations drawn into it before it can be made', () => {
    const f = form({ inputs: ['kir'] })
    expect(f.find('[data-testid="workflow-shared-fit-make-hint"]').exists()).toBe(true)
    expect(f.find('[data-testid="workflow-shared-fit-make-save"]').attributes('disabled')).toBeDefined()
  })

  it('makes the step, closes, and says which step it made', async () => {
    const save = vi.fn(async () => '')
    const f = form({ inputs: ['kir', 'katp'], save })
    expect(f.find('[data-testid="workflow-shared-fit-make-inputs"]').text()).toContain('kir, katp')
    expect(f.find('[data-testid="workflow-shared-fit-make-optimiser"]').text()).toContain('fitted as kir is')
    await f.find('[data-testid="workflow-shared-fit-make-save"]').trigger('click')
    await new Promise((r) => setTimeout(r))
    expect(save).toHaveBeenCalledWith({ draft: 'new-1' })
    expect(f.emitted('close')).toHaveLength(1)
    expect(f.emitted('made')).toEqual([['new-1']])
  })

  it("shows CA's reason when it refuses", async () => {
    const f = form({ inputs: ['kir', 'sweep'], save: async () => 'sweep is a sweep step' })
    await f.find('[data-testid="workflow-shared-fit-make-save"]').trigger('click')
    await new Promise((r) => setTimeout(r))
    expect(f.find('[data-testid="workflow-shared-fit-make-why"]').text()).toContain('sweep step')
    expect(f.emitted('made')).toBeUndefined()
  })
})
