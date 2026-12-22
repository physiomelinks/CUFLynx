import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import IASettingsForm from './IASettingsForm.vue'

const stubs = { Select: true, InputNumber: true, InputText: true, Checkbox: true }
const DEFAULTS = { ia_options: [
  { name: 'method', type: 'enum', choices: ['Laplace', 'profile_likelihood'], default: 'Laplace' },
  { name: 'num_points', type: 'int', default: 11 },
  { name: 'gradient_source', type: 'enum', choices: ['FD', 'AD'], default: 'FD' },
] }

function form(props = {}) {
  return mount(IASettingsForm, { props: { defaults: DEFAULTS, ...props }, global: { stubs } })
}

describe('IASettingsForm', () => {
  it("builds what the tab's Run sends: only the options the method reads", async () => {
    const w = form()
    expect(w.vm.buildSettings()).toEqual({ method: 'laplace', run_calibration_first: false,
      ia_options: { method: 'Laplace', gradient_source: 'FD' } })
    w.vm.applySettings({ ia_options: { method: 'profile_likelihood' }, run_calibration_first: true })
    await w.vm.$nextTick()
    expect(w.vm.buildSettings()).toEqual({ method: 'laplace', run_calibration_first: true,
      ia_options: { method: 'profile_likelihood', num_points: 11 } })
    expect(w.emitted('change').at(-1)[0]).toEqual(w.vm.buildSettings())
  })

  it('starts from `initial`', () => {
    expect(form({ initial: { run_calibration_first: true } }).vm.buildSettings()
      .run_calibration_first).toBe(true)
  })
})
