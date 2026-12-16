import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import CalibrationPanel from './CalibrationPanel.vue'

// Stub PrimeVue inputs; render Button as a real button so click/disabled work.
const ButtonStub = {
  props: ['disabled', 'label', 'icon', 'severity', 'size', 'text'],
  emits: ['click'],
  template:
    '<button :disabled="disabled" v-bind="$attrs" @click="$emit(\'click\')">{{ label }}</button>',
}
// Render Select as a real <select> so we can read its options + visibility.
const SelectStub = {
  props: ['modelValue', 'options', 'optionLabel', 'optionValue'],
  template:
    '<select v-bind="$attrs"><option v-for="(o, i) in options" :key="i">{{ o && o.label != null ? o.label : o }}</option></select>',
}
const stubs = {
  Select: true,
  InputNumber: true,
  InputText: true,
  Checkbox: true,
  Button: ButtonStub,
}
const selectStubs = { ...stubs, Select: SelectStub }

describe('CalibrationPanel', () => {
  it("puts the options advancedSettings.json lists under Advanced settings, the rest above", () => {
    const wrapper = mount(CalibrationPanel, {
      props: {
        defaults: {
          methods: [{ value: 'genetic_algorithm', label: 'GA', gradient_based: false, options: [
            { name: 'num_calls_to_function', type: 'int', default: 100 },
            { name: 'num_elite', type: 'int', default: 12, debug_default: 4 },
            { name: 'a_new_ca_option', type: 'int', default: 1 },
          ] }],
        },
      },
      global: { stubs },
    })
    const adv = wrapper.find('[data-testid="calibration-advanced"]')
    expect(adv.find('[data-testid="calib-opt-num_elite"]').exists()).toBe(true)
    expect(adv.find('[data-testid="calib-opt-num_calls_to_function"]').exists()).toBe(false)
    // an option CA adds is a standard setting until the table lists it
    expect(adv.find('[data-testid="calib-opt-a_new_ca_option"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="calib-opt-a_new_ca_option"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="calib-cores"]').exists()).toBe(true)
  })

  it('renders streamed terminal lines', () => {
    const wrapper = mount(CalibrationPanel, {
      props: { lines: ['generation 0', 'best cost: 0.25'], state: 'running' },
      global: { stubs },
    })
    const term = wrapper.find('[data-testid="cal-terminal"]')
    expect(term.text()).toContain('generation 0')
    expect(term.text()).toContain('best cost: 0.25')
  })

  it('emits run with the method + its schema settings seeded from defaults', async () => {
    const wrapper = mount(CalibrationPanel, {
      props: {
        canRun: true,
        defaults: {
          methods: [
            {
              value: 'genetic_algorithm',
              label: 'GA',
              gradient_based: false,
              options: [{ name: 'num_calls_to_function', type: 'int', default: 100 }],
            },
          ],
        },
      },
      global: { stubs },
    })
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    const ev = wrapper.emitted('run')
    expect(ev).toBeTruthy()
    expect(ev[0][0].param_id_method).toBe('genetic_algorithm')
    // Per-method setting, seeded from the schema default (not hardcoded).
    expect(ev[0][0].num_calls_to_function).toBe(100)
    expect(ev[0][0]).toHaveProperty('num_cores')
    // Python interpreter is chosen in the top bar, not this panel.
    expect(ev[0][0]).not.toHaveProperty('python_path')
  })

  // The engine's dt (Settings, or a study's user_inputs.yaml) is filled in
  // server-side for a run that names none; a dt sent from here -- seeded from
  // the defaults fetched at startup -- would override it with a stale value.
  it('sends no dt, so the run uses the engine dt', async () => {
    const wrapper = mount(CalibrationPanel, {
      props: { canRun: true, defaults: { dt: 0.01, methods: [] } },
      global: { stubs },
    })
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    expect(wrapper.emitted('run')[0][0]).not.toHaveProperty('dt')
  })

  it('disables run when not runnable', () => {
    const wrapper = mount(CalibrationPanel, {
      props: { canRun: false },
      global: { stubs },
    })
    expect(
      wrapper.find('[data-testid="run-calibration"]').attributes('disabled'),
    ).toBeDefined()
  })

  // Methods come from CA's PARAM_ID_METHODS schema (introspected, not hardcoded).
  const SCHEMA_METHODS = [
    { value: 'genetic_algorithm', label: 'Genetic algorithm', gradient_based: false },
    { value: 'sp_minimize', label: 'Gradient descent (L-BFGS-B)', gradient_based: true },
    { value: 'multi_start_sp_minimize', label: 'Multi-start gradient descent', gradient_based: true },
  ]

  it('shows every method from the introspected schema (incl. new ones)', () => {
    const w = mount(CalibrationPanel, {
      props: { defaults: { methods: SCHEMA_METHODS }, adAvailable: false },
      global: { stubs: selectStubs },
    })
    const text = w.find('[data-testid="calib-method"]').text()
    // Gradient methods are offered even without AD — they run with finite differences.
    expect(text).toContain('Genetic algorithm')
    expect(text).toContain('Gradient descent (L-BFGS-B)')
    expect(text).toContain('Multi-start gradient descent') // a method the panel never hardcoded
  })

  it('shows the FD/AD gradient dropdown only for gradient-based methods', () => {
    const ga = mount(CalibrationPanel, {
      props: {
        defaults: { methods: SCHEMA_METHODS, param_id_method: 'genetic_algorithm' },
        adAvailable: true,
      },
      global: { stubs: selectStubs },
    })
    expect(ga.find('[data-testid="calib-gradient-method"]').exists()).toBe(false)

    const sp = mount(CalibrationPanel, {
      props: {
        defaults: { methods: SCHEMA_METHODS, param_id_method: 'multi_start_sp_minimize' },
        adAvailable: true,
      },
      global: { stubs: selectStubs },
    })
    expect(sp.find('[data-testid="calib-gradient-method"]').exists()).toBe(true)
  })

  it('emits the gradient_method with the run settings', async () => {
    const wrapper = mount(CalibrationPanel, {
      props: {
        canRun: true,
        adAvailable: true,
        defaults: { methods: SCHEMA_METHODS, param_id_method: 'sp_minimize' },
      },
      global: { stubs: selectStubs },
    })
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    const ev = wrapper.emitted('run')
    expect(ev[0][0].param_id_method).toBe('sp_minimize')
    expect(ev[0][0].gradient_method).toBe('FD')
  })

  // Per-method settings come from CA's schema — a gradient method must not show
  // max_patience, and a method's own options (num_starts) must show.
  const METHODS_WITH_OPTIONS = [
    {
      value: 'genetic_algorithm', label: 'GA', gradient_based: false,
      options: [
        { name: 'num_calls_to_function', type: 'int', default: 100 },
        { name: 'max_patience', type: 'int', default: 10 },
      ],
    },
    {
      value: 'multi_start_sp_minimize', label: 'Multi-start', gradient_based: true,
      options: [
        { name: 'num_starts', type: 'int', default: 10 },
        { name: 'cost_convergence', type: 'float', default: 1e-3 },
      ],
    },
  ]

  it('shows only the selected method\'s settings (no max_patience for gradient descent)', async () => {
    const ga = mount(CalibrationPanel, {
      props: { defaults: { methods: METHODS_WITH_OPTIONS, param_id_method: 'genetic_algorithm' } },
      global: { stubs: selectStubs },
    })
    expect(ga.find('[data-testid="calib-opt-max_patience"]').exists()).toBe(true)
    expect(ga.find('[data-testid="calib-opt-num_starts"]').exists()).toBe(false)

    const ms = mount(CalibrationPanel, {
      props: { defaults: { methods: METHODS_WITH_OPTIONS, param_id_method: 'multi_start_sp_minimize' } },
      global: { stubs: selectStubs },
    })
    // The reported bug: max_patience must NOT appear for multi-start gradient descent.
    expect(ms.find('[data-testid="calib-opt-max_patience"]').exists()).toBe(false)
    expect(ms.find('[data-testid="calib-opt-num_starts"]').exists()).toBe(true)
  })

  // The random seed is now a single global setting (Settings popup), so the
  // per-method `seed` option (from CA's multi_start_sp_minimize schema) must be
  // dropped from the panel — not rendered and not emitted.
  it('drops the per-method seed option (global seed is the single source)', async () => {
    const methods = [
      {
        value: 'multi_start_sp_minimize', label: 'Multi-start', gradient_based: true,
        options: [
          { name: 'num_starts', type: 'int', default: 10 },
          { name: 'seed', type: 'int', default: 0 },
        ],
      },
    ]
    const wrapper = mount(CalibrationPanel, {
      props: {
        canRun: true,
        defaults: { methods, param_id_method: 'multi_start_sp_minimize' },
      },
      global: { stubs: selectStubs },
    })
    expect(wrapper.find('[data-testid="calib-opt-seed"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="calib-opt-num_starts"]').exists()).toBe(true)

    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    const payload = wrapper.emitted('run')[0][0]
    expect(payload).not.toHaveProperty('seed')
    expect(payload).toHaveProperty('num_starts', 10)
  })

  it("renders a 'str' method option as a text input, not a number input", () => {
    // Regression: str descriptors fell through to InputNumber and displayed NaN.
    const methods = [
      {
        value: 'genetic_algorithm', label: 'GA', gradient_based: false,
        options: [
          { name: 'num_calls_to_function', type: 'int', default: 100 },
          { name: 'selection', type: 'str', default: 'tournament' },
        ],
      },
    ]
    const wrapper = mount(CalibrationPanel, {
      props: { defaults: { methods, param_id_method: 'genetic_algorithm' } },
      global: { stubs: selectStubs },
    })
    const tag = (id) => wrapper.find(`[data-testid="calib-opt-${id}"]`).element.tagName.toLowerCase()
    expect(tag('selection')).toBe('input-text-stub')
    expect(tag('num_calls_to_function')).toBe('input-number-stub')
  })

  it('emits only the selected method\'s settings (num_starts, not max_patience)', async () => {
    const wrapper = mount(CalibrationPanel, {
      props: {
        canRun: true,
        defaults: { methods: METHODS_WITH_OPTIONS, param_id_method: 'multi_start_sp_minimize' },
      },
      global: { stubs: selectStubs },
    })
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    const payload = wrapper.emitted('run')[0][0]
    expect(payload).toHaveProperty('num_starts', 10)
    expect(payload).not.toHaveProperty('max_patience')
  })

  it('populates the gradient menu from the backend (FSA visible for cellml)', () => {
    const wrapper = mount(CalibrationPanel, {
      props: {
        defaults: { methods: METHODS_WITH_OPTIONS, param_id_method: 'multi_start_sp_minimize' },
        gradientSources: [
          { value: 'FD', label: 'Finite difference' },
          { value: 'FSA', label: 'Forward sensitivity (Myokit CVODES)' },
        ],
      },
      global: { stubs: selectStubs },
    })
    const grad = wrapper.find('[data-testid="calib-gradient-method"]')
    expect(grad.exists()).toBe(true)
    expect(grad.text()).toContain('Forward sensitivity')
  })

  it('renders whatever gradient sources the backend supplies (e.g. AADC AD)', () => {
    // The panel keys off value/label, so a new CA source (AADC AD) renders without
    // any frontend change.
    const wrapper = mount(CalibrationPanel, {
      props: {
        defaults: { methods: METHODS_WITH_OPTIONS, param_id_method: 'multi_start_sp_minimize' },
        gradientSources: [
          { value: 'FD', label: 'Finite difference', do_ad: false },
          { value: 'AD', label: 'Automatic differentiation (AADC)', do_ad: true },
        ],
      },
      global: { stubs: selectStubs },
    })
    expect(wrapper.find('[data-testid="calib-gradient-method"]').text()).toContain(
      'Automatic differentiation (AADC)',
    )
  })

  it('gates a requires_all_differentiable source (CasADi AD) by adAvailable', async () => {
    // The backend can't evaluate the per-model differentiability gate, so it sends
    // CasADi AD flagged requires_all_differentiable; the panel drops it unless the
    // loaded model qualifies (adAvailable).
    const gradientSources = [
      { value: 'FD', label: 'Finite difference', requires_all_differentiable: false },
      { value: 'AD', label: 'Automatic differentiation (CasADi)', requires_all_differentiable: true },
    ]
    const wrapper = mount(CalibrationPanel, {
      props: {
        defaults: { methods: METHODS_WITH_OPTIONS, param_id_method: 'multi_start_sp_minimize' },
        gradientSources,
        adAvailable: false,
      },
      global: { stubs: selectStubs },
    })
    // Not differentiable in use -> AD hidden.
    expect(wrapper.find('[data-testid="calib-gradient-method"]').text()).not.toContain('CasADi')
    // Model qualifies -> AD offered.
    await wrapper.setProps({ adAvailable: true })
    expect(wrapper.find('[data-testid="calib-gradient-method"]').text()).toContain('CasADi')
  })

  it('keeps sources without the differentiability flag regardless of adAvailable', () => {
    // FSA / AADC AD (requires_all_differentiable false) are never gated by adAvailable.
    const wrapper = mount(CalibrationPanel, {
      props: {
        defaults: { methods: METHODS_WITH_OPTIONS, param_id_method: 'multi_start_sp_minimize' },
        gradientSources: [
          { value: 'FD', label: 'Finite difference', requires_all_differentiable: false },
          { value: 'FSA', label: 'Forward sensitivity (Myokit CVODES)', requires_all_differentiable: false },
        ],
        adAvailable: false,
      },
      global: { stubs: selectStubs },
    })
    expect(wrapper.find('[data-testid="calib-gradient-method"]').text()).toContain('Forward sensitivity')
  })

  it('falls back the gradient source to FD when it is no longer offered', async () => {
    const wrapper = mount(CalibrationPanel, {
      props: {
        canRun: true,
        defaults: { methods: SCHEMA_METHODS, param_id_method: 'sp_minimize', gradient_method: 'AD' },
        gradientSources: [
          { value: 'FD', label: 'Finite difference' },
          { value: 'AD', label: 'AD' },
        ],
      },
      global: { stubs: selectStubs },
    })
    // The model changes and AD is no longer a source (e.g. switched to cellml).
    await wrapper.setProps({ gradientSources: [{ value: 'FD', label: 'Finite difference' }] })
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    expect(wrapper.emitted('run').at(-1)[0].gradient_method).toBe('FD')
  })
})

