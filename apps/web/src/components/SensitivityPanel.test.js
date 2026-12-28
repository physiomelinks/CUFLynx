import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import SensitivityPanel from './SensitivityPanel.vue'

// Render Select as a real <select> whose <option>s carry the disabled flag, so
// we can assert the AD gating. Button is a real button for click/disabled.
const SelectStub = {
  props: ['modelValue', 'options', 'optionLabel', 'optionValue', 'optionDisabled'],
  template:
    '<select v-bind="$attrs"><option v-for="(o, i) in options" :key="i" :disabled="o && o.disabled">{{ o && o.label != null ? o.label : o }}</option></select>',
}
const ButtonStub = {
  props: ['disabled', 'label'],
  template: '<button :disabled="disabled" v-bind="$attrs">{{ label }}</button>',
}
const stubs = {
  Select: SelectStub,
  InputNumber: true,
  InputText: true,
  Checkbox: true,
  Button: ButtonStub,
}

function gradientOptions(wrapper) {
  return wrapper.find('[data-testid="gradient-method"]').findAll('option')
}

// The backend's CA-sourced gradient list for a casadi_python model: FD + CasADi AD
// (requires_all_differentiable). AD is gated client-side by adAvailable.
const GRAD_CASADI = [
  { value: 'FD', label: 'Finite difference', requires_all_differentiable: false },
  { value: 'AD', label: 'Automatic differentiation (CasADi)', requires_all_differentiable: true },
]
// For a cellml + CVODE_myokit model: FD + Myokit CVODES FSA (never AD-gated).
const GRAD_CELLML = [
  { value: 'FD', label: 'Finite difference', do_ad: false, requires_all_differentiable: false },
  { value: 'FSA', label: 'Forward sensitivity (Myokit CVODES)', do_ad: true,
    requires_all_differentiable: false },
]

describe("SensitivityPanel: CA's copies of the panel's own settings", () => {
  // CA's sensitivity schema lists gradient_method and fd_rel_step (for local runs). Sent
  // with the panel's settings, CA's default replaced the user's choice: a local run asked
  // for FD went out as "auto".
  const CA_OPTIONS = [
    { name: 'gradient_method', type: 'enum', default: 'auto', choices: ['auto', 'AD', 'FSA', 'FD'] },
    { name: 'fd_rel_step', type: 'float', default: 0.001 },
    { name: 'num_samples', type: 'int', default: 32 },
  ]

  it("a local run sends the gradient source and step chosen, not CA's defaults", async () => {
    const wrapper = mount(SensitivityPanel, {
      props: { canRun: true, adAvailable: true,
        defaults: { method: 'local', gradient_method: 'FD', rel_step: 0.01, gradient_methods: GRAD_CASADI, options: CA_OPTIONS } },
      global: { stubs },
    })
    await wrapper.find('[data-testid="run-sensitivity"]').trigger('click')
    const payload = wrapper.emitted('run')[0][0]
    expect(payload.gradient_method).toBe('FD')
    expect(payload.rel_step).toBe(0.01)
    expect(payload).not.toHaveProperty('fd_rel_step')
  })

  it("the Sobol form does not show CA's local options, and a `methods` marker is followed", () => {
    const wrapper = mount(SensitivityPanel, {
      props: { defaults: { method: 'sobol', options: [...CA_OPTIONS,
        { name: 'jacobian_points', type: 'int', default: 8, methods: ['sobol'] },
        { name: 'a_local_option', type: 'int', default: 1, methods: ['local'] }] } },
      global: { stubs },
    })
    expect(wrapper.find('[data-testid="sa-opt-gradient_method"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="sa-opt-fd_rel_step"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="sa-opt-num_samples"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="sa-opt-jacobian_points"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="sa-opt-a_local_option"]').exists()).toBe(false)
  })
})

