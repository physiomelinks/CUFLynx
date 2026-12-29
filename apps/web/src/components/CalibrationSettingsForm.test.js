import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import CalibrationSettingsForm from './CalibrationSettingsForm.vue'

const stubs = { Select: true, InputNumber: true, InputText: true, Checkbox: true }

const DEFAULTS = {
  methods: [
    { value: 'genetic_algorithm', label: 'GA', gradient_based: false, options: [
      { name: 'num_calls_to_function', type: 'int', default: 100 },
      { name: 'num_elite', type: 'int', default: 12, debug_default: 4 },
    ] },
    { value: 'sp_minimize', label: 'Gradient descent', gradient_based: true, options: [
      { name: 'max_iter', type: 'int', default: 50 },
    ] },
  ],
}

function form(props = {}) {
  return mount(CalibrationSettingsForm, { props: { defaults: DEFAULTS, ...props }, global: { stubs } })
}

describe('CalibrationSettingsForm', () => {
  it('shows a small float in scientific notation and keeps it exact (T-2224)', async () => {
    const w = mount(CalibrationSettingsForm, { global: { stubs }, props: { defaults: { methods: [
      { value: 'CMA-ES', label: 'CMA-ES', gradient_based: false, options: [
        { name: 'cost_convergence', type: 'float', default: 1e-4 }] }] } } })
    w.vm.applySettings({ param_id_method: 'CMA-ES', cost_convergence: 1e-12 })
    await w.vm.$nextTick()
    const box = w.find('[data-testid="calib-opt-cost_convergence"]')
    expect(box.element.value).toBe('1e-12')
    expect(w.vm.buildSettings().cost_convergence).toBe(1e-12)
    await box.setValue('2.5e-9')
    expect(w.vm.buildSettings().cost_convergence).toBe(2.5e-9)
  })

  it("builds the settings: the method, only that method's options, and the form's own", () => {
    const w = form()
    expect(w.vm.buildSettings()).toEqual({
      param_id_method: 'genetic_algorithm', num_cores: null, DEBUG: false,
      num_calls_to_function: 100, num_elite: 12,
    })
    expect(w.emitted('change').at(-1)[0]).toEqual(w.vm.buildSettings())
  })

  it('applies settings: a key it holds is set, any other is a method option', async () => {
    const w = form()
    w.vm.applySettings({ param_id_method: 'sp_minimize', max_iter: 7, start_from: 'best_fit',
      gradient_method: undefined })
    await w.vm.$nextTick()
    expect(w.vm.buildSettings()).toEqual({
      param_id_method: 'sp_minimize', num_cores: null, DEBUG: false, gradient_method: 'FD',
      start_from: 'best_fit', max_iter: 7,
    })
    expect(w.emitted('change').at(-1)[0].max_iter).toBe(7)
  })

  it('starts from `initial`, before it first renders', () => {
    const w = form({ initial: { param_id_method: 'genetic_algorithm', num_calls_to_function: 30 } })
    expect(w.vm.buildSettings().num_calls_to_function).toBe(30)
  })

  it("a step's form has no start point and no cores: an arrow and the run say those", () => {
    const step = form({ forStep: true, initial: { param_id_method: 'sp_minimize' } })
    expect(step.find('[data-testid="calib-start-from"]').exists()).toBe(false)
    expect(step.find('[data-testid="calib-cores"]').exists()).toBe(false)
    expect(step.find('[data-testid="calib-gradient-method"]').exists()).toBe(true)
    const panel = form({ initial: { param_id_method: 'sp_minimize' } })
    expect(panel.find('[data-testid="calib-start-from"]').exists()).toBe(true)
    expect(panel.find('[data-testid="calib-cores"]').exists()).toBe(true)
  })

  it('gives its slot whether Cores is invalid, and the settings', () => {
    const w = mount(CalibrationSettingsForm, {
      props: { defaults: { ...DEFAULTS, num_cores: 4 }, mpiexecAvailable: false },
      slots: { default: `<template #default="{ coresInvalid, buildSettings }">
        <span data-testid="slot">{{ coresInvalid }} {{ buildSettings().num_cores }}</span>
      </template>` },
      global: { stubs },
    })
    expect(w.find('[data-testid="slot"]').text()).toBe('true 4')
  })

  it("leaves Cores blank for the top bar's, under Advanced settings, and checks that one", () => {
    const w = mount(CalibrationSettingsForm, {
      props: { defaults: DEFAULTS, mpiexecAvailable: false, globalCores: 3 },
      slots: { default: `<template #default="{ coresInvalid, buildSettings }">
        <span data-testid="slot">{{ coresInvalid }} {{ buildSettings().num_cores }}</span>
      </template>` },
      global: { stubs },
    })
    // null: the server runs it on the top bar's cores
    expect(w.find('[data-testid="slot"]').text()).toBe('true')
    const adv = w.find('[data-testid="calibration-advanced"]')
    expect(adv.find('[data-testid="calib-cores"]').exists()).toBe(true)
    expect(adv.find('[data-testid="calib-cores"]').attributes('placeholder')).toBe('3 (top bar)')
  })
})