describe('CalibrationPanel cores gating (no MPI launcher)', () => {
  const mountPanel = (mpiexecAvailable, num_cores) =>
    mount(CalibrationPanel, {
      props: { canRun: true, mpiexecAvailable, defaults: { num_cores } },
      global: { stubs: selectStubs },
    })
  const msg = (w) => w.find('[data-testid="calib-cores-invalid"]')
  const runBtn = (w) => w.find('[data-testid="run-calibration"]')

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
})

describe('CalibrationPanel start-from selector (#65 / #83)', () => {
  const METHODS = [
    { value: 'genetic_algorithm', label: 'GA', gradient_based: false },
    { value: 'sp_minimize', label: 'Gradient descent', gradient_based: true },
  ]

  it('emits the chosen start_from for gradient methods (model / current / best_fit)', async () => {
    const wrapper = mount(CalibrationPanel, {
      props: { canRun: true, defaults: { methods: METHODS, param_id_method: 'sp_minimize' } },
      global: { stubs: selectStubs },
    })
    // The selector is shown for gradient methods.
    expect(wrapper.find('[data-testid="calib-start-from"]').exists()).toBe(true)
    // Default: model-default values.
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    expect(wrapper.emitted('run').at(-1)[0].start_from).toBe('model')
    // Choose current values.
    wrapper.vm.settings.start_from = 'current'
    await wrapper.vm.$nextTick()
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    expect(wrapper.emitted('run').at(-1)[0].start_from).toBe('current')
    // Choose the previous best fit (#83).
    wrapper.vm.settings.start_from = 'best_fit'
    await wrapper.vm.$nextTick()
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    expect(wrapper.emitted('run').at(-1)[0].start_from).toBe('best_fit')
  })

  it('omits start_from (and the selector) for non-gradient methods', async () => {
    const wrapper = mount(CalibrationPanel, {
      props: { canRun: true, defaults: { methods: METHODS, param_id_method: 'genetic_algorithm' } },
      global: { stubs: selectStubs },
    })
    expect(wrapper.find('[data-testid="calib-start-from"]').exists()).toBe(false)
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    expect('start_from' in wrapper.emitted('run').at(-1)[0]).toBe(false)
  })

  it('omits start_from for multi-start (it samples its own start points)', async () => {
    // Multi-start is detected schema-side by a num_starts / start_sampling option.
    const MULTI = [
      { value: 'sp_minimize', label: 'Gradient descent', gradient_based: true },
      {
        value: 'multi_start_sp_minimize', label: 'Multi-start', gradient_based: true,
        options: [{ name: 'num_starts', type: 'int', default: 10 }],
      },
    ]
    const wrapper = mount(CalibrationPanel, {
      props: { canRun: true, defaults: { methods: MULTI, param_id_method: 'multi_start_sp_minimize' } },
      global: { stubs: selectStubs },
    })
    // Gradient source still shows, but the single "Start from" point does not.
    expect(wrapper.find('[data-testid="calib-gradient-method"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="calib-start-from"]').exists()).toBe(false)
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    expect('start_from' in wrapper.emitted('run').at(-1)[0]).toBe(false)
  })

  it('shows a calibrated-model download link only when done and a URL exists (#114)', () => {
    const url = '/api/calibration/j1/calibrated_model'
    // done + url -> link present, points at the download URL.
    let wrapper = mount(CalibrationPanel, {
      props: { state: 'done', calibratedModelUrl: url },
      global: { stubs },
    })
    const link = wrapper.find('[data-testid="cal-download-model"]')
    expect(link.exists()).toBe(true)
    expect(link.attributes('href')).toBe(url)

    // done but no url (older run / nothing saved) -> no link.
    wrapper = mount(CalibrationPanel, {
      props: { state: 'done', calibratedModelUrl: null },
      global: { stubs },
    })
    expect(wrapper.find('[data-testid="cal-download-model"]').exists()).toBe(false)

    // url present but still running -> no link yet.
    wrapper = mount(CalibrationPanel, {
      props: { state: 'running', calibratedModelUrl: url },
      global: { stubs },
    })
    expect(wrapper.find('[data-testid="cal-download-model"]').exists()).toBe(false)
  })

  // DEBUG swaps the GA population fields to CA's advertised debug_default (CA #313)
  const GA_DEBUG = [
    {
      value: 'genetic_algorithm', label: 'GA', gradient_based: false,
      options: [
        { name: 'num_calls_to_function', type: 'int', default: 100 }, // no debug_default
        { name: 'num_elite', type: 'int', default: 12, debug_default: 4 },
        { name: 'num_survivors', type: 'int', default: 48, debug_default: 6 },
      ],
    },
  ]

  it('swaps population fields to debug_default when DEBUG is toggled, and restores them', async () => {
    const wrapper = mount(CalibrationPanel, {
      props: { canRun: true, defaults: { methods: GA_DEBUG, param_id_method: 'genetic_algorithm' } },
      global: { stubs: selectStubs },
    })
    expect(wrapper.vm.optionValues.num_elite).toBe(12)

    wrapper.vm.settings.DEBUG = true
    await wrapper.vm.$nextTick()
    // Fields with a debug_default switch; one without is untouched.
    expect(wrapper.vm.optionValues.num_elite).toBe(4)
    expect(wrapper.vm.optionValues.num_survivors).toBe(6)
    expect(wrapper.vm.optionValues.num_calls_to_function).toBe(100)
    // ...and the emitted run payload carries the debug values.
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    const payload = wrapper.emitted('run').at(-1)[0]
    expect(payload.num_elite).toBe(4)
    expect(payload.DEBUG).toBe(true)

    // Turning DEBUG off restores the pre-debug values.
    wrapper.vm.settings.DEBUG = false
    await wrapper.vm.$nextTick()
    expect(wrapper.vm.optionValues.num_elite).toBe(12)
    expect(wrapper.vm.optionValues.num_survivors).toBe(48)
  })

  it('preserves a user-edited value across a DEBUG on/off cycle', async () => {
    const wrapper = mount(CalibrationPanel, {
      props: { canRun: true, defaults: { methods: GA_DEBUG, param_id_method: 'genetic_algorithm' } },
      global: { stubs: selectStubs },
    })
    wrapper.vm.optionValues.num_elite = 20 // user override
    await wrapper.vm.$nextTick()
    wrapper.vm.settings.DEBUG = true
    await wrapper.vm.$nextTick()
    expect(wrapper.vm.optionValues.num_elite).toBe(4)
    wrapper.vm.settings.DEBUG = false
    await wrapper.vm.$nextTick()
    expect(wrapper.vm.optionValues.num_elite).toBe(20) // restored, not the schema default
  })

  it('remounts a debug-defaulted number field on DEBUG toggle (so its display refreshes)', async () => {
    // PrimeVue InputNumber is uncontrolled (binds via `defaultValue`), so a
    // programmatic value change doesn't refresh the visible input — only a remount
    // does. Assert the debug-defaulted field remounts on toggle, while a field
    // without a debug_default does not.
    const mounts = {}
    const CountingInput = {
      props: ['modelValue'],
      emits: ['update:modelValue'],
      mounted() {
        const id = this.$attrs['data-testid']
        mounts[id] = (mounts[id] || 0) + 1
      },
      template: '<input :value="modelValue" :data-testid="$attrs[\'data-testid\']" />',
    }
    const wrapper = mount(CalibrationPanel, {
      props: { defaults: { methods: GA_DEBUG, param_id_method: 'genetic_algorithm' } },
      global: { stubs: { ...selectStubs, InputNumber: CountingInput } },
    })
    const eliteBefore = mounts['calib-opt-num_elite']
    const callsBefore = mounts['calib-opt-num_calls_to_function']

    wrapper.vm.settings.DEBUG = true
    await wrapper.vm.$nextTick()
    expect(mounts['calib-opt-num_elite']).toBe(eliteBefore + 1) // remounted -> display refreshes
    expect(mounts['calib-opt-num_calls_to_function']).toBe(callsBefore) // no debug_default -> untouched

    wrapper.vm.settings.DEBUG = false
    await wrapper.vm.$nextTick()
    expect(mounts['calib-opt-num_elite']).toBe(eliteBefore + 2) // remounts again on restore
  })

  it('leaves fields unchanged under DEBUG when CA advertises no debug_default (older CA)', async () => {
    const OLD_GA = [
      { value: 'genetic_algorithm', label: 'GA', gradient_based: false,
        options: [{ name: 'num_elite', type: 'int', default: 12 }] },
    ]
    const wrapper = mount(CalibrationPanel, {
      props: { defaults: { methods: OLD_GA, param_id_method: 'genetic_algorithm' } },
      global: { stubs: selectStubs },
    })
    wrapper.vm.settings.DEBUG = true
    await wrapper.vm.$nextTick()
    expect(wrapper.vm.optionValues.num_elite).toBe(12)
  })
})