describe('SensitivityPanel AD gating', () => {
  it('disables the AD gradient source when AD is unavailable', () => {
    const wrapper = mount(SensitivityPanel, {
      props: { defaults: { method: 'local', gradient_methods: GRAD_CASADI }, adAvailable: false },
      global: { stubs },
    })
    const ad = gradientOptions(wrapper).find((o) => o.text().includes('Automatic'))
    expect(ad).toBeTruthy()
    expect(ad.attributes('disabled')).toBeDefined()
  })

  it('enables the AD gradient source when AD is available', () => {
    const wrapper = mount(SensitivityPanel, {
      props: { defaults: { method: 'local', gradient_methods: GRAD_CASADI }, adAvailable: true },
      global: { stubs },
    })
    const ad = gradientOptions(wrapper).find((o) => o.text().includes('Automatic'))
    expect(ad.attributes('disabled')).toBeUndefined()
  })

  it('offers FSA (Myokit CVODES) enabled for cellml, regardless of adAvailable', () => {
    const wrapper = mount(SensitivityPanel, {
      props: { defaults: { method: 'local', gradient_methods: GRAD_CELLML }, adAvailable: false },
      global: { stubs },
    })
    const fsa = gradientOptions(wrapper).find((o) => o.text().includes('Forward sensitivity'))
    expect(fsa).toBeTruthy()
    expect(fsa.attributes('disabled')).toBeUndefined()
  })

  it("sends the chosen gradient source, not CA's 'auto' default for it", async () => {
    // CA's sa_options schema lists gradient_method ('auto') and fd_rel_step; the panel
    // has its own controls for both, and CA's defaults must not override them.
    const wrapper = mount(SensitivityPanel, {
      props: {
        defaults: {
          method: 'local', gradient_methods: GRAD_CASADI,
          options: [
            { name: 'method', type: 'enum', default: 'sobol', choices: ['sobol', 'local'] },
            { name: 'gradient_method', type: 'str', default: 'auto' },
            { name: 'fd_rel_step', type: 'float', default: 0.001 },
            { name: 'num_samples', type: 'int', default: 32 },
          ],
        },
        adAvailable: true,
        canRun: true,
      },
      global: { stubs },
    })
    await wrapper.find('[data-testid="run-sensitivity"]').trigger('click')
    const sent = wrapper.emitted('run')[0][0]
    expect(sent.gradient_method).toBe('FD')
    expect(sent.rel_step).toBe(0.01)
    expect(sent).not.toHaveProperty('fd_rel_step')
    expect(sent.num_samples).toBe(32) // CA's other options still flow through
  })

  it('resets a selected AD gradient source when AD becomes unavailable', async () => {
    const wrapper = mount(SensitivityPanel, {
      props: {
        defaults: { method: 'local', gradient_method: 'AD', gradient_methods: GRAD_CASADI },
        adAvailable: true,
        canRun: true,
      },
      global: { stubs },
    })
    await wrapper.setProps({ adAvailable: false })
    await wrapper.find('[data-testid="run-sensitivity"]').trigger('click')
    expect(wrapper.emitted('run')[0][0].gradient_method).toBe('FD')
  })

  // Regression for #84: the gradient list must track the reactive
  // `gradientSources` prop (GET /api/config, re-fetched on every backend change),
  // not the one-time sensitivity defaults. Switching cellml (FSA) ->
  // casadi_python (AD) must swap FSA out for AD without a defaults refetch.
  it('tracks the reactive gradientSources prop when the backend solver switches', async () => {
    const wrapper = mount(SensitivityPanel, {
      // defaults.gradient_methods is the stale one-time list (cellml / FSA);
      // the reactive prop is what drives the menu.
      props: {
        defaults: { method: 'local', gradient_methods: GRAD_CELLML },
        gradientSources: GRAD_CELLML,
        adAvailable: false,
      },
      global: { stubs },
    })
    // cellml + CVODE_myokit: FSA present, AD absent.
    expect(gradientOptions(wrapper).find((o) => o.text().includes('Forward sensitivity'))).toBeTruthy()
    expect(gradientOptions(wrapper).find((o) => o.text().includes('Automatic'))).toBeFalsy()

    // Switch backend to casadi_python: /api/config now yields FD + AD, and AD is
    // available. AD must appear (enabled) and FSA must disappear.
    await wrapper.setProps({ gradientSources: GRAD_CASADI, adAvailable: true })
    const ad = gradientOptions(wrapper).find((o) => o.text().includes('Automatic'))
    expect(ad).toBeTruthy()
    expect(ad.attributes('disabled')).toBeUndefined()
    expect(gradientOptions(wrapper).find((o) => o.text().includes('Forward sensitivity'))).toBeFalsy()
  })

  // In SA, DEBUG does NOT reduce the sample count (num_samples is a separate
  // field) — it enables extra debug output. The label must describe that, not
  // the calibration-only "fewer/fast" behaviour.
  it('describes the DEBUG option as adding output, not reducing samples', () => {
    const wrapper = mount(SensitivityPanel, {
      props: { defaults: {} },
      global: { stubs },
    })
    const text = wrapper.text()
    expect(text).toContain('more output info')
    expect(text).not.toContain('fewer samples')
  })
})

