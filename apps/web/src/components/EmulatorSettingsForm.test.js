import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import EmulatorSettingsForm from './EmulatorSettingsForm.vue'

const stubs = { Select: true, InputText: true, Checkbox: true,
  InputNumber: { props: ['modelValue'], template: '<input v-bind="$attrs" />' } }
const DEFAULTS = {
  supported: true,
  models: ['GaussianProcessRBF'],
  options: [
    { name: 'num_train_samples', type: 'int', default: 128 },
    { name: 'sample_type', type: 'enum', default: 'sobol', choices: ['sobol', 'random'] },
  ],
}

function form(props = {}) {
  return mount(EmulatorSettingsForm, { props: { defaults: DEFAULTS, ...props }, global: { stubs } })
}

describe('EmulatorSettingsForm', () => {
  it('builds its settings, applies a step’s back, and says when they change', async () => {
    const w = form()
    expect(w.vm.buildSettings()).toMatchObject({ num_train_samples: 128, sample_type: 'sobol' })
    w.vm.applySettings({ num_train_samples: 32 })
    await w.vm.$nextTick()
    expect(w.vm.buildSettings().num_train_samples).toBe(32)
    expect(w.emitted('change').at(-1)[0]).toEqual(w.vm.buildSettings())
  })

  it('starts from `initial`', () => {
    expect(form({ initial: { num_train_samples: 16 } }).vm.buildSettings().num_train_samples)
      .toBe(16)
  })

  it("a step's form has no cores (the run's), and never calls them invalid", () => {
    const step = form({ forStep: true, mpiexecAvailable: false, initial: { num_cores: 4 } })
    expect(step.find('[data-testid="emu-cores"]').exists()).toBe(false)
    expect(step.vm.coresInvalid).toBe(false)
    const panel = form({ mpiexecAvailable: false, initial: { num_cores: 4 } })
    expect(panel.find('[data-testid="emu-cores"]').exists()).toBe(true)
    expect(panel.vm.coresInvalid).toBe(true)
  })
})