describe('tour anchors', () => {
  it('marks the settings form', () => {
    const wrapper = mount(CalibrationPanel, { props: { canRun: true }, global: { stubs } })
    expect(wrapper.find('[data-testid="calib-settings"]').exists()).toBe(true)
  })
})

describe('CalibrationPanel: a workflow step clicked in the Workflow view', () => {
  it('fills the method, its options and the start point, and runs with them', async () => {
    const wrapper = mount(CalibrationPanel, {
      props: {
        canRun: true,
        defaults: {
          methods: [
            { value: 'genetic_algorithm', label: 'GA', gradient_based: false,
              options: [{ name: 'num_calls_to_function', type: 'int', default: 100 }] },
            { value: 'sp_minimize', label: 'GD', gradient_based: true,
              options: [{ name: 'max_iterations', type: 'int', default: 20 }] },
          ],
        },
      },
      global: { stubs },
    })
    wrapper.vm.applySettings({ param_id_method: 'sp_minimize', max_iterations: 7,
                               start_from: 'current', DEBUG: false, unknown_key: undefined })
    await wrapper.vm.$nextTick()
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    expect(wrapper.emitted('run').at(-1)[0]).toMatchObject({
      param_id_method: 'sp_minimize', max_iterations: 7, start_from: 'current',
    })
  })

  it('says what it fits when its step takes the parameters an orange box chose', async () => {
    const mk = (fits) => mount(CalibrationPanel, { props: { fits }, global: { stubs } })
    expect(mk(null).find('[data-testid="cal-fits"]').exists()).toBe(false)
    const chosen = mk({ from: 'new-1', parameters: ['instance_parameters/K__OC'] })
    expect(chosen.find('[data-testid="cal-fits"]').text())
      .toBe('Fits only K__OC, the parameters chosen in new-1.')
    expect(mk({ from: 'reduce-1', parameters: null }).find('[data-testid="cal-fits"]').text())
      .toBe('Fits the parameters reduce-1 keeps.')
  })
})

describe('CalibrationPanel with a workflow step open', () => {
  const defaults = { methods: [{ value: 'genetic_algorithm', label: 'GA', gradient_based: false,
    options: [{ name: 'num_calls_to_function', type: 'int', default: 100 }] }] }

  it("runs the step with the panel's settings, which currentSettings also gives", async () => {
    const wrapper = mount(CalibrationPanel, {
      props: { canRun: true, defaults, step: 'calibration-1', writeCalibratedDefault: true },
      global: { stubs },
    })
    const run = wrapper.find('[data-testid="run-calibration"]')
    expect(run.text()).toBe('Run only calibration-1')
    await run.trigger('click')
    const [settings, which] = wrapper.emitted('run')[0]
    expect(which).toEqual({ only: 'calibration-1', writeCalibrated: true })
    expect(settings.num_calls_to_function).toBe(100)
    expect(wrapper.vm.currentSettings()).toEqual(settings)
  })

  it('runs as before with no step open', async () => {
    const wrapper = mount(CalibrationPanel, { props: { canRun: true, defaults }, global: { stubs } })
    await wrapper.find('[data-testid="run-calibration"]').trigger('click')
    expect(wrapper.emitted('run')[0][1]).toBe(null)
  })
})