// The Sobol settings come from CA's ANALYSIS_OPTIONS[sensitivity_analysis]
// descriptors (introspected, not hardcoded), so new CA options surface here.
describe('SensitivityPanel Sobol options from CA schema', () => {
  const SA_OPTIONS = [
    { name: 'method', type: 'enum', default: 'sobol', choices: ['sobol', 'naive'] },
    { name: 'sample_type', type: 'str', default: 'saltelli' },
    { name: 'num_samples', type: 'int', default: 256 },
    { name: 'confidence_level', type: 'float', default: 0.95 }, // a future CA option
  ]

  it('renders the schema options (excluding method) and seeds their defaults', async () => {
    const wrapper = mount(SensitivityPanel, {
      props: { canRun: true, defaults: { method: 'sobol', options: SA_OPTIONS } },
      global: { stubs },
    })
    // Every descriptor except `method` (the top-level Sobol/local selector covers that).
    expect(wrapper.find('[data-testid="sa-opt-num_samples"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="sa-opt-sample_type"]').exists()).toBe(true)
    // A new CA option appears without any panel change.
    expect(wrapper.find('[data-testid="sa-opt-confidence_level"]').exists()).toBe(true)
    // CA's own `method` option is not a second control.
    expect(wrapper.find('[data-testid="sa-opt-method"]').exists()).toBe(false)

    await wrapper.find('[data-testid="run-sensitivity"]').trigger('click')
    const payload = wrapper.emitted('run')[0][0]
    expect(payload.num_samples).toBe(256) // seeded from the schema default
    expect(payload.sample_type).toBe('saltelli')
    expect(payload.confidence_level).toBe(0.95)
  })

  it('hides the Sobol options for the local (finite-difference) method', () => {
    const wrapper = mount(SensitivityPanel, {
      props: { defaults: { method: 'local', options: SA_OPTIONS } },
      global: { stubs },
    })
    expect(wrapper.find('[data-testid="sa-opt-num_samples"]').exists()).toBe(false)
  })

  it("renders a 'str' option as a text input, not a number input", () => {
    // Regression: the template had branches for bool and enum then fell through to
    // InputNumber, so a str descriptor (CA's sample_type, default 'saltelli') was
    // bound to a numeric control and displayed as NaN. Asserting the control's
    // existence is not enough — the old code rendered a control too, the wrong one.
    const wrapper = mount(SensitivityPanel, {
      props: { canRun: true, defaults: { method: 'sobol', options: SA_OPTIONS } },
      global: { stubs },
    })
    const tag = (id) => wrapper.find(`[data-testid="sa-opt-${id}"]`).element.tagName.toLowerCase()
    expect(tag('sample_type')).toBe('input-text-stub')
    // numeric descriptors keep a number input: an int InputNumber, a float the scientific one
    expect(tag('num_samples')).toBe('input-number-stub')
    expect(tag('confidence_level')).toBe('input')
  })
})

describe('SensitivityPanel cores gating (no MPI launcher)', () => {
  const mountPanel = (mpiexecAvailable, num_cores, method = 'sobol') =>
    mount(SensitivityPanel, {
      props: { canRun: true, mpiexecAvailable, defaults: { method, num_cores } },
      global: { stubs },
    })
  const msg = (w) => w.find('[data-testid="sa-cores-invalid"]')
  const runBtn = (w) => w.find('[data-testid="run-sensitivity"]')

  it('marks Cores invalid and disables Run for >1 core with no launcher', () => {
    const w = mountPanel(false, 4)
    expect(msg(w).exists()).toBe(true)
    expect(msg(w).text()).toContain('no MPI launcher')
    expect(runBtn(w).attributes('disabled')).toBeDefined()
  })

  // Saying it is unavailable is not enough: the message has to name the fix
  // (pick an MPI-capable Python interpreter; on Windows install MS-MPI), #75.
  it('points at the fix: an MPI-marked Python interpreter, or MS-MPI on Windows', () => {
    const text = msg(mountPanel(false, 4)).text().replace(/\s+/g, ' ')
    expect(text).toContain('Python interpreter marked MPI ✓')
    expect(text).toContain('Microsoft MPI')
  })

  it('does not emit run while Cores is invalid', async () => {
    const w = mountPanel(false, 4)
    await runBtn(w).trigger('click')
    expect(w.emitted('run')).toBeFalsy()
  })

  it('does not gate when a launcher is available', () => {
    const w = mountPanel(true, 4)
    expect(msg(w).exists()).toBe(false)
    expect(runBtn(w).attributes('disabled')).toBeUndefined()
  })

  it('does not gate a single-core run', () => {
    expect(msg(mountPanel(false, 1)).exists()).toBe(false)
  })

  it('does not gate the local method (cores unused there)', () => {
    expect(msg(mountPanel(false, 4, 'local')).exists()).toBe(false)
  })
})

