import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import ReductionSettingsForm from './ReductionSettingsForm.vue'

const stubs = { Select: true, InputNumber: true, InputText: true, Checkbox: true,
  RadioButton: true, Button: true }
const DEFAULTS = { param_reduction: { options: [
  { name: 'method', type: 'enum', choices: ['sobol', 'manual'], default: 'sobol' },
  { name: 'threshold', type: 'float', default: 0.05 },
  { name: 'sensitivity_dir', type: 'str', default: null },
] } }

function form(props = {}) {
  return mount(ReductionSettingsForm, { props: { defaults: DEFAULTS, ...props }, global: { stubs } })
}

describe('ReductionSettingsForm', () => {
  it("builds what the tab's Reduce sends, and is ready once it has a Sobol run", async () => {
    const w = form()
    expect(w.vm.buildSettings()).toEqual({ source: 'existing',
      param_reduction_options: { method: 'sobol', threshold: 0.05 } })
    expect(w.vm.ready).toBe(false)
    w.vm.applySettings({ param_reduction_options: { sensitivity_dir: '/w/sobol-1' } })
    await w.vm.$nextTick()
    expect(w.vm.ready).toBe(true)
    expect(w.vm.buildSettings().param_reduction_options.sensitivity_dir).toBe('/w/sobol-1')
    expect(w.emitted('change').at(-1)[0]).toEqual(w.vm.buildSettings())
  })

  it('starts from `initial`, a Sobol run first needing no run picked', () => {
    const w = form({ initial: { source: 'sobol_first', param_reduction_options: { threshold: 0.2 } } })
    expect(w.vm.buildSettings()).toEqual({ source: 'sobol_first',
      param_reduction_options: { method: 'sobol', threshold: 0.2 } })
    expect(w.vm.ready).toBe(true)
  })

  it('lists the chosen Sobol run before it has results, and once when it has (#760)', async () => {
    const dir = '/w/sobol-2/sensitivity'
    const w = form({ initial: { param_reduction_options: { sensitivity_dir: dir } },
      sobolRuns: [{ dir: '/w/sobol-1/sensitivity', num_samples: 8, has_samples: true }] })
    const labels = () => w.vm.sobolRunChoices
      .map((o) => o.label)
    expect(labels()).toEqual([`${dir} (no results yet)`, '/w/sobol-1/sensitivity (n=8)'])
    await w.setProps({ sobolRuns: [{ dir, num_samples: 16, has_samples: true }] })
    expect(labels()).toEqual([`${dir} (n=16)`])
  })
})
