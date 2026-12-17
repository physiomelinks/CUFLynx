import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import SensitivitySettingsForm from './SensitivitySettingsForm.vue'

const stubs = { Select: true, InputNumber: true, InputText: true, Checkbox: true }

const DEFAULTS = {
  methods: ['sobol', 'local'],
  options: [{ name: 'num_samples', type: 'int', default: 32 }],
}

function form(props = {}) {
  return mount(SensitivitySettingsForm, {
    props: { defaults: DEFAULTS, ...props },
    global: { stubs },
  })
}

describe('SensitivitySettingsForm', () => {
  it("builds the settings: the form's own and the method's CA options", () => {
    const w = form()
    expect(w.vm.buildSettings()).toEqual({
      method: 'sobol', num_cores: null, gradient_method: 'FD', rel_step: 0.01, nominal: 'current',
      run_calibration_first: false, include_prediction_items: false, DEBUG: false,
      num_samples: 32,
    })
    expect(w.emitted('change').at(-1)[0]).toEqual(w.vm.buildSettings())
  })

  it('applies settings: a key it holds is set, any other is an option, and says so', async () => {
    const w = form()
    w.vm.applySettings({ num_cores: 4, num_samples: 128, DEBUG: undefined })
    await w.vm.$nextTick()
    expect(w.vm.buildSettings()).toMatchObject({ num_cores: 4, num_samples: 128, DEBUG: false })
    expect(w.emitted('change').at(-1)[0]).toMatchObject({ num_cores: 4, num_samples: 128 })
  })

  it('starts from `initial`', () => {
    expect(form({ initial: { num_samples: 8 } }).vm.buildSettings().num_samples).toBe(8)
  })

  it("a step's form has no cores (the run's), and never calls them invalid", () => {
    const step = form({ forStep: true, mpiexecAvailable: false, initial: { num_cores: 4 } })
    expect(step.find('[data-testid="sa-cores"]').exists()).toBe(false)
    expect(step.find('[data-testid="sa-opt-num_samples"]').exists()).toBe(true)
    expect(step.vm.coresInvalid).toBe(false)
    const panel = form({ mpiexecAvailable: false, initial: { num_cores: 4 } })
    expect(panel.find('[data-testid="sa-cores"]').exists()).toBe(true)
    expect(panel.vm.coresInvalid).toBe(true)
  })

  it('gives its slot whether Cores is invalid, and the settings', () => {
    const w = mount(SensitivitySettingsForm, {
      props: { defaults: DEFAULTS, mpiexecAvailable: false, initial: { num_cores: 2 } },
      global: { stubs },
      slots: {
        default: `<template #default="{ coresInvalid, buildSettings }">
          <i data-testid="slot">{{ coresInvalid }} {{ buildSettings().num_cores }}</i>
        </template>`,
      },
    })
    expect(w.find('[data-testid="slot"]').text()).toBe('true 2')
  })
})