describe('SensitivityPanel reacts to a backend switch (#84)', () => {
  it('swaps FSA for AD when gradientSources prop updates (and back)', async () => {
    const wrapper = mount(SensitivityPanel, {
      props: {
        defaults: { method: 'local', gradient_methods: GRAD_CELLML },
        gradientSources: GRAD_CELLML,
        adAvailable: false,
      },
      global: { stubs },
    })
    let opts = gradientOptions(wrapper).map((o) => o.text())
    expect(opts.some((t) => t.includes('Forward sensitivity'))).toBe(true)
    expect(opts.some((t) => t.includes('Automatic'))).toBe(false)

    // backend switched to casadi_python: reactive gradientSources becomes FD+AD
    await wrapper.setProps({ gradientSources: GRAD_CASADI, adAvailable: true })
    opts = gradientOptions(wrapper).map((o) => o.text())
    expect(opts.some((t) => t.includes('Automatic'))).toBe(true)
    expect(opts.some((t) => t.includes('Forward sensitivity'))).toBe(false)
    // AD is enabled (adAvailable true), not faded
    const ad = gradientOptions(wrapper).find((o) => o.text().includes('Automatic'))
    expect(ad.attributes('disabled')).toBeUndefined()

    // switch back to cellml
    await wrapper.setProps({ gradientSources: GRAD_CELLML, adAvailable: false })
    opts = gradientOptions(wrapper).map((o) => o.text())
    expect(opts.some((t) => t.includes('Forward sensitivity'))).toBe(true)
    expect(opts.some((t) => t.includes('Automatic'))).toBe(false)
  })

  it('offers a finite-difference step only to a source that takes one', () => {
    // Derived from the source's own `do_ad`, not from the name 'FD': an analytic
    // source has no step, so the control would be a setting with no effect.
    const withMethod = (gradient_method) =>
      mount(SensitivityPanel, {
        props: {
          defaults: { method: 'local', gradient_method, gradient_methods: GRAD_CELLML },
          adAvailable: false,
        },
        global: { stubs },
      })

    expect(withMethod('FD').find('[data-testid="rel-step-field"]').exists()).toBe(true)
    expect(withMethod('FSA').find('[data-testid="rel-step-field"]').exists()).toBe(false)
  })
})

describe('tour anchors', () => {
  it('marks the settings form', () => {
    const wrapper = mount(SensitivityPanel, {
      props: { defaults: { method: 'local', gradient_methods: GRAD_CASADI } },
      global: { stubs },
    })
    expect(wrapper.find('[data-testid="sa-settings"]').exists()).toBe(true)
  })
})

