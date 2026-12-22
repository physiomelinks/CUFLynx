import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import UQSettingsForm from './UQSettingsForm.vue'

const stubs = { Select: true, InputNumber: true, InputText: true, Checkbox: true }

const DEFAULTS = {
  uq_options: [
    { name: 'num_steps', type: 'int', default: 1000 },
    { name: 'num_walkers', type: 'int', default: 64 },
  ],
}

function form(props = {}) {
  return mount(UQSettingsForm, { props: { defaults: DEFAULTS, ...props }, global: { stubs } })
}

describe('UQSettingsForm', () => {
  it("builds the settings: the form's own and the method's CA options", () => {
    const w = form()
    expect(w.vm.buildSettings()).toEqual({
      method: 'mcmc', run_calibration_first: false, num_cores: null, DEBUG: false,
      num_steps: 1000, num_walkers: 64,
    })
    expect(w.emitted('change').at(-1)[0]).toEqual(w.vm.buildSettings())
  })

  it('applies settings: a key it holds is set, any other is an option, and says so', async () => {
    const w = form()
    w.vm.applySettings({ run_calibration_first: true, num_steps: 50, DEBUG: undefined })
    await w.vm.$nextTick()
    expect(w.vm.buildSettings()).toMatchObject({
      run_calibration_first: true, num_steps: 50, DEBUG: false,
    })
    expect(w.emitted('change').at(-1)[0]).toMatchObject({ num_steps: 50 })
  })

  it('starts from `initial`', () => {
    expect(form({ initial: { num_walkers: 8 } }).vm.buildSettings().num_walkers).toBe(8)
  })

  it("a step's form has no cores (the run's), and never calls them invalid", () => {
    const step = form({ forStep: true, mpiexecAvailable: false, initial: { num_cores: 4 } })
    expect(step.find('[data-testid="uq-cores"]').exists()).toBe(false)
    expect(step.find('[data-testid="mcmc-opt-num_steps"]').exists()).toBe(true)
    expect(step.vm.coresInvalid).toBe(false)
    const panel = form({ mpiexecAvailable: false, initial: { num_cores: 4 } })
    expect(panel.find('[data-testid="uq-cores"]').exists()).toBe(true)
    expect(panel.vm.coresInvalid).toBe(true)
  })

  it('gives its slot whether Cores is invalid, and the settings', () => {
    const w = mount(UQSettingsForm, {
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
