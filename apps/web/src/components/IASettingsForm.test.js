import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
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

  it('lists the methods by readable names, and a run still sends the raw value (#857)', async () => {
    window.matchMedia ??= () => ({ matches: false, addEventListener() {}, removeEventListener() {} })
    const w = mount(IASettingsForm, { props: { defaults: DEFAULTS }, attachTo: document.body,
      global: { plugins: [PrimeVue] } })
    const select = w.find('[data-testid="ia-opt-method"]')
    await select.trigger('click')
    const options = [...document.querySelectorAll('[role="option"]')]
    expect(options.map((o) => o.textContent.trim())).toEqual(['Laplace', 'Profile likelihood'])
    options[1].dispatchEvent(new MouseEvent('click', { bubbles: true }))
    options[1].dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
    await w.vm.$nextTick()
    expect(select.text()).toBe('Profile likelihood')
    expect(w.vm.buildSettings().ia_options.method).toBe('profile_likelihood')
    w.unmount()
  })

  it('starts from `initial`', () => {
    expect(form({ initial: { run_calibration_first: true } }).vm.buildSettings()
      .run_calibration_first).toBe(true)
  })
})