describe('SensitivityPanel "Include prediction items"', () => {
  // A real checkbox, so disabled / checked / change are observable.
  const CheckboxStub = {
    props: ['modelValue', 'disabled'],
    emits: ['update:modelValue'],
    template:
      '<input type="checkbox" :disabled="disabled" :checked="modelValue" v-bind="$attrs" @change="$emit(\'update:modelValue\', !modelValue)" />',
  }
  const boxStubs = { ...stubs, Checkbox: CheckboxStub }
  const SUPPORTED = {
    method: 'sobol',
    include_prediction_items: false,
    prediction_features_supported: true,
    options: [
      { name: 'num_samples', type: 'int', default: 256 },
      // Should CA's schema list it, the generic loop must not draw a second box.
      { name: 'include_prediction_items', type: 'bool', default: false },
    ],
  }
  const mountSA = (props = {}) =>
    mount(SensitivityPanel, {
      props: { defaults: SUPPORTED, canRun: true, predictionFeatureCount: 2, ...props },
      global: { stubs: boxStubs },
    })
  const box = (w) => w.find('[data-testid="sa-include-prediction-items"]')
  const lastChange = (w) => w.emitted('change').at(-1)[0]

  it('is offered, once, with the hint about which items become features', () => {
    const w = mountSA()
    expect(w.findAll('[data-testid="sa-include-prediction-items"]')).toHaveLength(1)
    expect(w.find('#sa-opt-include_prediction_items').exists()).toBe(false)
    expect(box(w).attributes('disabled')).toBeUndefined()
    expect(w.find('[data-testid="sa-include-prediction-items-hint"]').text()).toContain(
      'Prediction items with an operation become features; the others are skipped.',
    )
  })

  it('carries the choice in the settings the run and the pipeline export use', async () => {
    const w = mountSA()
    expect(lastChange(w).include_prediction_items).toBe(false)
    await box(w).trigger('change')
    expect(lastChange(w).include_prediction_items).toBe(true)
    await w.find('[data-testid="run-sensitivity"]').trigger('click')
    expect(w.emitted('run')[0][0].include_prediction_items).toBe(true)
  })

  it('starts from the server default', () => {
    const w = mountSA({ defaults: { ...SUPPORTED, include_prediction_items: true } })
    expect(lastChange(w).include_prediction_items).toBe(true)
  })

  it('is disabled, with the reason, when no prediction_item has an operation', () => {
    const w = mountSA({ predictionFeatureCount: 0 })
    expect(box(w).attributes('disabled')).toBeDefined()
    expect(w.find('[data-testid="sa-include-prediction-items-field"]').attributes('title')).toContain(
      'no prediction_items with an operation',
    )
  })

  it('is disabled, with the reason, when libcuflynx cannot do it', () => {
    const w = mountSA({ defaults: { ...SUPPORTED, prediction_features_supported: false } })
    expect(box(w).attributes('disabled')).toBeDefined()
    expect(w.find('[data-testid="sa-include-prediction-items-field"]').attributes('title')).toContain(
      'libcuflynx',
    )
  })

  it('is never left ticked once it stops applying', async () => {
    const w = mountSA()
    await box(w).trigger('change')
    expect(lastChange(w).include_prediction_items).toBe(true)
    await w.setProps({ predictionFeatureCount: 0 })
    expect(lastChange(w).include_prediction_items).toBe(false)
  })
})

describe('SensitivityPanel "Include prediction items" for local SA', () => {
  const CheckboxStub = {
    props: ['modelValue', 'disabled'],
    emits: ['update:modelValue'],
    template:
      '<input type="checkbox" :disabled="disabled" :checked="modelValue" v-bind="$attrs" @change="$emit(\'update:modelValue\', !modelValue)" />',
  }
  it('is offered for the local method too, and sent with it', async () => {
    const w = mount(SensitivityPanel, {
      props: {
        defaults: { method: 'local', prediction_features_supported: true },
        canRun: true,
        predictionFeatureCount: 1,
      },
      global: { stubs: { ...stubs, Checkbox: CheckboxStub } },
    })
    const box = w.find('[data-testid="sa-include-prediction-items"]')
    expect(box.attributes('disabled')).toBeUndefined()
    expect(w.find('[data-testid="sa-include-prediction-items-hint"]').text()).toContain(
      'finite differences',
    )
    await box.trigger('change')
    await w.find('[data-testid="run-sensitivity"]').trigger('click')
    expect(w.emitted('run')[0][0]).toMatchObject({ method: 'local', include_prediction_items: true })
  })
})

// #836: a panel run saved as a step, going while another step's tab is open
describe('SensitivityPanel while its run is going as another step', () => {
  it('says which step is running and keeps Cancel', () => {
    const wrapper = mount(SensitivityPanel, {
      props: { canRun: true, state: 'idle', runningElsewhere: 'step-2' },
      global: { stubs },
    })
    expect(wrapper.find('[data-testid="sa-running-elsewhere"]').text()).toContain('step-2')
    expect(wrapper.findAll('button').some((b) => b.text() === 'Cancel')).toBe(true)
  })
})
