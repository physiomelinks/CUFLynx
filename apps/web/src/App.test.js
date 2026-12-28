import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { nextTick, watchEffect } from 'vue'
import { shallowMount, flushPromises, enableAutoUnmount } from '@vue/test-utils'

// Mock the API so the onMounted bootstrap doesn't hit the network. shallowMount
// stubs every child component, so this test exercises App's own <script setup>
// — which is exactly where a "used before declaration" (TDZ) bug throws,
// blanking the whole app (the black screen). A setup-time error propagates out
// of mount(), so this test fails if such a bug is reintroduced.
vi.mock('./lib/api', () => ({
  // The calibration-workflow store asks the backend on mount whether a workflow
  // is open. Without these the mock factory has no such export, and every App
  // mount raises an unhandled rejection -- 181 of them, which fails the run even
  // though each test's own assertions pass. "Nothing open" is the honest default.
  getWorkflow: vi.fn().mockResolvedValue(null),
  listWorkflows: vi.fn().mockResolvedValue({ workflows: [] }),
  deleteWorkflowStep: vi.fn(),
  moveWorkflowStep: vi.fn(),
  addWorkflowDraft: vi.fn(),
  loadWorkflow: vi.fn().mockResolvedValue(null),
  uploadWorkflow: vi.fn().mockResolvedValue(null),
  closeWorkflow: vi.fn().mockResolvedValue(null),
  // null leaves the open workflow alone: mounting follows the working dir 400 ms later, which on a
  // slow machine lands after a test has opened its workflow. Tests of the follow set an answer.
  followWorkingDir: vi.fn().mockResolvedValue(null),
  openWorkflowView: vi.fn().mockResolvedValue(null),
  runWorkflow: vi.fn().mockResolvedValue({ job_id: 'w1' }),
  getWorkflowStatus: vi.fn().mockResolvedValue({ state: 'done', lines: [], next_offset: 0 }),
  cancelWorkflow: vi.fn().mockResolvedValue({ cancelled: true }),
  getWorkflowStepVariables: vi.fn().mockResolvedValue({}),
  getWorkflowStepInput: vi.fn().mockResolvedValue({ path: null, content: null }),
  saveWorkflowStepInput: vi.fn().mockResolvedValue({ path: '/w/x.json', workflow: { loaded: true } }),
  unsetParameters: (e) => e?.response?.data?.detail?.unset_parameters ?? null,
  // The Variables panel's "LaTeX symbols" dialog.
  getVariableMapping: vi.fn().mockResolvedValue({ path: '', exists: false, rows: [] }),
  saveVariableMapping: vi.fn().mockResolvedValue({ path: '', exists: true, rows: [] }),
  getVariables: vi.fn().mockResolvedValue({}),
  getUnitOptions: vi.fn().mockResolvedValue({ options: {} }),
  getWarmupWarning: vi.fn().mockResolvedValue(null),
  simulate: vi.fn().mockResolvedValue({ time: [], outputs: {} }),
  runProtocol: vi.fn().mockResolvedValue({ experiments: [] }),
  // As the real one: every failed live run asks it why, so a mock without it turns
  // any run that fails during a test into an unhandled rejection.
  liveRunStopped: (e) =>
    e?.response?.status === 409 ? (e.response.data?.detail?.stopped ?? null) : null,
  costSensitivity: vi.fn().mockResolvedValue({
    cost: 3,
    rel_step: 0.001,
    n_simulations: 3,
    params: [{ name: 'a/alpha', value: 1, derivative: 2, elasticity: 0.7, reason: null }],
    unavailable: null,
  }),
  getCalibrationDefaults: vi.fn().mockResolvedValue({}),
  getCalibrationPythons: vi.fn().mockResolvedValue({ pythons: [] }),
  startCalibration: vi.fn().mockResolvedValue({ job_id: 'job-1' }),
  getCalibrationStatus: vi.fn().mockResolvedValue({ state: 'running', log: '' }),
  getCalibrationProgress: vi.fn().mockResolvedValue({}),
  cancelCalibration: vi.fn().mockResolvedValue({}),
  calibratedModelUrl: vi.fn((id) => `/api/calibration/${id}/calibrated_model`),
  startSensitivity: vi.fn().mockResolvedValue({ job_id: 'job-2' }),
  getSensitivityStatus: vi.fn().mockResolvedValue({ state: 'running', log: '' }),
  cancelSensitivity: vi.fn().mockResolvedValue({}),
  startUQ: vi.fn().mockResolvedValue({ job_id: 'job-3' }),
  // Emulator training: started, then polled once to a terminal state so the
  // store's poll loop does not leave a timer behind.
  startEmulatorTraining: vi.fn().mockResolvedValue({ job_id: 'job-4' }),
  getEmulatorStatus: vi.fn().mockResolvedValue({ state: 'error', lines: [], error: '' }),
  cancelEmulatorTraining: vi.fn().mockResolvedValue({}),
  getUQStatus: vi.fn().mockResolvedValue({ state: 'running', log: '' }),
  getUQProgress: vi.fn().mockResolvedValue({}),
  getUQPosteriorPredictive: vi.fn().mockResolvedValue(null),
  getSobolProgress: vi.fn().mockResolvedValue(null),
  cancelUQ: vi.fn().mockResolvedValue({}),
  getSensitivityDefaults: vi.fn().mockResolvedValue({}),
  getUQDefaults: vi.fn().mockResolvedValue({}),
  getIdentifiabilityDefaults: vi.fn().mockResolvedValue({}),
  listSobolRuns: vi.fn().mockResolvedValue({ runs: [] }),
  startParamReduction: vi.fn().mockResolvedValue({ job_id: 'job-5' }),
  getParamReductionStatus: vi.fn().mockResolvedValue({ state: 'error', lines: [], error: '' }),
  cancelParamReduction: vi.fn().mockResolvedValue({}),
  paramReductionHeatmapUrl: vi.fn((d) => `/api/param_reduction/heatmap?report_dir=${d}`),
  adoptReducedParams: vi.fn().mockResolvedValue({
    params: [{ qnames: ['m/alpha'], min: 0.1, max: 7 }],
    filename: 'reduced_params_for_id.json',
  }),
  getEmulatorDefaults: vi.fn().mockResolvedValue({}),
  getEmulatorInfo: vi.fn().mockResolvedValue({}),
  predictEmulator: vi.fn().mockResolvedValue({ labels: [], values: [], cost: null }),
  costAtParams: vi.fn().mockResolvedValue({ cost: null, emulator_cost: null }),
  getConfig: vi.fn().mockResolvedValue({
    ca_dir: '',
    ca_exists: true,
    generated_model_format: 'cellml',
    solver: 'CVODE_myokit',
    solver_info: {},
    differentiable_operations: {},
  }),
  setConfig: vi.fn().mockResolvedValue({}),
  uploadUserInputs: vi.fn(),
  saveParams: vi.fn().mockResolvedValue({ path: '/out/run_a.npy', outputs_path: null }),
  loadParams: vi.fn().mockResolvedValue({ values: {} }),
  listSavedRuns: vi.fn().mockResolvedValue({ runs: [] }),
  loadSavedRun: vi.fn().mockResolvedValue({}),
  exportPipeline: vi.fn().mockResolvedValue({}),
  exportPlotting: vi.fn().mockResolvedValue({}),
  loadWorkingDir: vi.fn().mockResolvedValue({ found: [], missing: [] }),
  openStudyFromOutputs: vi.fn().mockResolvedValue({}),
  // The real one; a failure path that reports "undefined is not a function"
  // instead of the server's reason would pass a test and fail a user.
  errorMessage: (e) => String(e?.response?.data?.detail || e?.message || e),
}))

import {
  followWorkingDir,
  getWorkflow,
  getWorkflowStepInput,
  getWorkflowStepVariables,
  loadWorkflow,
  openWorkflowView,
  saveWorkflowStepInput,
  getConfig,
  setConfig,
  uploadUserInputs,
  getEmulatorDefaults,
  getCalibrationPythons,
  saveParams,
  listSavedRuns,
  loadSavedRun,
  loadWorkingDir,
  openStudyFromOutputs,
  simulate,
  runProtocol,
  startEmulatorTraining,
  costSensitivity,
  predictEmulator,
  costAtParams,
  getEmulatorInfo,
  exportPipeline,
  adoptReducedParams,
  getParamReductionStatus,
  startParamReduction,
  getUnitOptions,
  getWarmupWarning,
} from './lib/api'

describe('common units for the plot unit converter (#136)', () => {
  it("fetches a loaded model's unit options and keeps only the current model's", async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    let answerFirst
    getUnitOptions.mockReturnValueOnce(new Promise((resolve) => { answerFirst = resolve }))
    getUnitOptions.mockResolvedValueOnce({ options: { kPa: [{ unit: 'mmHg', factor: 7.5 }] } })
    await wrapper.vm.onModelLoaded({ model_id: 'u1', name: 'first' })
    await wrapper.vm.onModelLoaded({ model_id: 'u2', name: 'second' })
    await flushPromises()
    expect(getUnitOptions).toHaveBeenCalledWith('u2')
    expect(wrapper.vm.unitOptions).toEqual({ kPa: [{ unit: 'mmHg', factor: 7.5 }] })
    // the first model's late answer does not replace the second's
    answerFirst({ options: { mM: [{ unit: 'µM', factor: 1000 }] } })
    await flushPromises()
    expect(wrapper.vm.unitOptions).toEqual({ kPa: [{ unit: 'mmHg', factor: 7.5 }] })
  })
})
import { setNotificationCtor } from './lib/notify'
import App from './App.vue'
import TourOverlay from './components/TourOverlay.vue'
import { TOUR_STEPS } from './lib/tourSteps'
import { NO_WORKING_DIR_MESSAGE } from './lib/workingDir'

// Every App is unmounted after its test, so a run it scheduled cannot land in a later test.
enableAutoUnmount(afterEach)

// Auto-run is the only way a run starts, and it is debounced by 300ms. A test
// that seeds its own displayed run has to let the run its study triggers happen
// first, or that run lands mid-test and replaces what was seeded.
const drainAutoRun = async () => {
  await new Promise((resolve) => setTimeout(resolve, 350))
  await flushPromises()
}

describe('App.vue', () => {
  it('mounts without a setup-time error (guards against TDZ / use-before-declare)', () => {
    const wrapper = shallowMount(App)
    // Reaching here means <script setup> ran end-to-end; the layout rendered.
    expect(wrapper.find('.layout').exists()).toBe(true)
  })

  it('asks for a working dir on open, and persists the choice', async () => {
    localStorage.removeItem('cuflynx-working-dir')
    const wrapper = shallowMount(App)
    await flushPromises() // onMounted bootstrap finishes, then opens the prompt
    const setup = wrapper
      .findAllComponents({ name: 'FileBrowserDialog' })
      .find((d) => d.props('title') === "Choose a working dir: the folder that keeps this study's inputs and outputs")
    expect(setup).toBeTruthy()
    expect(setup.props('visible')).toBe(true)
    setup.vm.$emit('select', '/data/outputs')
    await flushPromises()
    expect(localStorage.getItem('cuflynx-working-dir')).toBe('/data/outputs')
  })

  it('closes that prompt when a study sets the working dir (a cuflynx:// link, Load study)', async () => {
    localStorage.removeItem('cuflynx-working-dir')
    const wrapper = shallowMount(App)
    await flushPromises()
    const setup = () => wrapper
      .findAllComponents({ name: 'FileBrowserDialog' })
      .find((d) => d.props('title') === "Choose a working dir: the folder that keeps this study's inputs and outputs")
    expect(setup().props('visible')).toBe(true)
    // the study's Load study answers with its directory, which FileImport sets
    wrapper.findComponent({ name: 'FileImport' }).vm.$emit('update:workingDir', '/data/3C_ANS')
    await flushPromises()
    expect(wrapper.vm.workingDir).toBe('/data/3C_ANS')
    expect(setup().props('visible')).toBe(false)
  })

  it('shows that prompt without waiting for any startup request', async () => {
    // It used to be the last line of six sequential awaits, one of them an
    // interpreter discovery that walks the filesystem -- so the only thing the
    // user was actually waiting on arrived after everything they could not see.
    // Nothing fetched at startup feeds this dialog.
    localStorage.removeItem('cuflynx-working-dir')
    let releasePythons
    getCalibrationPythons.mockReturnValueOnce(
      new Promise((resolve) => {
        releasePythons = () => resolve({ pythons: [] })
      }),
    )
    const wrapper = shallowMount(App)
    await nextTick()

    const setup = wrapper
      .findAllComponents({ name: 'FileBrowserDialog' })
      .find((d) => d.props('title') === "Choose a working dir: the folder that keeps this study's inputs and outputs")
    // Open while the slowest startup request is still in flight.
    expect(setup.props('visible')).toBe(true)

    releasePythons()
    await flushPromises()
  })

  // The solver decides what a run is, and is otherwise visible only in Settings.
  it('names the selected solver in the top bar, before Python, and opens Settings', async () => {
    getConfig.mockResolvedValueOnce({
      ca_dir: '', ca_exists: true, generated_model_format: 'casadi_python',
      solver: 'casadi_integrator', solver_info: { method: 'cvodes', reltol: 1e-8 },
      differentiable_operations: {},
    })
    const wrapper = shallowMount(App)
    await flushPromises()
    const chip = wrapper.find('[data-testid="solver-chip"]')
    expect(chip.text()).toContain('casadi_integrator')
    expect(chip.attributes('title')).toContain('model format casadi_python')
    expect(chip.attributes('title')).toContain('method: cvodes')
    // left of the Python picker
    const bar = wrapper.find('header.topbar').element
    const order = [...bar.querySelectorAll('[data-testid="solver-chip"], [data-testid="python-bar"]')]
      .map((el) => el.dataset.testid)
    expect(order).toEqual(['solver-chip', 'python-bar'])
    await chip.trigger('click')
    expect(wrapper.vm.$.setupState.settingsOpen).toBe(true)
  })

  it.each([
    [true, 'physiome-modules v2026.12.2, included'],
    [false, 'physiome-modules v2026.12.2 (downloaded when first used)'],
  ])('names the module library that comes with it in Settings (downloaded: %s)', async (downloaded, text) => {
    getConfig.mockResolvedValueOnce({
      ca_dir: '', ca_exists: true, module_library_dirs: [],
      pinned_module_library: { tag: 'v2026.12.2', downloaded, path: downloaded ? '/cache/modules' : null },
    })
    const wrapper = shallowMount(App, {
      global: { stubs: { Dialog: { template: '<div><slot /></div>' } } },
    })
    await flushPromises()
    const row = wrapper.find('[data-testid="module-libraries"]')
    expect(row.find('[data-testid="module-library-pinned"]').text()).toBe(text)
    expect(row.text()).not.toContain('none')
    expect(row.find('[data-testid="module-library-remove"]').exists()).toBe(false)
  })

  // Myokit JIT-compiles every model, so a missing C toolchain breaks all
  // simulation. The packaged desktop app can't ship a compiler, making this the
  // most likely first-run failure — warn instead of letting sims 500.
  describe('missing C compiler warning', () => {
    const BASE_CONFIG = {
      ca_dir: '',
      ca_exists: true,
      generated_model_format: 'cellml',
      solver: 'CVODE_myokit',
      solver_info: {},
      differentiable_operations: {},
    }

    const NO_COMPILER = {
      present: false,
      hint: 'xcode-select --install',
      affects: "CVODE_myokit (generated model format 'cellml')",
      alternatives: [
        { generated_model_format: 'python', solver: 'solve_ivp', label: 'Python (scipy solve_ivp)' },
        { generated_model_format: 'casadi_python', solver: 'casadi_integrator', label: 'CasADi' },
      ],
    }

    it('warns (not errors) and names the backends that still work', async () => {
      getConfig.mockResolvedValueOnce({ ...BASE_CONFIG, cpp_compiler: NO_COMPILER })
      // Render Message for real: shallowMount stubs it, and a stub drops the slot
      // content — which is where the message body lives.
      const wrapper = shallowMount(App, { global: { stubs: { Message: false } } })
      await flushPromises()

      const banner = wrapper.findComponent('[data-testid="no-compiler-warning"]')
      expect(banner.exists()).toBe(true)
      // A missing compiler only costs you Myokit/CVODE — it is not fatal.
      expect(banner.props('severity')).toBe('warn')
      expect(banner.text()).toContain('Myokit CVODE solver is unavailable')
      expect(banner.text()).toContain('Python (scipy solve_ivp)')
      expect(banner.text()).toContain('CasADi')
    })

    it('still offers the install hint for those who want CVODE_myokit', async () => {
      getConfig.mockResolvedValueOnce({ ...BASE_CONFIG, cpp_compiler: NO_COMPILER })
      const wrapper = shallowMount(App, { global: { stubs: { Message: false } } })
      await flushPromises()

      expect(wrapper.find('[data-testid="no-compiler-warning"]').text()).toContain(
        'xcode-select --install',
      )
    })

    it('stays quiet when a compiler is present', async () => {
      getConfig.mockResolvedValueOnce({
        ...BASE_CONFIG,
        cpp_compiler: { present: true, hint: '' },
      })
      const wrapper = shallowMount(App)
      await flushPromises()

      expect(wrapper.find('[data-testid="no-compiler-warning"]').exists()).toBe(false)
    })

    it('stays quiet when the backend omits cpp_compiler (older API)', async () => {
      getConfig.mockResolvedValueOnce({ ...BASE_CONFIG })
      const wrapper = shallowMount(App)
      await flushPromises()

      expect(wrapper.find('[data-testid="no-compiler-warning"]').exists()).toBe(false)
    })
  })


  // The RHS import column (model / obs_data / params uploads) is resized by a
  // draggable divider: drag it to resize, drag fully right to hide, drag the tab
  // (or double-click) to bring it back. Frees width for plots/analysis.
  describe('a study dropped anywhere on the page', () => {
    // An archive *is* the study, so no box owns it more than another. Every other
    // kind of file still goes to its own box: the same .json can be an obs_data
    // or a params_for_id, and the box is the only thing that says which.
    const fileDrop = (names) => {
      const event = new Event('drop', { bubbles: true, cancelable: true })
      event.dataTransfer = {
        types: ['Files'],
        files: names.map((n) => new File(['PK'], n, { type: 'application/zip' })),
      }
      return event
    }

    const dragEvent = (type) => {
      const event = new Event(type, { bubbles: true, cancelable: true })
      event.dataTransfer = { types: ['Files'] }
      return event
    }

    it('imports an archive dropped on the page body', async () => {
      const wrapper = shallowMount(App, { attachTo: document.body })
      await flushPromises()
      const importer = wrapper.findComponent({ name: 'FileImport' })
      const handleOmex = vi.fn().mockResolvedValue(true)
      importer.vm.handleOmex = handleOmex
      importer.vm.isOmexName = (n) => /\.omex$/i.test(n)

      window.dispatchEvent(fileDrop(['study.omex']))
      await flushPromises()
      expect(handleOmex).toHaveBeenCalledTimes(1)
      wrapper.unmount()
    })

    it('opens a zip dropped on the page body as a working dir', async () => {
      const wrapper = shallowMount(App, { attachTo: document.body })
      await flushPromises()
      const importer = wrapper.findComponent({ name: 'FileImport' })
      const handleOmex = vi.fn()
      const handleWorkingDirZip = vi.fn().mockResolvedValue(true)
      importer.vm.handleOmex = handleOmex
      importer.vm.isOmexName = (n) => /\.omex$/i.test(n)
      importer.vm.handleWorkingDirZip = handleWorkingDirZip
      importer.vm.isZipName = (n) => /\.zip$/i.test(n)

      window.dispatchEvent(fileDrop(['study.zip']))
      await flushPromises()
      expect(handleWorkingDirZip).toHaveBeenCalledTimes(1)
      expect(handleOmex).not.toHaveBeenCalled()
      expect(wrapper.find('[data-testid="page-drop-hint"]').exists()).toBe(false)
      wrapper.unmount()
    })

    it('says which box to use for anything that is not an archive', async () => {
      const wrapper = shallowMount(App, { attachTo: document.body })
      await flushPromises()
      const importer = wrapper.findComponent({ name: 'FileImport' })
      const handleOmex = vi.fn()
      importer.vm.handleOmex = handleOmex
      importer.vm.isOmexName = (n) => /\.omex$/i.test(n)

      window.dispatchEvent(fileDrop(['obs.json']))
      await flushPromises()
      expect(handleOmex).not.toHaveBeenCalled()
      const hint = wrapper.find('[data-testid="page-drop-hint"]')
      expect(hint.exists()).toBe(true)
      expect(hint.text()).toContain('obs.json')
      wrapper.unmount()
    })

    it('leaves a drop a box already handled alone', async () => {
      // The zone handlers mark the event; without this check an archive dropped
      // on the CellML box would be imported twice -- and a .cellml dropped on the
      // CellML box would be answered with a hint telling the user to drop it on
      // the CellML box.
      const wrapper = shallowMount(App, { attachTo: document.body })
      await flushPromises()
      const importer = wrapper.findComponent({ name: 'FileImport' })
      const handleOmex = vi.fn()
      importer.vm.handleOmex = handleOmex
      importer.vm.isOmexName = (n) => /\.omex$/i.test(n)

      const event = fileDrop(['study.omex'])
      event.cuflynxHandledByBox = true
      window.dispatchEvent(event)
      await flushPromises()
      expect(handleOmex).not.toHaveBeenCalled()
      wrapper.unmount()
    })

    it('shows the overlay only while files are over the page', async () => {
      const wrapper = shallowMount(App, { attachTo: document.body })
      await flushPromises()
      expect(wrapper.find('[data-testid="page-drop-veil"]').exists()).toBe(false)

      window.dispatchEvent(dragEvent('dragenter'))
      await flushPromises()
      expect(wrapper.find('[data-testid="page-drop-veil"]').exists()).toBe(true)

      window.dispatchEvent(dragEvent('dragleave'))
      await flushPromises()
      expect(wrapper.find('[data-testid="page-drop-veil"]').exists()).toBe(false)
      wrapper.unmount()
    })

    it('ignores a drag that is not carrying files', async () => {
      // Dragging a slider handle or selected text must not veil the page.
      const wrapper = shallowMount(App, { attachTo: document.body })
      await flushPromises()
      const event = new Event('dragenter', { bubbles: true })
      event.dataTransfer = { types: ['text/plain'] }
      window.dispatchEvent(event)
      await flushPromises()
      expect(wrapper.find('[data-testid="page-drop-veil"]').exists()).toBe(false)
      wrapper.unmount()
    })
  })

  it('names the outputs an opened study left outside its working dir', async () => {
    localStorage.setItem('cuflynx-working-dir', '/data/study')
    const warning = 'This study wrote output outside its working dir, which was not carried '
      + 'with the study: /elsewhere/sobol (sensitivity, sobol, missing here). Only what is '
      + 'inside the working dir travels with it.'
    loadWorkingDir.mockResolvedValueOnce({ found: [], missing: [], warnings: [warning] })
    const wrapper = shallowMount(App, { global: { stubs: { Message: false } } })
    await flushPromises()
    expect(wrapper.find('[data-testid="outside-outputs-warning"]').exists()).toBe(false)

    wrapper.findComponent({ name: 'FileImport' }).vm.$emit('load-working-dir')
    await flushPromises()
    const banner = wrapper.findComponent('[data-testid="outside-outputs-warning"]')
    expect(banner.exists()).toBe(true)
    expect(banner.props('severity')).toBe('warn')
    expect(banner.text()).toContain('/elsewhere/sobol')
    expect(banner.text()).toContain('not carried with the study')
    wrapper.unmount()
  })

  it('shows the study workflow the server opened with a working dir', async () => {
    localStorage.setItem('cuflynx-working-dir', '/data/study')
    loadWorkingDir.mockResolvedValueOnce({
      found: [], missing: [], warnings: [],
      study_workflow: { path: '/data/study/workflow/calibration_workflow.json', opened: true },
    })
    const wrapper = shallowMount(App)
    await flushPromises()
    const before = getWorkflow.mock.calls.length
    wrapper.findComponent({ name: 'FileImport' }).vm.$emit('load-working-dir')
    await flushPromises()
    expect(getWorkflow.mock.calls.length).toBe(before + 1)
    wrapper.unmount()
  })

  describe('a working dir whose workflow holds no panel results', () => {
    const opened = { path: '/repo/workflow/enterocyte/calibration_workflow.json', opened: true }
    const described = (status) => ({
      loaded: true, workflow: { workflow_name: 'enterocyte' }, ...(status ? { status } : {}),
    })
    // the target's view, which a workflow with nothing in the panels opens on
    beforeEach(() => openWorkflowView.mockResolvedValue(
      { model_id: 'm', model_filename: 'm.cellml', workflow_view: {} }))
    afterEach(() => openWorkflowView.mockResolvedValue(null))

    it('opens a fresh clone (no runs yet) on its target, with no error', async () => {
      localStorage.setItem('cuflynx-working-dir', '/repo')
      loadWorkingDir.mockResolvedValueOnce({
        found: [], missing: [], warnings: [], study_workflow: opened })
      const wrapper = shallowMount(App)
      await flushPromises()
      getWorkflow.mockResolvedValueOnce(described(null))
      openWorkflowView.mockClear()
      wrapper.findComponent({ name: 'FileImport' }).vm.$emit('load-working-dir')
      await flushPromises()
      expect(wrapper.vm.sim.status.value).not.toBe('error')
      expect(wrapper.vm.loadedOutputsSummary).toBe(
        'Opened calibration workflow enterocyte (not run yet)')
      expect(wrapper.vm.workflowOpen).toBe(true)
      expect(openWorkflowView).toHaveBeenCalledWith('target', '/repo', expect.anything())
      wrapper.unmount()
    })

    // #735, Q-0775: a long warm-up at the step cap says why its plots are slow.
    it('shows the tab\'s warm-up warning while its model is the one loaded', async () => {
      openWorkflowView.mockResolvedValue({ model_id: 'm', model_filename: 'm.cellml',
        workflow_view: {}, warmup_warning: 'Slow plots: Settings → Max step.' })
      localStorage.setItem('cuflynx-working-dir', '/repo')
      loadWorkingDir.mockResolvedValueOnce({
        found: [], missing: [], warnings: [], study_workflow: opened })
      const wrapper = shallowMount(App, { global: { stubs: { Message: false } } })
      await flushPromises()
      getWorkflow.mockResolvedValueOnce(described(null))
      wrapper.findComponent({ name: 'FileImport' }).vm.$emit('load-working-dir')
      await flushPromises()
      const banner = wrapper.findComponent('[data-testid="warmup-warning"]')
      expect(banner.exists()).toBe(true)
      expect(banner.props('severity')).toBe('warn')
      expect(banner.text()).toContain('Settings → Max step')
      // A Max step changed in Settings: closing it asks again, both ways.
      const changeSettings = async () => {
        wrapper.vm.settingsOpen = true
        await flushPromises()
        wrapper.vm.solverConfigDirty = true
        wrapper.vm.settingsOpen = false
        await flushPromises()
      }
      getWarmupWarning.mockResolvedValueOnce(null)
      await changeSettings()
      expect(getWarmupWarning).toHaveBeenLastCalledWith('m')
      expect(wrapper.find('[data-testid="warmup-warning"]').exists()).toBe(false)
      getWarmupWarning.mockResolvedValueOnce('Slow plots: MaximumStep 0.001.')
      await changeSettings()
      expect(wrapper.find('[data-testid="warmup-warning"]').text()).toContain('MaximumStep 0.001')
      wrapper.vm.model.modelId.value = 'another'
      await flushPromises()
      expect(wrapper.find('[data-testid="warmup-warning"]').exists()).toBe(false)
      wrapper.unmount()
    })

    it('says how many steps a finished run has done', async () => {
      localStorage.setItem('cuflynx-working-dir', '/repo')
      loadWorkingDir.mockResolvedValueOnce({
        found: [], missing: [], warnings: [], study_workflow: opened })
      const wrapper = shallowMount(App)
      await flushPromises()
      getWorkflow.mockResolvedValueOnce(described({
        steps: { a: { status: 'done' }, b: { status: 'done' }, c: { status: 'todo' } } }))
      wrapper.findComponent({ name: 'FileImport' }).vm.$emit('load-working-dir')
      await flushPromises()
      expect(wrapper.vm.sim.status.value).not.toBe('error')
      expect(wrapper.vm.loadedOutputsSummary).toBe(
        'Opened calibration workflow enterocyte (2 of 3 steps done)')
      wrapper.unmount()
    })

    it('asks which workflow when the folder has several, and reloads with the pick', async () => {
      localStorage.setItem('cuflynx-working-dir', '/repo')
      const choices = [
        { path: '/repo/workflow/study/calibration_workflow.json', name: 'study', steps: [] },
        { path: opened.path, name: 'enterocyte', steps: [] }]
      loadWorkingDir.mockResolvedValueOnce({
        found: [], missing: [], warnings: [],
        study_workflow: { path: choices[0].path, chosen: choices[0].path, choices } })
      const wrapper = shallowMount(App)
      await flushPromises()
      loadWorkingDir.mockClear()
      wrapper.findComponent({ name: 'FileImport' }).vm.$emit('load-working-dir')
      await flushPromises()
      const dialog = wrapper.findComponent({ name: 'WorkflowChoiceDialog' })
      expect(dialog.props('ask')).toMatchObject({ dir: '/repo', chosen: choices[0].path, choices })
      expect(wrapper.vm.sim.status.value).not.toBe('error')

      loadWorkingDir.mockResolvedValueOnce({
        found: [], missing: [], warnings: [], study_workflow: opened })
      getWorkflow.mockResolvedValueOnce(described(null))
      dialog.vm.$emit('choose', opened.path)
      await flushPromises()
      expect(loadWorkingDir).toHaveBeenLastCalledWith('/repo', undefined, undefined, opened.path)
      expect(dialog.props('ask')).toBeNull()
      expect(wrapper.vm.loadedOutputsSummary).toBe(
        'Opened calibration workflow enterocyte (not run yet)')
      wrapper.unmount()
    })

    it('opens a run folder with no model of its own on the target, with its steps\' results',
      async () => {
        // a module-array target is built, not a file: its steps record no model here
        localStorage.setItem('cuflynx-working-dir', '/repo')
        loadWorkingDir.mockResolvedValueOnce({
          found: ['calibration', 'study inputs'], missing: [], warnings: [],
          calibration: { best: { params: { 'SGLT1/Scale_SGLT1': 0.0011 }, cost: 0.01 } },
          study: { model: null, obs_data: '/repo/o.json', params_for_id: '/repo/p.json' },
          study_workflow: opened })
        const wrapper = shallowMount(App)
        await flushPromises()
        getWorkflow.mockResolvedValueOnce(described({ steps: { a: { status: 'done' } } }))
        openWorkflowView.mockClear()
        openStudyFromOutputs.mockClear()
        wrapper.findComponent({ name: 'FileImport' }).vm.$emit('load-working-dir')
        await flushPromises()
        expect(openStudyFromOutputs).not.toHaveBeenCalled()
        expect(openWorkflowView).toHaveBeenCalledWith('target', '/repo', expect.anything())
        expect(wrapper.vm.sim.status.value).not.toBe('error')
        expect(wrapper.vm.loadedOutputsSummary).toBe('Loaded calibration, study inputs. '
          + 'Opened calibration workflow enterocyte (1 of 1 steps done)')
        wrapper.unmount()
      })

    it('adds the workflow to what the panels loaded', async () => {
      localStorage.setItem('cuflynx-working-dir', '/repo')
      loadWorkingDir.mockResolvedValueOnce({
        found: ['calibration'], missing: [], warnings: [], study_workflow: opened })
      const wrapper = shallowMount(App)
      await flushPromises()
      getWorkflow.mockResolvedValueOnce(described({ steps: { a: { status: 'done' } } }))
      wrapper.findComponent({ name: 'FileImport' }).vm.$emit('load-working-dir')
      await flushPromises()
      expect(wrapper.vm.loadedOutputsSummary).toContain('Loaded calibration')
      expect(wrapper.vm.loadedOutputsSummary).toContain(
        'Opened calibration workflow enterocyte (1 of 1 steps done)')
      wrapper.unmount()
    })
  })

  it('says why a folder with study inputs opened no model (#742)', async () => {
    localStorage.setItem('cuflynx-working-dir', '/w')
    loadWorkingDir.mockResolvedValueOnce({
      found: ['study inputs'], missing: [], warnings: [],
      study: { model: null, obs_data: '/w/o.json', params_for_id: '/w/p.json',
               no_model: 'the working dir stores models of several names (a, b), so none was chosen' } })
    const wrapper = shallowMount(App)
    await flushPromises()
    openStudyFromOutputs.mockClear()
    wrapper.findComponent({ name: 'FileImport' }).vm.$emit('load-working-dir')
    await flushPromises()
    expect(openStudyFromOutputs).not.toHaveBeenCalled()
    expect(wrapper.vm.loadedOutputsSummary).toBe('Loaded study inputs. Opened no model: '
      + 'the working dir stores models of several names (a, b), so none was chosen')
    wrapper.unmount()
  })

  describe('resizable RHS import column', () => {
    const dragTo = async (wrapper, clientX) => {
      await wrapper.find('[data-testid="rhs-handle"]').trigger('mousedown')
      window.dispatchEvent(new MouseEvent('mousemove', { clientX }))
      window.dispatchEvent(new MouseEvent('mouseup'))
      await nextTick()
    }

    beforeEach(() => localStorage.removeItem('cuflynx-rhs-width'))

    it('starts expanded, and the drag divider is always present', () => {
      const wrapper = shallowMount(App)
      expect(wrapper.find('[data-testid="rhs-handle"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="rhs-column"]').classes()).not.toContain('collapsed')
      expect(wrapper.vm.rhsWidth).toBeGreaterThan(0)
    })

    it('dragging the divider resizes the column width', async () => {
      const wrapper = shallowMount(App)
      await dragTo(wrapper, window.innerWidth - 350) // 350px from the right edge
      expect(wrapper.vm.rhsWidth).toBe(350)
      expect(wrapper.find('[data-testid="rhs-column"]').classes()).not.toContain('collapsed')
    })

    it('dragging fully to the right edge collapses (hides) the column', async () => {
      const wrapper = shallowMount(App)
      await dragTo(wrapper, window.innerWidth - 10) // past the snap threshold
      expect(wrapper.vm.rhsWidth).toBe(0)
      expect(wrapper.vm.rhsCollapsed).toBe(true)
      expect(wrapper.find('[data-testid="rhs-column"]').classes()).toContain('collapsed')
    })

    it('the tab drags the hidden column back out, and double-click restores it', async () => {
      const wrapper = shallowMount(App)
      await dragTo(wrapper, window.innerWidth - 10) // hide
      expect(wrapper.vm.rhsCollapsed).toBe(true)

      // drag the tab back out
      await dragTo(wrapper, window.innerWidth - 300)
      expect(wrapper.vm.rhsWidth).toBe(300)
      expect(wrapper.vm.rhsCollapsed).toBe(false)

      // hide again, then double-click the tab to restore the default width
      await dragTo(wrapper, window.innerWidth - 10)
      await wrapper.find('[data-testid="rhs-handle"]').trigger('dblclick')
      expect(wrapper.vm.rhsWidth).toBe(300)
    })
  })

  // The left column (params / sensitivity / calibration / uq) resizes the same
  // way, via a divider on its right edge (width = the pointer's x from the left).
  describe('resizable LHS column', () => {
    const dragTo = async (wrapper, clientX) => {
      await wrapper.find('[data-testid="lhs-handle"]').trigger('mousedown')
      window.dispatchEvent(new MouseEvent('mousemove', { clientX }))
      window.dispatchEvent(new MouseEvent('mouseup'))
      await nextTick()
    }

    beforeEach(() => localStorage.removeItem('cuflynx-lhs-width'))

    it('starts expanded with the drag divider present', () => {
      const wrapper = shallowMount(App)
      expect(wrapper.find('[data-testid="lhs-handle"]').exists()).toBe(true)
      expect(wrapper.vm.lhsWidth).toBeGreaterThan(0)
      expect(wrapper.find('[data-testid="lhs-column"]').classes()).not.toContain('collapsed')
    })

    it('drag resizes; dragging fully left collapses; the tab / dblclick restores', async () => {
      const wrapper = shallowMount(App)
      await dragTo(wrapper, 360) // 360px from the left edge
      expect(wrapper.vm.lhsWidth).toBe(360)

      await dragTo(wrapper, 10) // past the snap threshold -> hide
      expect(wrapper.vm.lhsWidth).toBe(0)
      expect(wrapper.vm.lhsCollapsed).toBe(true)
      expect(wrapper.find('[data-testid="lhs-column"]').classes()).toContain('collapsed')

      await dragTo(wrapper, 320) // drag the tab back out
      expect(wrapper.vm.lhsWidth).toBe(320)
      expect(wrapper.vm.lhsCollapsed).toBe(false)

      await dragTo(wrapper, 10)
      await wrapper.find('[data-testid="lhs-handle"]').trigger('dblclick')
      expect(wrapper.vm.lhsWidth).toBe(320)
    })
  })

  // The packaged desktop app has no default interpreter (its own executable is
  // the frozen bundle), so the choice must survive a restart or the user re-picks
  // it on every launch.
  describe('analysis interpreter persistence', () => {
    const BASE_CONFIG = {
      ca_dir: '',
      ca_exists: true,
      generated_model_format: 'cellml',
      solver: 'CVODE_myokit',
      solver_info: {},
      differentiable_operations: {},
    }

    it('hydrates the remembered interpreter without echoing it back', async () => {
      getConfig.mockResolvedValueOnce({
        ...BASE_CONFIG,
        python_path: '/venv/bin/python',
      })
      setConfig.mockClear()
      shallowMount(App)
      await flushPromises()

      // Hydration must not trigger a redundant write-back of the same value.
      expect(setConfig).not.toHaveBeenCalledWith(
        expect.objectContaining({ pythonPath: '/venv/bin/python' }),
      )
    })

    it('persists a reset to the bundled default (empty value POSTs)', async () => {
      // Start hydrated with a venv, then clear back to "" (Bundled). The watcher
      // must POST "" so the backend resets — not skip it as a no-op.
      getConfig.mockResolvedValueOnce({ ...BASE_CONFIG, python_path: '/venv/bin/python' })
      setConfig.mockClear()
      const wrapper = shallowMount(App)
      await flushPromises()

      wrapper.vm.pythonPath = ''
      await flushPromises()

      expect(setConfig).toHaveBeenCalledWith(expect.objectContaining({ pythonPath: '' }))
    })
  })

  // The CA dir is persisted machine-level and re-applied at every launch, so
  // without a way to clear it the picker was a one-way door: once set, the only
  // route back to the engine in the bundle was editing config.json by hand.
  describe('resetting the CA dir to the shipped libCUFLynx', () => {
    it('POSTs the empty string, which is the backend\'s reset signal', async () => {
      getConfig.mockResolvedValueOnce({ ca_dir: '/home/me/circulatory_autogen' })
      const wrapper = shallowMount(App)
      await flushPromises()
      setConfig.mockClear()

      await wrapper.vm.resetCaDir()
      await flushPromises()

      // '' rather than omitting the field: POST /api/config leaves the CA dir
      // alone when it is absent and clears it only when explicitly empty.
      expect(setConfig).toHaveBeenCalledWith('')
    })

    it('offers the reset only when a directory is actually set', async () => {
      getConfig.mockResolvedValueOnce({ ca_dir: '' })
      const wrapper = shallowMount(App)
      await flushPromises()
      expect(wrapper.vm.caDir).toBe('')
    })
  })

  // The global random seed (Settings popup) makes analysis runs reproducible; it
  // persists server-side like the interpreter choice, and defaults to none.
  describe('global random seed', () => {
    const BASE_CONFIG = {
      ca_dir: '',
      ca_exists: true,
      generated_model_format: 'cellml',
      solver: 'CVODE_myokit',
      solver_info: {},
      differentiable_operations: {},
    }

    it('hydrates the remembered seed without echoing it back', async () => {
      getConfig.mockResolvedValueOnce({ ...BASE_CONFIG, seed: 42 })
      setConfig.mockClear()
      const wrapper = shallowMount(App)
      await flushPromises()

      expect(wrapper.vm.seed).toBe(42)
      expect(setConfig).not.toHaveBeenCalledWith(expect.objectContaining({ seed: expect.anything() }))
    })

    it('captures and sends the seed when set', async () => {
      getConfig.mockResolvedValueOnce({ ...BASE_CONFIG, seed: null })
      setConfig.mockClear()
      const wrapper = shallowMount(App)
      await flushPromises()

      wrapper.vm.seed = 7
      await flushPromises()

      expect(setConfig).toHaveBeenCalledWith(expect.objectContaining({ seed: 7 }))
    })

    it('clears the seed by POSTing an empty value', async () => {
      getConfig.mockResolvedValueOnce({ ...BASE_CONFIG, seed: 7 })
      setConfig.mockClear()
      const wrapper = shallowMount(App)
      await flushPromises()

      wrapper.vm.seed = null
      await flushPromises()

      expect(setConfig).toHaveBeenCalledWith(expect.objectContaining({ seed: '' }))
    })
  })

  // Cores every run uses unless a panel overrides them (T-1048): top bar, left of the solver.
  describe('global cores', () => {
    const BASE_CONFIG = {
      ca_dir: '', ca_exists: true, generated_model_format: 'cellml', solver: 'CVODE_myokit',
      solver_info: {}, differentiable_operations: {},
    }

    it('sits left of the Solver chip, hydrates without echoing, and persists a change', async () => {
      getConfig.mockResolvedValueOnce({ ...BASE_CONFIG, num_cores: 4 })
      setConfig.mockClear()
      const wrapper = shallowMount(App)
      await flushPromises()

      const bar = wrapper.find('header.topbar').element
      const order = [...bar.querySelectorAll('[data-testid="cores-bar"], [data-testid="solver-chip"]')]
        .map((el) => el.dataset.testid)
      expect(order).toEqual(['cores-bar', 'solver-chip'])
      expect(wrapper.vm.numCores).toBe(4)
      expect(setConfig).not.toHaveBeenCalledWith(expect.objectContaining({ numCores: expect.anything() }))

      wrapper.vm.numCores = 2
      await flushPromises()
      expect(setConfig).toHaveBeenCalledWith({ numCores: 2 })
    })

    it('is invalid above 1 when the interpreter has no MPI launcher', async () => {
      getConfig.mockResolvedValueOnce({ ...BASE_CONFIG, num_cores: 4, mpiexec_available: false })
      const wrapper = shallowMount(App)
      await flushPromises()
      expect(wrapper.find('[data-testid="cores-input"]').attributes('invalid')).toBe('true')
    })
  })
})

// Regression for #84: switching the backend solver must update the LOCAL-SA
// gradient sources shown in the Sensitivity panel (cellml+CVODE_myokit -> FSA;
// casadi_python -> AD). PR #95 made the panel read the reactive /api/config
// gradient_sources; this drives the real App reactive path through a backend switch.
describe('App.vue sensitivity gradient sources track the backend (#84)', () => {
  const cellml = {
    ca_dir: '', ca_exists: true, generated_model_format: 'cellml',
    solver: 'CVODE_myokit', solver_info: {}, differentiable_operations: {},
    model_formats: ['cellml', 'python', 'casadi_python'],
    solvers_by_format: { cellml: ['CVODE_myokit'], python: ['solve_ivp'], casadi_python: ['casadi_integrator'] },
    default_solver_by_format: { cellml: 'CVODE_myokit', python: 'solve_ivp', casadi_python: 'casadi_integrator' },
    gradient_sources: [
      { value: 'FD', label: 'Finite difference', requires_all_differentiable: false },
      { value: 'FSA', label: 'Forward sensitivity (Myokit CVODES)', requires_all_differentiable: false },
    ],
  }
  const casadi = {
    ...cellml, generated_model_format: 'casadi_python', solver: 'casadi_integrator',
    gradient_sources: [
      { value: 'FD', label: 'Finite difference', requires_all_differentiable: false },
      { value: 'AD', label: 'Automatic differentiation (CasADi)', requires_all_differentiable: true },
    ],
  }

  it('swaps FSA for AD when switching cellml -> casadi_python (and back)', async () => {
    getConfig.mockResolvedValue({ ...cellml })
    setConfig.mockImplementation(async (payload) =>
      payload && payload.generatedModelFormat === 'casadi_python' ? { ...casadi } : { ...cellml },
    )
    const wrapper = shallowMount(App)
    await flushPromises()
    // initial: cellml -> FD + FSA
    expect(wrapper.vm.gradientSources.map((s) => s.value)).toEqual(['FD', 'FSA'])

    // user switches backend to casadi_python in Settings
    wrapper.vm.onFormatChange('casadi_python')
    await flushPromises()
    expect(wrapper.vm.gradientSources.map((s) => s.value)).toEqual(['FD', 'AD'])

    // and back
    wrapper.vm.onFormatChange('cellml')
    await flushPromises()
    expect(wrapper.vm.gradientSources.map((s) => s.value)).toEqual(['FD', 'FSA'])
  })
})

// #298: warn (orange) when the selected integrator can't produce the backend's
// analytic gradient (AD/FSA), and drop that source from the menus.
describe('App.vue gradient integrator suitability warning (#298)', () => {
  const base = {
    ca_dir: '', ca_exists: true, differentiable_operations: {},
    model_formats: ['cellml', 'casadi_python'],
    ad_suitable_methods: { casadi_integrator: ['collocation', 'rk', 'semi_implicit_euler', 'bdf'] },
    fsa_suitable_methods: { CVODE_myokit: ['CVODE'] },
    default_method_by_solver: { casadi_integrator: 'bdf' },
  }

  it('warns for an AD-unsuitable integrator (cvodes) and not for a suitable one (bdf)', async () => {
    getConfig.mockResolvedValue({
      ...base, generated_model_format: 'casadi_python', solver: 'casadi_integrator',
      solver_info: { method: 'cvodes' },
    })
    const wrapper = shallowMount(App)
    await flushPromises()
    expect(wrapper.vm.gradientIntegratorWarning).toContain('not available')
    expect(wrapper.vm.gradientIntegratorWarning).toContain('cvodes')

    // switching the integrator to a suitable one clears the warning
    wrapper.vm.solverInfo.method = 'bdf'
    await wrapper.vm.$nextTick()
    expect(wrapper.vm.gradientIntegratorWarning).toBe('')
  })

  it('warns for FSA-unsuitable cellml integrators', async () => {
    getConfig.mockResolvedValue({
      ...base, generated_model_format: 'cellml', solver: 'CVODE_myokit',
      solver_info: { method: 'other' },
    })
    const wrapper = shallowMount(App)
    await flushPromises()
    expect(wrapper.vm.gradientIntegratorWarning).toContain('FSA')
  })
  // Individual-plot maximize (issue #115): a per-plot button expands one output
  // plot to fill the middle window; a stale key (removed/regenerated plot) falls
  // back to the normal grid.
  describe('individual plot maximize', () => {
    it('toggles the maximized plot key on and off', () => {
      const wrapper = shallowMount(App)
      expect(wrapper.vm.maximizedPlot).toBe(null)
      wrapper.vm.toggleMaximizePlot('exp0:x')
      expect(wrapper.vm.maximizedPlot).toBe('exp0:x')
      // clicking the same plot restores the grid
      wrapper.vm.toggleMaximizePlot('exp0:x')
      expect(wrapper.vm.maximizedPlot).toBe(null)
      // switching directly to another plot
      wrapper.vm.toggleMaximizePlot('exp0:x')
      wrapper.vm.toggleMaximizePlot('exp0:y')
      expect(wrapper.vm.maximizedPlot).toBe('exp0:y')
    })

    it('effectiveMaximized ignores a key with no matching plot cell', () => {
      const wrapper = shallowMount(App)
      // No sim has run, so there are no plot cells: a set key must not blank the view.
      wrapper.vm.toggleMaximizePlot('does-not-exist')
      expect(wrapper.vm.maximizedPlot).toBe('does-not-exist')
      expect(wrapper.vm.effectiveMaximized).toBe(null)
    })
  })
})

// Issue #124: "Add plot" can put another variable on the x axis instead of time
// (the PV-loop use case), so a phase-plane cell renders and both variables are
// requested from the engine.
describe('App.vue plot one variable against another (#124)', () => {
  const VARS = {
    params: [],
    odes: ['heart/V_lv', 'heart/P_lv'],
    algebraic: [],
    all_names: [],
  }

  // No model id: runSimulation() short-circuits, so the seeded result survives.
  const mountWithResult = async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.variables.value = { ...VARS }
    wrapper.vm.sim.setResult({
      time: [0, 1, 2],
      outputs: { 'heart/V_lv': [1, 2, 3], 'heart/P_lv': [4, 5, 6] },
    })
    await nextTick()
    return wrapper
  }

  const addPlot = async (wrapper, qname, xqname) => {
    wrapper.vm.openAddPlot({ key: 'single', expIdx: 0, label: '' })
    wrapper.vm.addPlotVar = qname
    wrapper.vm.addPlotXVar = xqname
    await nextTick()
    wrapper.vm.confirmAddPlot()
    await flushPromises()
  }

  it('requests both variables and renders a "y vs x" cell', async () => {
    const wrapper = await mountWithResult()
    await addPlot(wrapper, 'heart/P_lv', 'heart/V_lv')

    // Both axes must be requested, else the engine never returns the x series.
    expect([...wrapper.vm.extraOutputNames].sort()).toEqual([
      'heart/P_lv',
      'heart/V_lv',
    ])

    // The title names the y variable only — it reads as the y-axis label, and
    // the x variable is named under the x axis instead.
    const cell = wrapper.vm.plotGroups[0].cells.find((c) => c.removeId)
    expect(cell.title).toBe('heart/P_lv')
    expect(cell.xLabel).toBe('heart/V_lv')
    expect(cell.simResult.xValues).toEqual([1, 2, 3])

    const panel = wrapper
      .findAllComponents({ name: 'PlotPanel' })
      .find((p) => p.props('xLabel') === 'heart/V_lv')
    expect(panel).toBeTruthy()
    expect(panel.props('title')).toBe('heart/P_lv')
  })

  it('defaults the x axis to time, keeping the plain time-series plot', async () => {
    const wrapper = await mountWithResult()
    wrapper.vm.openAddPlot({ key: 'single', expIdx: 0, label: '' })
    expect(wrapper.vm.addPlotXVar).toBe('time')
    expect(wrapper.vm.addPlotXChoices.map((c) => c.value)).toEqual([
      'time',
      'heart/V_lv',
      'heart/P_lv',
    ])

    await addPlot(wrapper, 'heart/P_lv', 'time')
    expect(wrapper.vm.extraOutputNames).toEqual(['heart/P_lv'])
    const cell = wrapper.vm.plotGroups[0].cells.find((c) => c.removeId)
    expect(cell.title).toBe('heart/P_lv')
    expect(cell.xLabel).toBeUndefined()
    expect(cell.simResult.xValues).toBeUndefined()
  })

  it('still offers the same y against a different x axis', async () => {
    const wrapper = await mountWithResult()
    await addPlot(wrapper, 'heart/P_lv', 'heart/V_lv')

    wrapper.vm.openAddPlot({ key: 'single', expIdx: 0, label: '' })
    // Same x axis: that plot already exists.
    wrapper.vm.addPlotXVar = 'heart/V_lv'
    await nextTick()
    expect(wrapper.vm.addPlotChoices.map((c) => c.value)).not.toContain('heart/P_lv')
    // Against time it is a different plot, so it is offered again.
    wrapper.vm.addPlotXVar = 'time'
    await nextTick()
    expect(wrapper.vm.addPlotChoices.map((c) => c.value)).toContain('heart/P_lv')
  })

  describe('switching the axes', () => {
    it('swaps which variable is on which axis', async () => {
      const wrapper = await mountWithResult()
      await addPlot(wrapper, 'heart/P_lv', 'heart/V_lv')
      const id = wrapper.vm.plotGroups[0].cells.find((c) => c.removeId).removeId

      wrapper.vm.switchExtraPlotAxes(id)
      await nextTick()

      const cell = wrapper.vm.plotGroups[0].cells.find((c) => c.removeId)
      expect(cell.title).toBe('heart/V_lv')
      expect(cell.xLabel).toBe('heart/P_lv')
      expect(cell.simResult.outputs).toEqual({ 'heart/V_lv': [1, 2, 3] })
      expect(cell.simResult.xValues).toEqual([4, 5, 6])
    })

    it('is its own inverse', async () => {
      const wrapper = await mountWithResult()
      await addPlot(wrapper, 'heart/P_lv', 'heart/V_lv')
      const id = wrapper.vm.plotGroups[0].cells.find((c) => c.removeId).removeId
      wrapper.vm.switchExtraPlotAxes(id)
      wrapper.vm.switchExtraPlotAxes(id)
      await nextTick()
      const cell = wrapper.vm.plotGroups[0].cells.find((c) => c.removeId)
      expect(cell.title).toBe('heart/P_lv')
      expect(cell.xLabel).toBe('heart/V_lv')
    })

    // Both series were already requested for the phase-plane plot, so swapping
    // them is a relabelling — it must not need another run.
    it('needs no re-run, since both series are already requested', async () => {
      const wrapper = await mountWithResult()
      await addPlot(wrapper, 'heart/P_lv', 'heart/V_lv')
      const id = wrapper.vm.plotGroups[0].cells.find((c) => c.removeId).removeId
      wrapper.vm.switchExtraPlotAxes(id)
      await nextTick()
      expect([...wrapper.vm.extraOutputNames].sort()).toEqual([
        'heart/P_lv',
        'heart/V_lv',
      ])
    })

    // A time series has nothing to swap in for time, so it is not offered.
    it('does nothing for a plain time-series plot', async () => {
      const wrapper = await mountWithResult()
      await addPlot(wrapper, 'heart/P_lv', 'time')
      const id = wrapper.vm.plotGroups[0].cells.find((c) => c.removeId).removeId
      wrapper.vm.switchExtraPlotAxes(id)
      await nextTick()
      const cell = wrapper.vm.plotGroups[0].cells.find((c) => c.removeId)
      expect(cell.title).toBe('heart/P_lv')
      expect(cell.xLabel).toBeUndefined()
    })
  })
})

// Issue #196: overlay several variables on one plot, added from a button on the
// plot itself, and taken off again the same way.
describe('App.vue several variables on one plot (#196)', () => {
  const VARS = {
    params: [],
    odes: ['heart/V_lv', 'heart/P_lv'],
    algebraic: ['heart/V_rv'],
    all_names: [],
    units: { 'heart/V_lv': 'mL', 'heart/P_lv': 'mmHg', 'heart/V_rv': 'mL' },
  }
  const OUTPUTS = {
    'heart/V_lv': [1, 2, 3],
    'heart/P_lv': [4, 5, 6],
    'heart/V_rv': [7, 8, 9],
  }

  // No model id: runSimulation() short-circuits, so the seeded result survives.
  const mountWithResult = async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.variables.value = { ...VARS }
    wrapper.vm.sim.setResult({ time: [0, 1, 2], outputs: { ...OUTPUTS } })
    await nextTick()
    return wrapper
  }

  // A plot of one variable, which is where overlaying is worth testing: the
  // combined manual cell already draws everything.
  const addPlot = async (wrapper, qname) => {
    wrapper.vm.openAddPlot({ key: 'single', expIdx: 0, label: '' })
    wrapper.vm.addPlotVar = qname
    await nextTick()
    wrapper.vm.confirmAddPlot()
    await flushPromises()
  }

  const extraCell = (wrapper) =>
    wrapper.vm.plotGroups[0].cells.find((c) => c.removeId)

  const overlay = async (wrapper, cell, qname) => {
    wrapper.vm.openPlotVars(cell)
    wrapper.vm.plotVarsPick = qname
    await nextTick()
    wrapper.vm.confirmPlotVar()
    await flushPromises()
  }

  it('draws the added variable alongside the plot\'s own', async () => {
    const wrapper = await mountWithResult()
    await addPlot(wrapper, 'heart/V_lv')
    await overlay(wrapper, extraCell(wrapper), 'heart/V_rv')

    const cell = extraCell(wrapper)
    expect(Object.keys(cell.simResult.outputs)).toEqual(['heart/V_lv', 'heart/V_rv'])
    expect(cell.simResult.outputs['heart/V_rv']).toEqual([7, 8, 9])
    // The plot keeps its identity: the overlay is an addition, not a rename.
    expect(cell.title).toBe('heart/V_lv')
  })

  // Without this the cell would draw an empty trace: the engine only returns
  // what the run asked for.
  it('asks the engine for the overlaid variable', async () => {
    const wrapper = await mountWithResult()
    await addPlot(wrapper, 'heart/V_lv')
    await overlay(wrapper, extraCell(wrapper), 'heart/V_rv')
    expect([...wrapper.vm.extraOutputNames].sort()).toEqual([
      'heart/V_lv',
      'heart/V_rv',
    ])
  })

  // The comparison is the whole point of overlaying; silently losing it on the
  // next slider drag would make the feature useless.
  it('survives a re-run', async () => {
    const wrapper = await mountWithResult()
    await addPlot(wrapper, 'heart/V_lv')
    await overlay(wrapper, extraCell(wrapper), 'heart/V_rv')

    wrapper.vm.sim.setResult({
      time: [0, 1, 2],
      outputs: { ...OUTPUTS, 'heart/V_rv': [70, 80, 90] },
    })
    await nextTick()

    expect(extraCell(wrapper).simResult.outputs['heart/V_rv']).toEqual([70, 80, 90])
  })

  it('takes the variable off again without touching the plot', async () => {
    const wrapper = await mountWithResult()
    await addPlot(wrapper, 'heart/V_lv')
    const cell = extraCell(wrapper)
    await overlay(wrapper, cell, 'heart/V_rv')

    wrapper.vm.removePlotVar('heart/V_rv')
    await nextTick()

    expect(Object.keys(extraCell(wrapper).simResult.outputs)).toEqual(['heart/V_lv'])
    expect(wrapper.vm.extraOutputNames).toEqual(['heart/V_lv'])
  })

  it('only offers variables the plot is not already drawing', async () => {
    const wrapper = await mountWithResult()
    await addPlot(wrapper, 'heart/V_lv')
    wrapper.vm.openPlotVars(extraCell(wrapper))
    await nextTick()
    expect(wrapper.vm.plotVarsChoices).not.toContain('heart/V_lv')
    expect(wrapper.vm.plotVarsChoices).toContain('heart/V_rv')

    await overlay(wrapper, extraCell(wrapper), 'heart/V_rv')
    expect(wrapper.vm.plotVarsChoices).not.toContain('heart/V_rv')
  })

  // Only what the user added can be removed: taking away the cell's own
  // variable would leave an empty plot where "remove plot" was meant.
  it('lists what is drawn, marking only the overlays as removable', async () => {
    const wrapper = await mountWithResult()
    await addPlot(wrapper, 'heart/V_lv')
    await overlay(wrapper, extraCell(wrapper), 'heart/V_rv')
    expect(wrapper.vm.plotVarsDrawn).toEqual(['heart/V_lv', 'heart/V_rv'])
    expect(wrapper.vm.plotVarsAdded).toEqual(['heart/V_rv'])
  })

  describe('units', () => {
    it('keeps the axis unit when the variables agree', async () => {
      const wrapper = await mountWithResult()
      await addPlot(wrapper, 'heart/V_lv')
      await overlay(wrapper, extraCell(wrapper), 'heart/V_rv')
      const cell = extraCell(wrapper)
      expect(cell.yUnit).toBe('mL')
      expect(cell.mixedUnits).toBe(false)
    })

    // Allowed, not forbidden — but the plot must stop claiming a unit, and say
    // why rather than looking like a model that declares none.
    it('drops the axis unit and flags the plot when they do not', async () => {
      const wrapper = await mountWithResult()
      await addPlot(wrapper, 'heart/V_lv')
      await overlay(wrapper, extraCell(wrapper), 'heart/P_lv')
      const cell = extraCell(wrapper)
      expect(cell.yUnit).toBe('')
      expect(cell.mixedUnits).toBe(true)
    })

    // Warn before the line is drawn: afterwards the only signal is an axis that
    // has quietly lost its label.
    it('warns in the picker, naming both units', async () => {
      const wrapper = await mountWithResult()
      await addPlot(wrapper, 'heart/V_lv')
      wrapper.vm.openPlotVars(extraCell(wrapper))
      wrapper.vm.plotVarsPick = 'heart/P_lv'
      await nextTick()
      expect(wrapper.vm.plotVarsUnitWarning).toContain('mmHg')
      expect(wrapper.vm.plotVarsUnitWarning).toContain('mL')

      wrapper.vm.plotVarsPick = 'heart/V_rv'
      await nextTick()
      expect(wrapper.vm.plotVarsUnitWarning).toBe('')
    })
  })

  it('offers the affordance on every output plot', async () => {
    const wrapper = await mountWithResult()
    await addPlot(wrapper, 'heart/V_lv')
    // Both the combined manual cell and the added one can take an overlay.
    for (const cell of wrapper.vm.plotGroups[0].cells) expect(cell.addable).toBe(true)
  })

  // A new model has different variables, so overlays naming the old one's are
  // meaningless — and the cell keys they hang off are gone too.
  it('forgets the overlays when a new model is loaded', async () => {
    const wrapper = await mountWithResult()
    await addPlot(wrapper, 'heart/V_lv')
    await overlay(wrapper, extraCell(wrapper), 'heart/V_rv')
    expect(wrapper.vm.plotVars).not.toEqual({})

    await wrapper.vm.onModelLoaded({ model_id: 'm2', name: 'other' })
    await flushPromises()
    expect(wrapper.vm.plotVars).toEqual({})
  })
})

// Multi-core runs need an MPI launcher from the selected interpreter's own env
// (#75). Nothing used to say which interpreter provides one, so the capability
// was undiscoverable — the picker now marks the ones that enable Cores > 1.
describe('App.vue interpreter MPI marker', () => {
  const CONFIG = {
    ca_dir: '',
    ca_exists: true,
    generated_model_format: 'cellml',
    solver: 'CVODE_myokit',
    solver_info: {},
    differentiable_operations: {},
  }
  const MPI_PY = {
    path: '/venv/bin/python',
    version: '3.11.4',
    ready: true,
    missing: [],
    mpi: true,
    mpiexec: '/venv/bin/mpiexec',
  }
  const PLAIN_PY = {
    path: '/usr/bin/python3',
    version: '3.10.6',
    ready: true,
    missing: [],
    mpi: false,
    mpiexec: null,
  }

  // A launcher on PATH but not in the interpreter's own environment: runs still
  // work (resolve_mpiexec falls back), so this is neither ✓ nor ✗.
  const PATH_PY = {
    path: '/usr/bin/python3.12',
    version: '3.12.1',
    ready: true,
    missing: [],
    mpi: false,
    mpiexec: '/usr/bin/mpiexec',
  }

  const mountWith = async (pythons, selected, extra = {}) => {
    getCalibrationPythons.mockResolvedValueOnce({ pythons })
    getConfig.mockResolvedValueOnce({ ...CONFIG, python_path: selected, ...extra })
    const wrapper = shallowMount(App)
    await flushPromises()
    return wrapper
  }
  const labelFor = (wrapper, path) =>
    wrapper.vm.pythonOptions.find((o) => o.value === path).label

  // #603: a libCellML older than CA needs passed the import check and failed deep in a
  // BE_batched_c build.
  const OLD_CELLML_PY = { ...PLAIN_PY, libcellml_version: '0.6.3', libcellml_min: '0.7.2', libcellml_too_old: true }

  it('names an old libCellML and the minimum in the picker (#603)', async () => {
    const wrapper = await mountWith([OLD_CELLML_PY], '')
    expect(labelFor(wrapper, OLD_CELLML_PY.path)).toContain('libCellML 0.6.3 (BE_batched_c needs ≥ 0.7.2)')
  })

  it('warns on the bar when BE_batched_c runs on an old libCellML (#603)', async () => {
    const wrapper = await mountWith([OLD_CELLML_PY], OLD_CELLML_PY.path, { solver: 'BE_batched_c' })
    wrapper.vm.solver = 'BE_batched_c'
    await flushPromises()
    const chip = wrapper.find('[data-testid="python-libcellml-warning"]')
    expect(chip.exists()).toBe(true)
    expect(chip.attributes('title')).toContain('≥ 0.7.2')
    wrapper.vm.solver = 'CVODE_myokit'
    await flushPromises()
    expect(wrapper.find('[data-testid="python-libcellml-warning"]').exists()).toBe(false)
  })

  it('marks only the MPI-capable interpreter in the picker', async () => {
    const wrapper = await mountWith([MPI_PY, PLAIN_PY], '')
    expect(labelFor(wrapper, MPI_PY.path)).toContain('MPI ✓')
    expect(labelFor(wrapper, PLAIN_PY.path)).not.toContain('MPI')
  })

  it('shows the launcher path in the chip tooltip for the selected interpreter', async () => {
    const wrapper = await mountWith([MPI_PY, PLAIN_PY], MPI_PY.path)
    const chip = wrapper.find('[data-testid="python-mpi"]')
    expect(chip.text()).toContain('MPI ✓')
    expect(chip.attributes('title')).toContain('/venv/bin/mpiexec')
  })

  it('flags an interpreter without a launcher of its own', async () => {
    const wrapper = await mountWith([MPI_PY, PLAIN_PY], PLAIN_PY.path)
    const chip = wrapper.find('[data-testid="python-mpi"]')
    expect(chip.text()).toContain('MPI ✗')
    expect(chip.attributes('title')).toContain('Cores > 1 unavailable')
  })

  it('says nothing about MPI when the server reported no status at all', async () => {
    // A browsed path the server didn't discover, on a config carrying no
    // `mpiexec_available`: unknown, not "no MPI". Saying nothing is only right
    // while there is genuinely nothing to say -- see the two tests below, where
    // the server *has* answered.
    const wrapper = await mountWith([MPI_PY], '/elsewhere/python')
    expect(wrapper.find('[data-testid="python-mpi"]').exists()).toBe(false)
  })

  // The packaged app's default: no interpreter configured, so nothing matches
  // the probed list, and analyses run in the bundle -- whose own MPICH the
  // server resolves happily. The badge used to vanish entirely here, which was
  // reported as "I don't have the MPI tick, but MPI is working fine". The
  // server's answer is not a guess: `mpiexec_available` comes from the same
  // `resolve_mpiexec` the run itself calls.
  it('reports MPI from the server when no interpreter is configured', async () => {
    const wrapper = await mountWith([], '', { mpiexec_available: true })
    const chip = wrapper.find('[data-testid="python-mpi"]')
    expect(chip.exists()).toBe(true)
    expect(chip.text()).toContain('MPI ✓')
  })

  it('reports the absence the same way, rather than hiding it', async () => {
    const wrapper = await mountWith([], '', { mpiexec_available: false })
    const chip = wrapper.find('[data-testid="python-mpi"]')
    expect(chip.text()).toContain('MPI ✗')
    expect(chip.attributes('title')).toContain('Cores > 1 unavailable')
  })

  // A PATH launcher still runs (resolve_mpiexec falls back to it), so reporting
  // "Cores > 1 unavailable" would contradict a machine where multi-core works.
  // It is a distinct state because it is the one that can mismatch mpi4py.
  it('distinguishes a PATH launcher from one in the interpreter itself', async () => {
    const wrapper = await mountWith([PATH_PY], PATH_PY.path)
    const chip = wrapper.find('[data-testid="python-mpi"]')
    expect(chip.text()).toContain('MPI (system)')
    expect(chip.attributes('title')).toContain('/usr/bin/mpiexec')
    expect(chip.attributes('title')).toContain('PATH')
    // Not offered as the recommended pick in the dropdown, though.
    expect(labelFor(wrapper, PATH_PY.path)).not.toContain('MPI ✓')
  })

  it('says Cores > 1 is unavailable only when no launcher resolves at all', async () => {
    const wrapper = await mountWith([PLAIN_PY], PLAIN_PY.path)
    expect(wrapper.find('[data-testid="python-mpi"]').attributes('title')).toContain(
      'Cores > 1 unavailable',
    )
  })

  // Regression (#75 follow-up): the server resolves "" to a concrete
  // interpreter and reports that path back, so choosing "Server default" used
  // to (a) bounce the picker onto that path on the next load and (b) drop the
  // MPI chip, making an MPI-capable default look like it had lost MPI.
  describe('server default', () => {
    it('stays selected when the server reports the path it resolves to', async () => {
      const wrapper = await mountWith([MPI_PY], MPI_PY.path, {
        python_default: MPI_PY.path,
      })
      expect(wrapper.vm.pythonPath).toBe('')
    })

    it('keeps an explicit pick that is not the default', async () => {
      const wrapper = await mountWith([MPI_PY, PLAIN_PY], MPI_PY.path, {
        python_default: PLAIN_PY.path,
      })
      expect(wrapper.vm.pythonPath).toBe(MPI_PY.path)
    })

    it('reports the MPI support of the default interpreter, not silence', async () => {
      const wrapper = await mountWith([MPI_PY], MPI_PY.path, {
        python_default: MPI_PY.path,
      })
      const chip = wrapper.find('[data-testid="python-mpi"]')
      expect(chip.exists()).toBe(true)
      expect(chip.text()).toContain('MPI ✓')
      expect(chip.attributes('title')).toContain('/venv/bin/mpiexec')
    })

    it('names the interpreter the default resolves to, and marks its MPI', async () => {
      const wrapper = await mountWith([MPI_PY], '', { python_default: MPI_PY.path })
      const label = labelFor(wrapper, '')
      expect(label).toContain('Server default')
      expect(label).toContain(MPI_PY.path)
      expect(label).toContain('MPI ✓')
    })

    it('stays a bare label when the default is unknown (packaged: no external)', async () => {
      const wrapper = await mountWith([MPI_PY], '', { python_default: '' })
      expect(labelFor(wrapper, '')).toBe('Server default')
      expect(wrapper.find('[data-testid="python-mpi"]').exists()).toBe(false)
    })
  })
})

// Issue #105: a Settings toggle (default OFF, per the issue discussion) that pops
// a browser notification when a calibration / sensitivity / UQ run ends. The
// preference is client-side only, so it lives in localStorage like the theme.
describe('App.vue notify-when-long-runs-finish setting (#105)', () => {
  beforeEach(() => {
    localStorage.removeItem('cuflynx-notify-on-finish')
    setNotificationCtor(undefined)
  })
  afterEach(() => setNotificationCtor(undefined))

  it('defaults to OFF for a fresh user', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    expect(wrapper.vm.notifyOnFinish).toBe(false)
    // …and nothing is written to localStorage just by mounting.
    expect(localStorage.getItem('cuflynx-notify-on-finish')).toBe(null)
  })

  it('restores a remembered "on" from localStorage', async () => {
    localStorage.setItem('cuflynx-notify-on-finish', '1')
    const wrapper = shallowMount(App)
    await flushPromises()
    expect(wrapper.vm.notifyOnFinish).toBe(true)
  })

  it('persists the choice and requests permission when switched on', async () => {
    const Ctor = function () {}
    Ctor.permission = 'default'
    Ctor.requestPermission = vi.fn().mockResolvedValue('granted')
    setNotificationCtor(Ctor)

    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.notifyOnFinish = true
    await flushPromises()

    expect(Ctor.requestPermission).toHaveBeenCalled()
    expect(localStorage.getItem('cuflynx-notify-on-finish')).toBe('1')
    expect(wrapper.vm.notifyWarning).toBe('')
  })

  it('surfaces a denial inline instead of leaving a dead toggle', async () => {
    const Ctor = function () {}
    Ctor.permission = 'default'
    Ctor.requestPermission = vi.fn().mockResolvedValue('denied')
    setNotificationCtor(Ctor)

    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.notifyOnFinish = true
    await flushPromises()

    // notifyWarning drives the [data-testid="notify-warning"] row in Settings.
    expect(wrapper.vm.notifyWarning).toContain('blocked')
    // The toggle itself stays on — the user asked for it; we just say why it can't work.
    expect(wrapper.vm.notifyOnFinish).toBe(true)
  })

  it('explains an unsupported browser (no Notification API)', async () => {
    setNotificationCtor(null)
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.notifyOnFinish = true
    await flushPromises()
    expect(wrapper.vm.notifyWarning).toContain('does not support')
  })

  it('clears the warning and persists "off" when switched back off', async () => {
    setNotificationCtor(null)
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.notifyOnFinish = true
    await flushPromises()
    wrapper.vm.notifyOnFinish = false
    await flushPromises()
    expect(wrapper.vm.notifyWarning).toBe('')
    expect(localStorage.getItem('cuflynx-notify-on-finish')).toBe('0')
  })
})

// Issue #126: "Save current" also stores the traces those values produced, and
// the saved runs can be ticked back on to compare against the live one.
describe('App.vue saved-run overlays (#126)', () => {
  const VARS = { params: [], odes: ['m/x'], algebraic: [], all_names: [] }
  const RUN = {
    prefix: 'run_a',
    path: '/out/run_a_outputs.json',
    saved_at: '2026-01-02T00:00:00+00:00',
    params: { 'm/x': 1 },
    variables: ['m/x'],
  }

  const mountWithResult = async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.variables.value = { ...VARS }
    wrapper.vm.sim.setResult({ time: [0, 1, 2], outputs: { 'm/x': [1, 2, 3] } })
    await nextTick()
    return wrapper
  }

  it('saves the traces alongside the parameters', async () => {
    const wrapper = await mountWithResult()
    wrapper.vm.model.modelId.value = 'model-1'
    simulate.mockResolvedValue({ time: [0, 1, 2], outputs: { 'm/x': [1, 2, 3] } })
    await wrapper.vm.onSaveParams({ filename: 'run_a.npy' })
    await flushPromises()

    const [, , filename, , result] = saveParams.mock.calls.at(-1)
    expect(filename).toBe('run_a.npy')
    expect(result.outputs['m/x']).toEqual([1, 2, 3])
  })

  // Issue #148: the displayed run only holds what was on screen, so a saved run
  // built from it has nothing to show on a plot added afterwards.
  describe('covering plots that do not exist yet', () => {
    const ALL_VARS = { params: [], odes: ['m/x'], algebraic: ['m/y'], all_names: [] }

    // A run is a protocol run now -- the window is the protocol's -- so the
    // displayed run is one experiment and the wider re-run is another.
    const mountForSave = async () => {
      const wrapper = shallowMount(App)
      await flushPromises()
      wrapper.vm.model.modelId.value = 'model-1'
      wrapper.vm.model.variables.value = { ...ALL_VARS }
      wrapper.vm.obs.setObsData({
        protocol_info: { pre_times: [0], sim_times: [[1]] },
        data_items: [],
      })
      await drainAutoRun()
      // On screen: states only, which is what a live run asks for.
      wrapper.vm.sim.setExperiments([{ time: [0, 1], outputs: { 'm/x': [1, 2] } }])
      await nextTick()
      return wrapper
    }

    it('re-runs asking for every plottable variable', async () => {
      const wrapper = await mountForSave()
      runProtocol.mockClear()
      runProtocol.mockResolvedValue({
        experiments: [{ time: [0, 1], outputs: { 'm/x': [1, 2], 'm/y': [3, 4] } }],
      })

      await wrapper.vm.onSaveParams({ filename: 'run_a.npy' })
      await flushPromises()

      expect(runProtocol).toHaveBeenCalledTimes(1)
      expect(runProtocol.mock.calls[0][2].outputs).toEqual(
        expect.arrayContaining(['m/x', 'm/y']),
      )
      // ...and the algebraic variable, absent from the displayed run, is saved.
      expect(saveParams.mock.calls.at(-1)[4].experiments[0].outputs['m/y']).toEqual([3, 4])
    })

    // The pooled figures place a null input at the value it had in its own sub-experiment.
    it('asks a live run for an input that is null in some sub-experiment', async () => {
      const wrapper = await mountForSave()
      runProtocol.mockClear()
      wrapper.vm.obs.setObsData({
        protocol_info: {
          pre_times: [0], sim_times: [[1, 1]],
          params_to_change: { 'global/G': [[12, null]], 'm/k': [[1, 2]] },
        },
        data_items: [],
      })
      await drainAutoRun()
      expect(runProtocol.mock.calls.at(-1)[2].outputs).toContain('global/G')
      expect(runProtocol.mock.calls.at(-1)[2].outputs).not.toContain('m/k')
    })

    // A solver failure while widening the outputs must not cost the save.
    it('falls back to the displayed run when the wider run fails', async () => {
      const wrapper = await mountForSave()
      runProtocol.mockRejectedValue(new Error('solver failed'))

      await wrapper.vm.onSaveParams({ filename: 'run_a.npy' })
      await flushPromises()

      expect(saveParams).toHaveBeenCalled()
      expect(saveParams.mock.calls.at(-1)[4].experiments[0].outputs['m/x']).toEqual([1, 2])
      runProtocol.mockResolvedValue({ experiments: [] })
    })

    it('saves the displayed run when no model is loaded', async () => {
      const wrapper = shallowMount(App)
      await flushPromises()
      wrapper.vm.sim.setResult({ time: [0], outputs: { 'm/x': [1] } })
      simulate.mockClear()
      runProtocol.mockClear()
      await wrapper.vm.onSaveParams({ filename: 'run_a.npy' })
      await flushPromises()
      expect(runProtocol).not.toHaveBeenCalled()
      expect(simulate).not.toHaveBeenCalled()
    })
  })

  it('saves a protocol run as its experiments, not a flattened trace', async () => {
    const wrapper = await mountWithResult()
    wrapper.vm.sim.setExperiments([
      { time: [0, 1], outputs: { 'm/x': [1, 2] } },
      { time: [0, 1], outputs: { 'm/x': [3, 4] } },
    ])
    await nextTick()
    await wrapper.vm.onSaveParams({ filename: 'run_a.npy' })
    await flushPromises()

    const result = saveParams.mock.calls.at(-1)[4]
    expect(result.experiments).toHaveLength(2)
  })

  // The parameters are what the user asked to save; the traces ride along.
  it('reports a failed outputs write without pretending nothing saved', async () => {
    saveParams.mockResolvedValueOnce({
      path: '/out/run_a.npy',
      outputs_path: null,
      outputs_error: 'could not write the saved outputs to /out: disk full',
    })
    const wrapper = await mountWithResult()
    await wrapper.vm.onSaveParams({ filename: 'run_a.npy' })
    await flushPromises()
    expect(wrapper.vm.sim.message.value).toContain('Parameters saved, but')
    expect(wrapper.vm.sim.message.value).toContain('disk full')
  })

  it('refreshes the saved list after a save', async () => {
    listSavedRuns.mockResolvedValue({ runs: [RUN] })
    const wrapper = await mountWithResult()
    await wrapper.vm.onSaveParams({ filename: 'run_a.npy' })
    await flushPromises()
    expect(wrapper.vm.savedRuns.items.value.map((r) => r.prefix)).toEqual(['run_a'])
  })

  it('a ticked run reaches the plot cell as an overlay', async () => {
    listSavedRuns.mockResolvedValue({ runs: [RUN] })
    loadSavedRun.mockResolvedValue({
      prefix: 'run_a',
      params: { 'm/x': 1 },
      time: [0, 1, 2],
      outputs: { 'm/x': [9, 9, 9] },
    })
    const wrapper = await mountWithResult()
    await wrapper.vm.savedRuns.refresh('/out')
    await wrapper.vm.onToggleSavedRun('run_a')
    await nextTick()

    const cell = wrapper.vm.plotGroups[0].cells[0]
    expect(cell.savedSeries).toHaveLength(1)
    expect(cell.savedSeries[0]).toMatchObject({ prefix: 'run_a', values: [9, 9, 9] })
    expect(cell.savedSeries[0].color).toBeTruthy()
  })

  it('unticking it removes the overlay again', async () => {
    listSavedRuns.mockResolvedValue({ runs: [RUN] })
    loadSavedRun.mockResolvedValue({
      prefix: 'run_a',
      params: {},
      time: [0],
      outputs: { 'm/x': [9] },
    })
    const wrapper = await mountWithResult()
    await wrapper.vm.savedRuns.refresh('/out')
    await wrapper.vm.onToggleSavedRun('run_a')
    await wrapper.vm.onToggleSavedRun('run_a')
    await nextTick()
    expect(wrapper.vm.plotGroups[0].cells[0].savedSeries).toEqual([])
  })
})

// The calibration best fit is tickable in the same list (#126): its values are
// known as soon as calibration finishes, its traces only once the model is run
// at them.
describe('App.vue best-fit overlay (#126)', () => {
  const VARS = { params: [], odes: ['m/x'], algebraic: [], all_names: [] }

  const mountWithFit = async (best = { 'm/alpha': 9 }) => {
    listSavedRuns.mockResolvedValue({ runs: [] })
    const wrapper = shallowMount(App)
    await flushPromises()
    // A model id is what makes hasModel true, and a protocol_info is what gives
    // the run a window -- without both there is nothing to run the fit against.
    wrapper.vm.model.modelId.value = 'model-1'
    wrapper.vm.model.variables.value = { ...VARS }
    wrapper.vm.obs.setObsData({
      protocol_info: { pre_times: [0], sim_times: [[1]] },
      data_items: [{ data_item_name: 'm/x', operands: ['m/x'], plot_type: 'horizontal' }],
    })
    await drainAutoRun()
    wrapper.vm.sim.setExperiments([{ time: [0, 1], outputs: { 'm/x': [1, 2] } }])
    wrapper.vm.calib.bestParams.value = best
    await flushPromises()
    return wrapper
  }

  it('offers the best fit as soon as a calibration produces one', async () => {
    const wrapper = await mountWithFit()
    const items = wrapper.vm.savedRuns.items.value
    expect(items[0]).toMatchObject({ prefix: 'best fit', virtual: true })
    expect(items[0].params).toEqual({ 'm/alpha': 9 })
  })

  it('offers nothing before a calibration has run', async () => {
    listSavedRuns.mockResolvedValue({ runs: [] })
    const wrapper = shallowMount(App)
    await flushPromises()
    expect(wrapper.vm.savedRuns.items.value).toEqual([])
  })

  it('runs the model at the fitted values only when ticked', async () => {
    const wrapper = await mountWithFit()
    runProtocol.mockClear()
    runProtocol.mockResolvedValue({
      experiments: [{ time: [0, 1], outputs: { 'm/x': [5, 6] } }],
    })

    await wrapper.vm.onToggleSavedRun('best fit')
    await flushPromises()

    expect(runProtocol).toHaveBeenCalledTimes(1)
    // The fit only names calibrated params; the rest stay where the sliders are.
    expect(runProtocol.mock.calls[0][1]).toMatchObject({ 'm/alpha': 9 })
  })

  it('the fitted trace reaches the plot cell as an overlay', async () => {
    const wrapper = await mountWithFit()
    runProtocol.mockResolvedValue({
      experiments: [{ time: [0, 1], outputs: { 'm/x': [5, 6] } }],
    })
    await wrapper.vm.onToggleSavedRun('best fit')
    await nextTick()

    const cell = wrapper.vm.plotGroups[0].cells[0]
    expect(cell.savedSeries[0]).toMatchObject({ prefix: 'best fit', values: [5, 6] })
  })

  // A second calibration under the same name is a different run.
  it('takes down a shown best fit when a new one arrives', async () => {
    const wrapper = await mountWithFit()
    runProtocol.mockResolvedValue({
      experiments: [{ time: [0, 1], outputs: { 'm/x': [5, 6] } }],
    })
    await wrapper.vm.onToggleSavedRun('best fit')
    expect(wrapper.vm.savedRuns.isShown('best fit')).toBe(true)

    wrapper.vm.calib.bestParams.value = { 'm/alpha': 12 }
    await flushPromises()
    expect(wrapper.vm.savedRuns.isShown('best fit')).toBe(false)
    expect(wrapper.vm.savedRuns.items.value[0].params).toEqual({ 'm/alpha': 12 })
  })
})

// T-1065: a trace carries its experiment's controlled inputs and phases; no
// separate controlled cells; the heading names the data.
describe('App.vue trace plots, slide 35', () => {
  const REST = { data_item_name: 'x_rest', data_type: 'constant', operands: ['m/x'], operation: 'mean',
    value: 5, std: 1, experiment_idx: 0, subexperiment_idx: 0, data_reference: 'rabbit ileum; p. 3' }
  const TERM = { ...REST, data_item_name: 'x_term', value: 0, std: 1e15, weight: 0, data_reference: undefined }

  it('attaches the inputs and phases to each trace and titles the data', async () => {
    listSavedRuns.mockResolvedValue({ runs: [] })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.obs.setObsData({
      reference_key: 'rose1971',
      // where CA's schema puts the labels
      protocol_info: {
        pre_times: [0], sim_times: [[1, 2]], params_to_change: { 'm/u': [[0, 5]] }, experiment_labels: ['whole cell'],
      },
      data_items: [REST, TERM],
    })
    await drainAutoRun()
    wrapper.vm.sim.setExperiments([{ time: [-1, 0, 1, 2], outputs: { 'm/x': [5, 5, 6, 7] } }], [], 1, null)
    await nextTick()
    const group = wrapper.vm.plotGroups.find((g) => g.key === 'exp0')
    // the not-fitted term names no source
    expect(group.label).toBe('Experiment 0: whole cell against rabbit ileum')
    expect(group.cells.some((c) => c.key.includes(':ctrl:'))).toBe(false)
    const trace = group.cells.find((c) => c.key === '0:m/x')
    // on the trace's own time axis, which starts at -1
    expect(trace.controls).toEqual([{ qname: 'm/u', label: 'm/u', time: [-1, 0, 0, 2], values: [0, 0, 5, 5] }])
    expect(trace.controlSummary).toBe('u 0 → 5 at t = 0')
    expect(trace.phases).toEqual([
      { lo: -1, hi: 0, label: 'rest', shaded: true },
      { lo: 0, hi: 2, label: 'u 5', shaded: false },
    ])
    // the file's reference_key is not a target's source
    expect(trace.defaultSource).toBeUndefined()
  })
})

// #8: a scalar observable no trace draws (a spike frequency, plot_type "None") gets a figure like the pooled ones, per
// experiment, with the model value the backend scored.
describe('App.vue observables without a trace', () => {
  it("adds a figure to the item's experiment, carrying the backend's model value", async () => {
    const FREQ = { data_type: 'constant', operation: 'calc_spike_frequency_windowed', operands: ['time', 'm/V'], value: 4, std: 0.4, unit: 'per_s', plot_type: 'None' }
    const PEAK = { data_type: 'constant', operation: 'max', operands: ['m/V'], value: 1, std: 0.1 }
    listSavedRuns.mockResolvedValue({ runs: [] })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.obs.setObsData({ protocol_info: { pre_times: [0], sim_times: [[1]] }, data_items: [FREQ, PEAK] })
    await drainAutoRun()
    wrapper.vm.sim.setExperiments([{ time: [0, 1], outputs: { 'm/V': [1, 2] } }], [], 1, { cost: 1, items: [{ model: 3.5 }, { model: 2 }] })
    await nextTick()
    const cells = wrapper.vm.plotGroups.find((g) => g.key === 'exp0').cells
    const metric = cells.at(-1)
    expect(metric.key).toMatch(/^0:metric:/)
    expect(metric.featureItems).toMatchObject([{ operation: 'calc_spike_frequency_windowed', value: 4, std: 0.4, model_value: 3.5 }])
  })
})

// A feature scored in other units than its operand's trace (a ratio of a current)
// gets its own chart, carrying the model value the backend scored.
describe('App.vue off-scale feature cells', () => {
  const PEAK = { data_item_name: 'I_max', data_type: 'constant', operands: ['m/I'], operation: 'max', value: 1e7 }
  const RATIO = {
    data_item_name: 'I_ratio',
    data_type: 'constant',
    operands: ['m/I'],
    operation: 'calculate_two_observable_division_series',
    trace_name_for_plotting: 'I',
    unit: 'dimensionless',
    value: 0.9,
    std: 0.05,
  }

  const mountWith = async (cost) => {
    listSavedRuns.mockResolvedValue({ runs: [] })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.obs.setObsData({ protocol_info: { pre_times: [0], sim_times: [[1]] }, data_items: [PEAK, RATIO] })
    await drainAutoRun()
    wrapper.vm.sim.setExperiments([{ time: [0, 1], outputs: { 'm/I': [1, 2] } }], [], 1, cost)
    await nextTick()
    return wrapper
  }

  const names = (items) => items.map((d) => d.data_item_name)
  const groupOf = (wrapper, key) => wrapper.vm.plotGroups.find((g) => g.key === key)
  const traceOf = (wrapper, e = 0) => groupOf(wrapper, `exp${e}`).cells.find((c) => c.key === `${e}:m/I`)

  it('moves the ratio off the trace onto a pooled figure, before the experiments', async () => {
    const wrapper = await mountWith({ cost: 1, items: [{ model: 2 }, { model: 0.85 }] })
    const trace = traceOf(wrapper)
    expect(names(trace.dataItems)).toEqual(['I_max'])
    expect(trace.dataItems[0].model_value).toBe(2)
    expect(wrapper.vm.plotGroups[0]).toMatchObject({ key: 'data-items', label: 'Data items', noAdd: true })
    const [feature] = wrapper.vm.plotGroups[0].cells
    expect(feature).toMatchObject({ title: 'I (calculate_two_observable_division_series)', yUnit: 'dimensionless', xLabel: 'experiment', xUnit: '' })
    expect(feature.featureItems).toEqual([{ ...RATIO, plot_type: ['pooled'], model_value: 0.85 }])
    expect(feature.simResult.time).toEqual([])
  })

  it("draws a figure against the input that varies, a null one at the slider's value, else the model's", async () => {
    const wrapper = await mountWith({ cost: 1, items: [{ model: 0.85 }, { model: 0.7 }] })
    wrapper.vm.model.variables.value = {
      params: ['m/I_stim'], odes: ['m/I'], algebraic: [], all_names: [], units: { 'm/I_stim': 'pA' }, initial_values: { 'm/I_stim': 7 },
    }
    wrapper.vm.obs.setObsData({
      protocol_info: { pre_times: [0], sim_times: [[1, 1]], params_to_change: { 'm/label': [['a', 'b']], 'm/I_stim': [[5, null]] } },
      data_items: [0, 1].map((s) => ({ ...RATIO, data_item_name: `r${s}`, experiment_idx: 0, subexperiment_idx: s })),
    })
    await nextTick()
    const figure = () => groupOf(wrapper, 'data-items').cells[0]
    expect(figure()).toMatchObject({ xLabel: 'm/I_stim', xUnit: 'pA', featureLayout: { xs: [5, 7], fromModel: [false, true] } })
    wrapper.vm.sliders.addSlider('m/I_stim', { min: 0, max: 20, value: 9 })
    await nextTick()
    expect(figure().featureLayout.xs).toEqual([5, wrapper.vm.sliders.paramDict.value['m/I_stim']])
  })

  it("decides by the unit of the recorded trace, and drops a trace whose items are all pooled, as libcuflynx does", async () => {
    const wrapper = await mountWith({ cost: 1, items: [{ model: 2 }] })
    const trace = { data_item_name: 'I_trace', data_type: 'series', unit: 'fA', operands: ['m/I'], value: [1, 2], obs_dt: 0.5 }
    const items = [
      { ...PEAK, unit: 'fA' },
      { ...PEAK, data_item_name: 'I_max_pA', unit: 'pA', item_name_for_plotting: 'pA' },
      { ...PEAK, data_item_name: 'I_both', unit: 'pA', plot_type: ['pooled', 'horizontal'], item_name_for_plotting: 'both' },
      { ...RATIO, unit: 'fA' },
    ]
    wrapper.vm.obs.setObsData({ protocol_info: { pre_times: [0], sim_times: [[1]] }, data_items: [...items, trace] })
    await nextTick()
    expect(names(traceOf(wrapper).dataItems)).toEqual(['I_max', 'I_both', 'I_ratio', 'I_trace'])
    expect(groupOf(wrapper, 'data-items').cells.map((c) => names(c.featureItems))).toEqual([['I_max_pA'], ['I_both']])
    wrapper.vm.obs.setObsData({ protocol_info: { pre_times: [0], sim_times: [[1]] }, data_items: [RATIO] })
    await nextTick()
    expect(traceOf(wrapper)).toBeUndefined()
  })

  it('pools a feature measured across experiments, and keeps each on its trace in the trace\'s unit', async () => {
    const wrapper = await mountWith({ cost: 1, items: [{ model: 2 }] })
    wrapper.vm.obs.setObsData({
      protocol_info: { pre_times: [0, 0], sim_times: [[1], [1]], experiment_labels: ['WT', 'KO'] },
      data_items: [0, 1].map((e) => ({ ...PEAK, data_item_name: `p${e}`, experiment_idx: e })),
    })
    wrapper.vm.sim.setExperiments([0, 1].map(() => ({ time: [0, 1], outputs: { 'm/I': [1, 2] } })), [], 1, null)
    await nextTick()
    const [figure] = groupOf(wrapper, 'data-items').cells
    expect(names(figure.featureItems)).toEqual(['p0', 'p1'])
    expect(figure.featureLayout.ticks.map((t) => t.label)).toEqual(['WT', 'KO'])
    expect([0, 1].map((e) => names(traceOf(wrapper, e).dataItems))).toEqual([['p0'], ['p1']])
  })

  it('still draws the feature, without a model value, when the cost is of other items', async () => {
    const wrapper = await mountWith({ cost: 1, items: [{ model: 2 }] })
    expect(groupOf(wrapper, 'data-items').cells[0].featureItems[0].model_value).toBeUndefined()
  })
})

// Issue #145: plots in a window should share a y-axis width so they line up.
describe('App.vue shared plot alignment (#145)', () => {
  const VARS = { params: [], odes: ['m/x', 'm/y'], algebraic: [], all_names: [] }

  const mountWithPlots = async () => {
    listSavedRuns.mockResolvedValue({ runs: [] })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.variables.value = { ...VARS }
    wrapper.vm.sim.setResult({
      time: [0, 1],
      outputs: { 'm/x': [1, 2], 'm/y': [3, 4] },
    })
    await nextTick()
    return wrapper
  }

  it('shares the widest reported width across the window', async () => {
    const wrapper = await mountWithPlots()
    wrapper.vm.axisAlign.report('single', 47)
    wrapper.vm.axisAlign.report('other', 62)
    await nextTick()
    expect(wrapper.vm.sharedAxisWidth).toBe(62)
  })

  // A maximized plot is alone in the window: nothing to line it up with, and
  // forcing the shared width on it would only waste margin.
  it('aligns nothing while a plot is maximized', async () => {
    const wrapper = await mountWithPlots()
    wrapper.vm.axisAlign.report('single', 62)
    await nextTick()
    expect(wrapper.vm.sharedAxisWidth).toBe(62)

    wrapper.vm.toggleMaximizePlot('single')
    await nextTick()
    expect(wrapper.vm.sharedAxisWidth).toBe(0)
  })

  // A phase-plane cell's x is another variable, so aligning it against time
  // plots would line up axes that have nothing to do with each other.
  it('excludes phase-plane cells', async () => {
    const wrapper = await mountWithPlots()
    expect(wrapper.vm.alignsWithTime({ key: 'a' })).toBe(true)
    expect(wrapper.vm.alignsWithTime({ key: 'b', xLabel: 'm/y' })).toBe(false)

    wrapper.vm.onAxisWidth({ key: 'b', xLabel: 'm/y' }, 99)
    await nextTick()
    expect(wrapper.vm.sharedAxisWidth).toBe(0)
  })

  it('forgets a plot that has gone, so it stops padding the rest', async () => {
    const wrapper = await mountWithPlots()
    wrapper.vm.axisAlign.report('single', 40)
    wrapper.vm.axisAlign.report('removed-cell', 90)
    await nextTick()
    expect(wrapper.vm.sharedAxisWidth).toBe(90)

    // The pruning watch fires on the set of live cell keys.
    wrapper.vm.sim.setResult({ time: [0, 1], outputs: { 'm/x': [1, 2] } })
    await nextTick()
    expect(wrapper.vm.axisAlign.widths['removed-cell']).toBeUndefined()
  })
})

// Issue #27: a Myokit .mmt with a bare `time = 0 bind time` declares no time
// unit, so the converted CellML reports `dimensionless` and the time axis had
// nothing to label itself with.
describe('App.vue time unit (#27)', () => {
  const withUnits = async (units) => {
    listSavedRuns.mockResolvedValue({ runs: [] })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.variables.value = {
      params: [], odes: ['m/x'], algebraic: [], all_names: [], units,
    }
    await nextTick()
    return wrapper
  }

  beforeEach(() => localStorage.removeItem('cuflynx-time-unit'))

  it('takes the unit the model declares', async () => {
    const wrapper = await withUnits({ 'environment/time': 'second', 'm/x': 'mM' })
    expect(wrapper.vm.modelTimeUnit).toBe('second')
    expect(wrapper.vm.timeUnitLabel).toBe('second')
  })

  // `dimensionless` is what "never declared" looks like — not a unit, so the
  // axis must not be labelled with it.
  it('treats dimensionless as undeclared', async () => {
    const wrapper = await withUnits({ 'engine/time': 'dimensionless', 'm/x': 'mV' })
    expect(wrapper.vm.modelTimeUnit).toBe('')
    expect(wrapper.vm.timeUnitLabel).toBe('')
  })

  it('uses the user unit when the model declares none', async () => {
    const wrapper = await withUnits({ 'engine/time': 'dimensionless' })
    wrapper.vm.timeUnitOverride = 'ms'
    await nextTick()
    expect(wrapper.vm.timeUnitLabel).toBe('ms')
  })

  // The model is the authority: a user unit must not be able to make the axis
  // disagree with the equations.
  it('never lets a user unit override the model own', async () => {
    const wrapper = await withUnits({ 'environment/time': 'second' })
    wrapper.vm.timeUnitOverride = 'ms'
    await nextTick()
    expect(wrapper.vm.timeUnitLabel).toBe('second')
  })

  it('remembers the unit across sessions', async () => {
    const wrapper = await withUnits({ 'engine/time': 'dimensionless' })
    wrapper.vm.timeUnitOverride = 'ms'
    await nextTick()
    expect(localStorage.getItem('cuflynx-time-unit')).toBe('ms')
  })

  it('nothing is guessed when neither supplies one', async () => {
    const wrapper = await withUnits({ 'engine/time': 'dimensionless' })
    expect(wrapper.vm.timeUnitLabel).toBe('')
  })
})

// Issue #122: aadc_python is only offered when Matlogica's AADC is importable,
// so Settings must explain a missing format rather than leaving a silent gap.
describe('App.vue AADC availability (#122)', () => {
  const CONFIG = {
    ca_dir: '',
    ca_exists: true,
    generated_model_format: 'cellml',
    solver: 'CVODE_myokit',
    solver_info: {},
    differentiable_operations: {},
  }

  const mountWith = async (aadc) => {
    getConfig.mockResolvedValueOnce({ ...CONFIG, aadc })
    const wrapper = shallowMount(App)
    await flushPromises()
    return wrapper
  }

  it('says why the format is missing, and how to get it', async () => {
    const wrapper = await mountWith({
      available: false,
      in_app: false,
      in_analysis_python: null,
      hint: 'Request a licence at https://matlogica.com/',
      licence_url: 'https://matlogica.com/',
    })
    expect(wrapper.vm.aadcNotice).toContain('not installed')
    expect(wrapper.vm.aadcNotice).toContain('matlogica.com')
  })

  it('confirms it when the library is there', async () => {
    const wrapper = await mountWith({
      available: true,
      in_app: true,
      in_analysis_python: true,
      hint: '',
      licence_url: '',
    })
    expect(wrapper.vm.aadcNotice).toContain('available')
  })

  // Analysis runs happen in the user's own Python, so having it in only the app
  // is a run waiting to fail.
  it('warns when it is missing from the analysis interpreter', async () => {
    const wrapper = await mountWith({
      available: true,
      in_app: true,
      in_analysis_python: false,
      hint: '',
      licence_url: '',
    })
    expect(wrapper.vm.aadcNotice).toContain('analysis runs')
  })

  it('stays quiet when the backend says nothing about AADC (older API)', async () => {
    const wrapper = await mountWith(undefined)
    expect(wrapper.vm.aadcNotice).toBe('')
  })
})

// BE_batched_c builds each model with CMake and a C compiler; without them the
// server leaves it off the solver menu, and Settings says why.
describe('App.vue withheld solvers', () => {
  const CONFIG = {
    ca_dir: '',
    ca_exists: true,
    generated_model_format: 'cellml',
    solver: 'CVODE_myokit',
    solver_info: {},
    differentiable_operations: {},
  }

  it('shows why BE_batched_c is not on the menu', async () => {
    const why = 'BE_batched_c is not listed: it builds each model with CMake and a C compiler, and CMake was not found.'
    getConfig.mockResolvedValueOnce({
      ...CONFIG,
      cpp_compiler: { present: true, hint: '', affects: '', alternatives: [], unavailable_solvers: { BE_batched_c: why } },
    })
    const wrapper = shallowMount(App)
    await flushPromises()
    expect(wrapper.vm.withheldSolvers).toEqual([why])
  })

  it('says nothing when every solver is available', async () => {
    getConfig.mockResolvedValueOnce({
      ...CONFIG,
      cpp_compiler: { present: true, hint: '', affects: '', alternatives: [], unavailable_solvers: {} },
    })
    const wrapper = shallowMount(App)
    await flushPromises()
    expect(wrapper.vm.withheldSolvers).toEqual([])
  })
})

// The run window has ONE source: the obs_data's protocol_info. The t₁/pre
// spinners were a second one, and a calibration then ran over one window while
// the live cost ran over the other -- the same parameters, two different costs.
// So the spinners are gone, and with them the Run button (auto-run is the only
// way to run) and the Clear obs data buttons.
describe('App.vue top bar run window', () => {
  const PROTOCOL = {
    protocol_info: { pre_times: [1, 1], sim_times: [[2, 3], [4]] },
    n_experiments: 2,
    data_items: [],
  }

  const mounted = async ({ model = true, obsData = null } = {}) => {
    const wrapper = shallowMount(App)
    await flushPromises()
    if (model) wrapper.vm.model.modelId.value = 'abc'
    if (obsData) wrapper.vm.obs.setObsData(obsData)
    await nextTick()
    return wrapper
  }

  it('offers no t1/pre spinners, at any point', async () => {
    const empty = await mounted({ model: false })
    expect(empty.find('[data-testid="time-controls"]').exists()).toBe(false)
    const withModel = await mounted()
    expect(withModel.find('[data-testid="time-controls"]').exists()).toBe(false)
    const withProtocol = await mounted({ obsData: PROTOCOL })
    expect(withProtocol.find('[data-testid="time-controls"]').exists()).toBe(false)
  })

  it('offers no Run button and no Clear obs data', async () => {
    const wrapper = await mounted({ obsData: PROTOCOL })
    const labels = wrapper
      .findAllComponents({ name: 'Button' })
      .map((b) => b.props('label'))
    expect(labels).not.toContain('Run')
    expect(labels).not.toContain('Clear obs data')
  })

  // The run window comes from the protocol, which is not restated at the top (Finbar,
  // 2026-11-18: the "Protocol: … experiment(s) · …" readout is removed).
  it('runs over the window the protocol sets, with no readout of it', async () => {
    const wrapper = await mounted({ obsData: PROTOCOL })
    expect(wrapper.find('[data-testid="protocol-summary"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="no-protocol"]').exists()).toBe(false)
    expect(wrapper.vm.simTime).toBe(9) // total sim_times
    expect(wrapper.vm.preTime).toBe(2) // total pre_times
  })

  it('says what is missing when a model has no protocol to run over', async () => {
    const wrapper = await mounted()
    expect(wrapper.find('[data-testid="protocol-summary"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="no-protocol"]').text()).toContain('protocol_info')
    // ...and a data-only obs_data is the same state: overlays, but no window.
    wrapper.vm.obs.setObsData({ has_protocol: false, data_items: [] })
    await nextTick()
    expect(wrapper.find('[data-testid="no-protocol"]').exists()).toBe(true)
  })

  it('says nothing at all before a model is loaded', async () => {
    const wrapper = await mounted({ model: false })
    expect(wrapper.find('[data-testid="no-protocol"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="protocol-summary"]').exists()).toBe(false)
  })
})

// No protocol, no run: a request with no window to run over could not mean
// anything, so nothing is sent and the top bar says why (above).
describe('App.vue blocks running without a protocol', () => {
  // Its own model id, so "was this app run?" is answered by the calls' model id
  // rather than by a call count another still-mounted app could add to.
  const MODEL = 'no-protocol-model'
  const ranThisModel = () =>
    [...simulate.mock.calls, ...runProtocol.mock.calls].some((c) => c[0] === MODEL)

  const withModel = async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.modelId.value = MODEL
    await nextTick()
    return wrapper
  }

  it('runs nothing for a model with no obs_data', async () => {
    const wrapper = await withModel()
    await wrapper.vm.runSimulation()
    await flushPromises()
    expect(ranThisModel()).toBe(false)
    // No spinner left turning, and no error banner: nothing has gone wrong.
    expect(wrapper.vm.sim.status.value).toBe('idle')
    expect(wrapper.vm.sim.message.value).toBe('')
  })

  it('runs nothing for a data-only obs_data either', async () => {
    const wrapper = await withModel()
    wrapper.vm.obs.setObsData({ has_protocol: false, data_items: [] })
    await flushPromises()
    await wrapper.vm.runSimulation()
    await flushPromises()
    expect(ranThisModel()).toBe(false)
  })

  it('does not debounce one into existence when a slider moves', async () => {
    vi.useFakeTimers()
    try {
      const wrapper = await withModel()
      wrapper.vm.sliders.addSlider('a/alpha', { min: 0, max: 2, value: 1 })
      wrapper.vm.sliders.setValue('a/alpha', 1.5)
      await nextTick()
      vi.advanceTimersByTime(1000)
      await flushPromises()
      expect(ranThisModel()).toBe(false)
    } finally {
      vi.useRealTimers()
    }
  })

  // Auto-run is the only way to run, so loading the protocol is what starts one.
  it('runs as soon as an obs_data with a protocol arrives', async () => {
    vi.useFakeTimers()
    try {
      const wrapper = await withModel()
      wrapper.vm.onObsDataLoaded({
        protocol_info: { pre_times: [0], sim_times: [[5]] },
        data_items: [],
      })
      await nextTick()
      vi.advanceTimersByTime(1000)
      await flushPromises()
      expect(runProtocol.mock.calls.filter((c) => c[0] === MODEL)).toHaveLength(1)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('App.vue a live run that answers without a result', () => {
  const runFailing = async (error) => {
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.modelId.value = 'stopped-run-model'
    wrapper.vm.obs.setObsData({ has_protocol: true, data_items: [] })
    runProtocol.mockRejectedValueOnce(error)
    await wrapper.vm.runSimulation()
    return wrapper.vm.sim
  }
  const stopped = (why) => ({ response: { status: 409, data: { detail: { stopped: why } } } })

  it('shows why a failed run failed', async () => {
    const sim = await runFailing(new Error('solver failed'))
    expect(sim.status.value).toBe('error')
    expect(sim.message.value).toBe('solver failed')
  })

  it('says a cancelled run was cancelled', async () => {
    expect((await runFailing(stopped('cancelled'))).status.value).toBe('cancelled')
  })

  it('offers Simulate, not an upload, when the first run of a loaded model is cancelled', async () => {
    const wrapper = shallowMount(App, { global: { stubs: { Button: false } } })
    await flushPromises()
    wrapper.vm.model.modelId.value = 'stopped-run-model'
    wrapper.vm.obs.setObsData({ has_protocol: true, data_items: [] })
    runProtocol.mockRejectedValueOnce(stopped('cancelled'))
    await wrapper.vm.runSimulation()
    await flushPromises()
    expect(wrapper.find('[data-testid="run-cancelled"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('Upload a CellML model')
    // the status bar claims no plots on screen either
    expect(wrapper.findComponent({ name: 'StatusBar' }).props('hasPlots')).toBe(false)
    runProtocol.mockClear()
    await wrapper.find('[data-testid="run-cancelled-simulate"]').trigger('click')
    expect(runProtocol).toHaveBeenCalledWith('stopped-run-model', expect.anything(), expect.anything())
    wrapper.unmount()
  })

  it('leaves the status to the newer run that superseded it', async () => {
    expect((await runFailing(stopped('superseded'))).status.value).toBe('running')
  })
})

// Issue #159: the cost belongs at the top of the panel where the parameters are
// being changed, not only in the Analysis tab.
describe('App.vue cost line (#159)', () => {
  // Through the store's own setters, not by assigning `sim.result` -- which is
  // how the first version of these tests passed while the feature did not.
  // setExperiments (the protocol path, and the only path that has a cost worth
  // showing) nulls `result`, so a cost read from there was always null.
  const withCost = async (cost, { protocol = true } = {}) => {
    const wrapper = shallowMount(App)
    await flushPromises()
    if (protocol) {
      wrapper.vm.sim.setExperiments([{ time: [0, 1], outputs: { 'a/x': [1, 2] } }], [], 1, cost)
    } else {
      wrapper.vm.sim.setResult({ time: [0, 1], outputs: { 'a/x': [1, 2] }, cost })
    }
    await nextTick()
    return wrapper
  }

  it('shows the cost of the current parameters above the plots', async () => {
    const wrapper = await withCost({
      cost: 1363.2,
      items: [{ label: 'u', cost: 900 }, { label: 'v', cost: 463.2 }],
    })
    expect(wrapper.find('[data-testid="cost-value"]').text()).toBe('1363')
  })

  it('says how many observables it could score, not just the total', async () => {
    const wrapper = await withCost({
      cost: 900,
      items: [{ label: 'u', cost: 900 }, { label: 'v', cost: null }],
    })
    expect(wrapper.find('[data-testid="cost-line"]').text()).toContain('1 of 2')
  })

  // Issue #181: the cost is a mean over *weighted* observables, so the note has
  // to count the same ones -- a weight-0 item is switched off, not unscored.
  it('counts weighted observables, not every data_item', async () => {
    const wrapper = await withCost({
      cost: 4,
      n_weighted: 2,
      incomplete: false,
      items: [{ label: 'a', cost: 4 }, { label: 'b', cost: 4 }, { label: 'off', cost: null }],
    })
    expect(wrapper.find('[data-testid="cost-line"]').text()).toContain('2 of 2')
  })

  it('says when the number is not comparable with the calibration', async () => {
    // A weighted observable we could not score leaves the numerator short of
    // CA's, so the mean is lower -- flattering, and silently so.
    const wrapper = await withCost({
      cost: 2,
      n_weighted: 2,
      incomplete: true,
      items: [{ label: 'a', cost: 4 }, { label: 'b', cost: null }],
    })
    expect(wrapper.find('[data-testid="cost-line"]').text()).toContain('not comparable')
  })

  // #628: CA could not score the run (an operation func missing from User funcs), so the
  // items whose kwargs name another item have no model value; the note says why.
  it('says why circulatory_autogen did not compute the cost', async () => {
    const wrapper = await withCost({
      cost: 2,
      n_weighted: 2,
      incomplete: true,
      computed_by: 'cuflynx',
      ca_why: "circulatory_autogen has no operation 'ratio_to'",
      items: [{ label: 'a', cost: 4 }, { label: 'b', cost: null }],
    })
    expect(wrapper.find('[data-testid="cost-ca-why"]').text()).toContain("no operation 'ratio_to'")
  })

  it('shows nothing at all when there is no cost to show', async () => {
    const wrapper = await withCost(null)
    expect(wrapper.find('[data-testid="cost-line"]').exists()).toBe(false)
  })

  it('shows the cost of a plain run too, not only a protocol one', async () => {
    const wrapper = await withCost(
      { cost: 42, items: [{ label: 'u', cost: 42 }] },
      { protocol: false },
    )
    expect(wrapper.find('[data-testid="cost-value"]').text()).toBe('42')
  })
})

// Issue #188: the cost line says the parameters are worth 36.8; this says which
// parameter the 36.8 is about, and updates as the sliders settle.
describe('App.vue cost sensitivities (#188)', () => {
  beforeEach(() => {
    localStorage.removeItem('cuflynx-cost-sensitivity')
    costSensitivity.mockClear()
  })

  /** A mounted app with a model, obs_data, one slider and a scored run. */
  const ready = async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.modelId.value = 'm1'
    wrapper.vm.obs.setObsData({
      // With a protocol: without one nothing runs at all, gradient included.
      protocol_info: { pre_times: [0], sim_times: [[1]] },
      data_items: [{ data_item_name: 'a/x', operands: ['a/x'] }],
    })
    wrapper.vm.sliders.addSlider('a/alpha', { min: 0, max: 2, value: 1 })
    wrapper.vm.sim.setResult({
      time: [0, 1],
      outputs: { 'a/x': [1, 2] },
      cost: { cost: 3, items: [{ label: 'x', cost: 3 }] },
    })
    await nextTick()
    return wrapper
  }

  it('is off until asked for: a gradient is 2M+1 simulations', async () => {
    const wrapper = await ready()
    expect(wrapper.find('[data-testid="cost-sens-toggle"]').exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'CostSensitivityBar' }).exists()).toBe(false)
    await wrapper.vm.runCostSensitivity()
    expect(costSensitivity).not.toHaveBeenCalled()
  })

  it('measures once the parameters settle, and remembers the choice', async () => {
    vi.useFakeTimers()
    try {
      const wrapper = await ready()
      await wrapper.find('[data-testid="cost-sens-toggle"]').trigger('click')
      expect(localStorage.getItem('cuflynx-cost-sensitivity')).toBe('1')
      // Nothing yet: the debounce is what keeps a drag from queueing gradients.
      expect(costSensitivity).not.toHaveBeenCalled()
      vi.advanceTimersByTime(600)
      await flushPromises()
      expect(costSensitivity).toHaveBeenCalledTimes(1)
      const [modelId, params, opts] = costSensitivity.mock.calls[0]
      expect(modelId).toBe('m1')
      expect(params).toEqual({ 'a/alpha': 1 })
      // The slider range travels with it, for a parameter sitting at exactly 0.
      expect(opts.bounds).toEqual({ 'a/alpha': [0, 2] })
      expect(wrapper.findComponent({ name: 'CostSensitivityBar' }).exists()).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })

  it('drops a pending gradient the moment a slider moves again', async () => {
    // Otherwise 2M+1 simulations queue ahead of the plot the user is watching.
    vi.useFakeTimers()
    try {
      const wrapper = await ready()
      await wrapper.find('[data-testid="cost-sens-toggle"]').trigger('click')
      vi.advanceTimersByTime(400)
      wrapper.vm.scheduleRun()
      vi.advanceTimersByTime(400)
      await flushPromises()
      expect(costSensitivity).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  it('marks the ranking stale rather than dropping it when parameters change', async () => {
    vi.useFakeTimers()
    try {
      const wrapper = await ready()
      await wrapper.find('[data-testid="cost-sens-toggle"]').trigger('click')
      vi.advanceTimersByTime(600)
      await flushPromises()
      const bar = wrapper.findComponent({ name: 'CostSensitivityBar' })
      expect(bar.props('status')).toBe('ready')
      wrapper.vm.sliders.setValue('a/alpha', 1.5)
      await nextTick()
      expect(bar.props('status')).toBe('stale')
    } finally {
      vi.useRealTimers()
    }
  })

  it('reports a failure instead of leaving the last numbers looking current', async () => {
    vi.useFakeTimers()
    try {
      costSensitivity.mockRejectedValueOnce(new Error('CVODE gave up'))
      const wrapper = await ready()
      await wrapper.find('[data-testid="cost-sens-toggle"]').trigger('click')
      vi.advanceTimersByTime(600)
      await flushPromises()
      const bar = wrapper.findComponent({ name: 'CostSensitivityBar' })
      expect(bar.props('status')).toBe('error')
      expect(bar.props('error')).toContain('CVODE gave up')
    } finally {
      vi.useRealTimers()
    }
  })
})

// External python models (a dropped .py holding the solver class) run as CA's
// `external_python` model_type and nothing else can run them, so the backend is
// a property of the model rather than a setting -- and `external_python` cannot
// be generated from a CellML model, so it is not on offer for one.
describe('App.vue external python models own the backend', () => {
  const BASE = {
    ca_dir: '', ca_exists: true, generated_model_format: 'cellml',
    solver: 'CVODE_myokit', solver_info: {}, differentiable_operations: {},
    model_formats: ['cellml', 'python', 'casadi_python', 'external_python'],
    solvers_by_format: {
      cellml: ['CVODE_myokit'], python: ['solve_ivp'],
      casadi_python: ['casadi_integrator'], external_python: ['external'],
    },
    default_solver_by_format: {
      cellml: 'CVODE_myokit', python: 'solve_ivp',
      casadi_python: 'casadi_integrator', external_python: 'external',
    },
  }

  beforeEach(() => {
    getConfig.mockResolvedValue({ ...BASE })
    // The server echoes back what it was set to, as the real one does; taking a
    // bare {} would make every save read as "reset to cellml".
    setConfig.mockImplementation(async (payload) => ({
      ...BASE,
      generated_model_format: payload?.generatedModelFormat ?? BASE.generated_model_format,
      solver: payload?.solver ?? BASE.solver,
      solver_info: payload?.solverInfo ?? {},
    }))
  })
  afterEach(() => {
    setConfig.mockReset().mockResolvedValue({})
    getConfig.mockResolvedValue({ ...BASE, model_formats: ['cellml'] })
  })

  // Render the Settings dialog's slot: the format selector and its hint live
  // inside it, and a stubbed Dialog drops the whole body.
  const DialogSlotStub = { template: '<div><slot /></div>' }

  const loadModel = async (data) => {
    const wrapper = shallowMount(App, { global: { stubs: { Dialog: DialogSlotStub } } })
    await flushPromises()
    await wrapper.vm.onModelLoaded(data)
    await flushPromises()
    return wrapper
  }

  it('switches the backend to external_python when a .py is loaded', async () => {
    const wrapper = await loadModel({
      model_id: 'py1', name: 'heat_fenics', model_format: 'external_python',
    })
    expect(wrapper.vm.generatedModelFormat).toBe('external_python')
    expect(wrapper.vm.solver).toBe('external')
    // Persisted, so the runners agree with the sliders about what is running.
    expect(setConfig).toHaveBeenCalledWith(
      expect.objectContaining({ generatedModelFormat: 'external_python' }),
    )
  })

  it('locks the format selector while that model is loaded', async () => {
    const wrapper = await loadModel({
      model_id: 'py1', name: 'heat_fenics', model_format: 'external_python',
    })
    expect(wrapper.vm.isExternalPythonModel).toBe(true)
    expect(wrapper.vm.formatChoices).toEqual(['external_python'])
    const select = wrapper.find('[data-testid="model-format-select"]')
    expect(select.attributes('disabled')).toBe('true')
    // A greyed-out control with no explanation is a puzzle, not a lock.
    expect(wrapper.find('[data-testid="external-python-format-hint"]').exists()).toBe(true)
  })

  // It cannot be generated from a CellML model, so offering it would only move
  // the failure to the next simulation -- the OpenCOR/AADC rule.
  it('hides external_python from the menu for a CellML model', async () => {
    const wrapper = await loadModel({ model_id: 'c1', name: 'lotka' })
    expect(wrapper.vm.formatChoices).not.toContain('external_python')
    expect(wrapper.vm.formatChoices).toContain('cellml')
    expect(
      wrapper.find('[data-testid="model-format-select"]').attributes('disabled'),
    ).toBe('false')
    expect(wrapper.find('[data-testid="external-python-format-hint"]').exists()).toBe(false)
  })

  // external_python has nothing to run once the .py is gone.
  it('leaves external_python when a CellML model replaces the .py', async () => {
    const wrapper = await loadModel({
      model_id: 'py1', name: 'heat_fenics', model_format: 'external_python',
    })
    await wrapper.vm.onModelLoaded({ model_id: 'c1', name: 'lotka' })
    await flushPromises()
    expect(wrapper.vm.generatedModelFormat).toBe('cellml')
    expect(wrapper.vm.isExternalPythonModel).toBe(false)
  })
})

// Workstream D: figures the solver drew for the run (an external python model's
// `extra_plots()`), rendered to PNG server-side and shown beside the traces.
describe('App.vue solver plots (external python extra_plots)', () => {
  const FIG = {
    index: 0, title: 'Temperature field', url: '/api/models/m1/solver_plots/tok1/0.png',
  }
  const FIG2 = {
    index: 1, title: 'Mesh', url: '/api/models/m1/solver_plots/tok1/1.png',
  }

  const mountApp = async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    return wrapper
  }

  it('adds an image cell per figure after a manual run', async () => {
    const wrapper = await mountApp()
    wrapper.vm.sim.setResult({
      time: [0, 1], outputs: { 'heat/T_p1': [1, 2] }, solver_plots: [FIG, FIG2],
    })
    await nextTick()
    const cells = wrapper.vm.plotGroups[0].cells
    // Appended after the model's own plots: the figure is about the whole run.
    expect(cells.slice(-2).map((c) => c.key)).toEqual(['solver:0', 'solver:1'])
    expect(cells.at(-2)).toMatchObject({
      kind: 'image', title: 'Temperature field', url: FIG.url,
    })
  })

  it('renders those cells with ImagePanel, not a chart', async () => {
    const wrapper = await mountApp()
    wrapper.vm.sim.setResult({
      time: [0, 1], outputs: { 'heat/T_p1': [1, 2] }, solver_plots: [FIG],
    })
    await nextTick()
    const panels = wrapper.findAllComponents({ name: 'ImagePanel' })
    expect(panels).toHaveLength(1)
    expect(panels[0].props('url')).toBe(FIG.url)
    expect(panels[0].props('title')).toBe('Temperature field')
    expect(panels[0].props('maximizable')).toBe(true)
  })

  // A new run means a new token, so the url is its own cache-buster -- nothing
  // here has to version it, but the stale one must not survive.
  it('replaces them when the next run draws different ones', async () => {
    const wrapper = await mountApp()
    wrapper.vm.sim.setResult({ time: [0], outputs: {}, solver_plots: [FIG] })
    await nextTick()
    const next = { ...FIG, url: '/api/models/m1/solver_plots/tok2/0.png' }
    wrapper.vm.sim.setResult({ time: [0], outputs: {}, solver_plots: [next] })
    await nextTick()
    const images = wrapper.vm.plotGroups[0].cells.filter((c) => c.kind === 'image')
    expect(images).toHaveLength(1)
    expect(images[0].url).toBe(next.url)
  })

  it('drops them when a new model is loaded', async () => {
    const wrapper = await mountApp()
    wrapper.vm.sim.setResult({ time: [0], outputs: {}, solver_plots: [FIG] })
    await nextTick()
    await wrapper.vm.onModelLoaded({ model_id: 'm2', name: 'other' })
    await flushPromises()
    expect(wrapper.vm.sim.solverPlots.value).toEqual([])
  })

  // One run, one set of figures: on a protocol run they go on the last group so
  // they appear once, at the end, rather than under every experiment.
  it('puts a protocol run’s figures on the last experiment group', async () => {
    const wrapper = await mountApp()
    wrapper.vm.obs.setObsData({
      protocol_info: { sim_times: [[1], [1]] },
      data_items: [{ data_item_name: 'heat/T_p1', operation: 'series' }],
    })
    wrapper.vm.sim.setExperiments(
      [
        { time: [0, 1], outputs: { 'heat/T_p1': [1, 2] } },
        { time: [0, 1], outputs: { 'heat/T_p1': [3, 4] } },
      ],
      [], 5, null, [FIG],
    )
    await nextTick()
    const groups = wrapper.vm.plotGroups
    expect(groups).toHaveLength(2)
    expect(groups[0].cells.some((c) => c.kind === 'image')).toBe(false)
    expect(groups.at(-1).cells.at(-1)).toMatchObject({ kind: 'image', url: FIG.url })
  })

  it('adds nothing when the run drew no figures', async () => {
    const wrapper = await mountApp()
    wrapper.vm.sim.setResult({ time: [0, 1], outputs: { 'heat/T_p1': [1, 2] } })
    await nextTick()
    expect(wrapper.vm.plotGroups[0].cells.some((c) => c.kind === 'image')).toBe(false)
    expect(wrapper.findAllComponents({ name: 'ImagePanel' })).toHaveLength(0)
  })
})

describe('App.vue integer solver_info fields', () => {
  const CONFIG = {
    ca_dir: '', ca_exists: true, generated_model_format: 'cellml',
    solver: 'CVODE_libopencor', solver_info: {}, differentiable_operations: {},
    model_formats: ['cellml'],
    solvers_by_format: { cellml: ['CVODE_libopencor'] },
    default_solver_by_format: { cellml: 'CVODE_libopencor' },
    solver_info_schema: {
      CVODE_libopencor: [
        { key: 'MaximumNumberOfSteps', label: 'Max # steps', type: 'number', default: 5000, integer: true },
        { key: 'rtol', label: 'Rel. tol', type: 'number', default: 1e-8 },
      ],
    },
  }
  beforeEach(() => getConfig.mockResolvedValue({ ...CONFIG }))
  afterEach(() => {
    getConfig.mockResolvedValue({
      ca_dir: '', ca_exists: true, generated_model_format: 'cellml',
      solver: 'CVODE_myokit', solver_info: {}, differentiable_operations: {},
    })
  })

  it('shows a step count without decimals and a tolerance with them', async () => {
    const wrapper = shallowMount(App, {
      global: { stubs: { Dialog: { template: '<div><slot /></div>' } } },
    })
    await flushPromises()
    const steps = wrapper.find('[data-testid="solver-info-MaximumNumberOfSteps"]')
    const rtol = wrapper.find('[data-testid="solver-info-rtol"]')
    expect(steps.attributes('max-fraction-digits')).toBe('0')
    expect(steps.attributes('min-fraction-digits')).toBe('0')
    expect(rtol.attributes('max-fraction-digits')).toBe('12')
  })
})

// CA types a solver_info field `json` when it is a free-form object handed to
// the backend untouched -- external_python's `user_config`, which is the whole
// of an external solver's configuration. Rendered as a number input (the form's
// fallback) it would be unusable, so it gets a text field of its own.
describe('App.vue free-form (JSON) solver_info fields', () => {
  const CONFIG = {
    ca_dir: '', ca_exists: true, generated_model_format: 'external_python',
    solver: 'external', solver_info: {}, differentiable_operations: {},
    model_formats: ['cellml', 'external_python'],
    solvers_by_format: { external_python: ['external'] },
    default_solver_by_format: { external_python: 'external' },
    solver_info_schema: {
      external: [
        { key: 'dt', label: 'Time step (dt)', type: 'number', default: 0.01 },
        { key: 'user_config', label: 'User config (JSON)', type: 'json', default: null },
      ],
    },
  }

  beforeEach(() => {
    getConfig.mockResolvedValue({ ...CONFIG })
    // The server echoes the solver_info it was given, as the real one does.
    setConfig.mockImplementation(async (payload) => ({
      ...CONFIG, solver_info: payload?.solverInfo ?? {},
    }))
  })
  afterEach(() => {
    setConfig.mockReset().mockResolvedValue({})
    getConfig.mockResolvedValue({
      ca_dir: '', ca_exists: true, generated_model_format: 'cellml',
      solver: 'CVODE_myokit', solver_info: {}, differentiable_operations: {},
    })
  })

  const mountApp = async () => {
    const wrapper = shallowMount(App, {
      global: { stubs: { Dialog: { template: '<div><slot /></div>' } } },
    })
    await flushPromises()
    return wrapper
  }

  it('renders it as text, not as a number input', async () => {
    const wrapper = await mountApp()
    const field = wrapper.find('[data-testid="solver-info-user_config"]')
    expect(field.exists()).toBe(true)
    expect(field.element.tagName.toLowerCase()).toContain('input-text')
  })

  it('parses what was typed into solver_info', async () => {
    const wrapper = await mountApp()
    wrapper.vm.onJsonFieldInput('user_config', '{"nx": 32}')
    await nextTick()
    expect(wrapper.vm.solverInfo.user_config).toEqual({ nx: 32 })
    expect(setConfig).toHaveBeenCalledWith(
      expect.objectContaining({ solverInfo: expect.objectContaining({ user_config: { nx: 32 } }) }),
    )
  })

  // Half-typed JSON is the normal state of a text field being filled in; it must
  // not wipe the value currently in force.
  it('keeps the last value that parsed while the text is incomplete', async () => {
    const wrapper = await mountApp()
    wrapper.vm.onJsonFieldInput('user_config', '{"nx": 32}')
    wrapper.vm.onJsonFieldInput('user_config', '{"nx":')
    await nextTick()
    expect(wrapper.vm.solverInfo.user_config).toEqual({ nx: 32 })
    expect(wrapper.vm.jsonFieldErrors.user_config).toContain('Not valid JSON')
    expect(
      wrapper.find('[data-testid="solver-info-user_config-error"]').exists(),
    ).toBe(true)
  })

  it('treats an empty field as no config at all', async () => {
    const wrapper = await mountApp()
    wrapper.vm.onJsonFieldInput('user_config', '{"nx": 32}')
    wrapper.vm.onJsonFieldInput('user_config', '  ')
    await nextTick()
    expect(wrapper.vm.solverInfo.user_config).toBeNull()
    expect(wrapper.vm.jsonFieldErrors.user_config).toBe('')
  })
})

// The protocol's window must travel with every analysis run: a runner handed
// none falls back to sim_time=2.0 while the Output-plots cost runs over the
// protocol's window -- the same best-fit parameters then score two different
// costs (heat1d: calibration said 24.66, the plots said otherwise). Now that the
// window has one source, both sides are that source.
describe('analysis runs carry the protocol window', () => {
  // 7 simulated, 1.5 of warm-up, spread over two experiments -- the payload
  // carries the totals, not any one experiment's slice.
  const PROTOCOL = {
    protocol_info: { pre_times: [1, 0.5], sim_times: [[3, 1], [3]] },
    data_items: [],
  }

  const mountApp = async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.modelId.value = 'abc'
    wrapper.vm.obs.setObsData(PROTOCOL)
    wrapper.vm.workingDir = '/w'
    await flushPromises()
    return wrapper
  }

  it('every run is refused up front without a working dir', async () => {
    const api = await import('./lib/api')
    api.startCalibration.mockClear()
    api.startSensitivity.mockClear()
    api.startUQ.mockClear()
    startEmulatorTraining.mockClear()
    const wrapper = await mountApp()
    wrapper.vm.workingDir = ''
    wrapper.vm.onRunCalibration({ param_id_method: 'genetic_algorithm' })
    wrapper.vm.onRunSensitivity({ analysis_type: 'global' })
    wrapper.vm.onRunUQ({ method: 'mcmc' })
    wrapper.vm.onTrainEmulator({ model: 'GaussianProcess' })
    await flushPromises()
    expect(api.startCalibration).not.toHaveBeenCalled()
    expect(api.startSensitivity).not.toHaveBeenCalled()
    expect(api.startUQ).not.toHaveBeenCalled()
    expect(startEmulatorTraining).not.toHaveBeenCalled()
    for (const store of [wrapper.vm.calib, wrapper.vm.sa, wrapper.vm.uq, wrapper.vm.emu]) {
      expect(store.state.value).toBe('error')
      expect(store.error.value).toBe(NO_WORKING_DIR_MESSAGE)
    }
  })

  it('calibration payload includes sim_time/pre_time from the protocol', async () => {
    const { startCalibration } = await import('./lib/api')
    startCalibration.mockClear()
    const wrapper = await mountApp()
    wrapper.vm.onRunCalibration({ param_id_method: 'genetic_algorithm' })
    await flushPromises()
    expect(startCalibration).toHaveBeenCalledTimes(1)
    const settings = startCalibration.mock.calls[0][1]
    expect(settings.sim_time).toBe(7)
    expect(settings.pre_time).toBe(1.5)
  })

  it('a clicked step is selected and its panel opened before its model has loaded', async () => {
    const { openWorkflowView } = await import('./lib/api')
    const wrapper = await mountApp()
    wrapper.vm.wf.described.value = {
      loaded: true, path: '/p/w.json',
      workflow: { workflow_name: 'w', target: { cellml_model_path: 'm.cellml' },
                  steps: [{ id: 'kir' }, { id: 'sglt1' }] },
    }
    // the view (CA generating the model) takes long: it has not answered yet
    let answer
    openWorkflowView.mockReturnValueOnce(new Promise((resolve) => { answer = resolve }))
    const click = wrapper.vm.onSelectWorkflowStep('kir')
    await flushPromises()
    expect(wrapper.vm.wf.target.value).toEqual({ mode: 'edit', step: 'kir' })
    expect(wrapper.vm.leftTab).toBe('calibration')
    // another box clicked meanwhile: kir's late answer is not loaded over it
    openWorkflowView.mockResolvedValueOnce(null)
    await wrapper.vm.onSelectWorkflowTab('sglt1')
    answer({ model_id: 'kir-model', model_filename: 'kir.cellml', workflow_view: {} })
    await click
    expect(wrapper.vm.model.modelId.value).not.toBe('kir-model')
  })

  it('a file picked for the open step opens its tab again, for another step it does not', async () => {
    const { openWorkflowView, saveWorkflowStepInput } = await import('./lib/api')
    const wrapper = await mountApp()
    const described = {
      loaded: true, path: '/p/w.json',
      workflow: { workflow_name: 'w', target: { cellml_model_path: 'm.cellml' },
                  steps: [{ id: 'man' }, { id: 'kir' }] },
    }
    wrapper.vm.wf.described.value = described
    const open = wrapper.vm.model.modelId.value
    const pick = async (stepId, openIn) => {
      openWorkflowView.mockClear()
      saveWorkflowStepInput.mockResolvedValueOnce({ path: '/p/x.json', workflow: described, open_in: openIn })
      await wrapper.vm.onPickStepInput({ stepId, role: 'params_for_id',
        file: { name: 'x.json', text: async () => '{"params": []}' } })
      return openWorkflowView.mock.calls.map(([view]) => view)
    }
    expect(open).toBeTruthy()
    expect(await pick('man', ['older', open])).toEqual(['man'])
    expect(await pick('kir', ['another'])).toEqual([])
    // picked while the step's tab is still loading: what it shows may be the earlier file
    let answer
    openWorkflowView.mockReturnValueOnce(new Promise((resolve) => { answer = resolve }))
    const click = wrapper.vm.onSelectWorkflowTab('kir')
    expect(await pick('kir', [])).toEqual(['kir'])
    answer(null)
    await click
  })

  it("a clicked step on the target shows the target's model with its own obs_data", async () => {
    const { openWorkflowView } = await import('./lib/api')
    const wrapper = await mountApp()
    wrapper.vm.wf.described.value = {
      loaded: true, path: '/p/enterocyte_calibration_workflow.json',
      workflow: { workflow_name: 'enterocyte', target: { module_array: 'a.json' },
                  steps: [{ id: 'whole_cell', obs_data: 'protocols/target_obs_data.json' },
                          { id: 'fig16_sweep', kind: 'sweep', on_target: true,
                            obs_data: 'protocols/fig16_obs_data.json' }] },
    }
    openWorkflowView.mockClear()
    openWorkflowView.mockResolvedValueOnce({
      model_id: 'target-m', model_filename: 'target.cellml',
      obs_data: { filename: 'fig16_obs_data.json', protocol_info: {}, data_items: [] },
      workflow_view: { view: 'target', obs_data_path: '/p/protocols/fig16_obs_data.json' },
    })
    await wrapper.vm.onSelectWorkflowStep('fig16_sweep')
    expect(openWorkflowView).toHaveBeenCalledWith('target', expect.anything(), { inputsFrom: 'fig16_sweep' })
    expect(wrapper.vm.wf.error.value).toBe('')
    // Imports show the step's obs_data, not the target's
    expect(wrapper.vm.loadedObsFilename).toBe('fig16_obs_data.json')
  })

  it('Imports name the clicked box while its study is on its way (T-0322)', async () => {
    const { openWorkflowView } = await import('./lib/api')
    const wrapper = await mountApp()
    wrapper.vm.wf.described.value = {
      loaded: true, path: '/p/enterocyte_calibration_workflow.json',
      workflow: { workflow_name: 'enterocyte', target: { module_array: 'a.json' },
                  steps: [{ id: 'whole_cell' },
                          { id: 'fig16_sweep', kind: 'sweep', on_target: true,
                            obs_data: 'protocols/fig16_obs_data.json' }] },
    }
    let answer
    openWorkflowView.mockImplementationOnce(() => new Promise((resolve) => { answer = resolve }))
    const click = wrapper.vm.onSelectWorkflowStep('fig16_sweep')
    await flushPromises()
    const importer = () => wrapper.findComponent({ name: 'FileImport' })
    expect(importer().props('loading')).toBe('fig16_sweep')
    answer({ model_id: 'target-m', model_filename: 'target.cellml',
             obs_data: { filename: 'fig16_obs_data.json', protocol_info: {}, data_items: [] },
             workflow_view: { view: 'target' } })
    await click
    await flushPromises()
    expect(importer().props('loading')).toBe('')
    expect(wrapper.vm.loadedObsFilename).toBe('fig16_obs_data.json')
  })

  it('a clicked step no panel makes opens its view, with no error', async () => {
    const { openWorkflowView } = await import('./lib/api')
    const wrapper = await mountApp()
    wrapper.vm.wf.described.value = {
      loaded: true, path: '/p/w.json',
      workflow: { workflow_name: 'w', target: { module_array: 'a.json' },
                  steps: [{ id: 'sglt1' },
                          { id: 'sglt1_glucose_sweep', kind: 'sweep', result_from: 'sglt1' },
                          { id: 'energy_cost', kind: 'sweep', on_target: true },
                          { id: 'fig5', kind: 'figure', inputs: { sglt1: { sweep: 'sglt1_glucose_sweep' } } }] },
    }
    const leftTab = wrapper.vm.leftTab
    openWorkflowView.mockClear()
    const opened = { model_id: 'm', model_filename: 'm.cellml', workflow_view: {} }
    openWorkflowView.mockResolvedValueOnce(opened)
    await wrapper.vm.onSelectWorkflowStep('sglt1_glucose_sweep')
    expect(wrapper.vm.wf.error.value).toBe('')
    expect(openWorkflowView).toHaveBeenCalledWith('sglt1_glucose_sweep', expect.anything(), expect.anything())
    expect(wrapper.vm.wf.target.value).toEqual({ mode: 'edit', step: 'sglt1_glucose_sweep' })
    // no panel makes it, so the left-hand tab stays as it was
    expect(wrapper.vm.leftTab).toBe(leftTab)
    // a sweep on the target has no model of its own: the target opens, with its own inputs
    openWorkflowView.mockClear()
    openWorkflowView.mockResolvedValueOnce(opened)
    await wrapper.vm.onSelectWorkflowStep('energy_cost')
    expect(openWorkflowView).toHaveBeenCalledWith('target', expect.anything(), { inputsFrom: 'energy_cost' })
    // a figure step has no model: selected (Analysis shows its figures), nothing loaded
    openWorkflowView.mockClear()
    await wrapper.vm.onSelectWorkflowStep('fig5')
    expect(wrapper.vm.wf.error.value).toBe('')
    expect(openWorkflowView).not.toHaveBeenCalled()
    expect(wrapper.vm.wf.target.value).toEqual({ mode: 'edit', step: 'fig5' })
  })

  it("a model box's Calibrate opens its model alone and asks for the step's obs_data", async () => {
    const { openWorkflowView } = await import('./lib/api')
    const wrapper = await mountApp()
    const kir = { module_type: 'i_K1', version: 'v1', parameterisation: 'k1998' }
    wrapper.vm.wf.described.value = {
      loaded: true, path: '/p/enterocyte_calibration_workflow.json',
      workflow: { workflow_name: 'enterocyte', target: { module_array: 'a.json' },
                  steps: [{ id: 'kir', model: kir }] },
      layout: { positions: {}, links: [], drafts: [{ id: 'new-1', model: kir }] },
    }
    openWorkflowView.mockClear()
    await wrapper.vm.onWorkflowDraftAction({ draft: 'new-1', model: kir, panel: 'calibration' })
    // kir's model, without kir's obs_data and params_for_id: a new step brings its own
    expect(openWorkflowView).toHaveBeenCalledWith('kir', expect.anything(), { inputs: false })
    expect(wrapper.vm.needsObsData).toBe(true)
    expect(wrapper.vm.leftTab).toBe('calibration')
    expect(wrapper.vm.wf.target.value).toEqual({ mode: 'new_step', draft: 'new-1' })
    // opening another step as the study asks for nothing
    await wrapper.vm.onSelectWorkflowTab('kir')
    expect(wrapper.vm.needsObsData).toBe(false)
  })

  it("a box on a library module no step uses opens it alone, without the study's obs_data and params_for_id", async () => {
    const { openWorkflowView } = await import('./lib/api')
    const wrapper = await mountApp()
    const katp = { module_type: 'Katp_SS', version: 'Katp', parameterisation: 'Katp_SS' }
    wrapper.vm.wf.described.value = {
      loaded: true, path: '/p/enterocyte_calibration_workflow.json',
      workflow: { workflow_name: 'enterocyte', target: { module_array: 'a.json' }, steps: [] },
      layout: { positions: {}, links: [], drafts: [{ id: 'new-1', model: katp }] },
    }
    wrapper.vm.loadedObsFilename = 'enterocyte_obs_data.json'
    wrapper.vm.loadedParamsFilename = 'enterocyte_params_for_id.json'
    openWorkflowView.mockClear()
    await wrapper.vm.onWorkflowDraftAction({ draft: 'new-1', model: katp, panel: 'calibration' })
    // the module's own model, alone (#649)
    expect(openWorkflowView).toHaveBeenCalledWith('module', expect.anything(), { inputs: false, module: katp })
    expect(wrapper.vm.loadedObsFilename).toBe(null)
    expect(wrapper.vm.loadedParamsFilename).toBe(null)
    expect(wrapper.vm.needsObsData).toBe(true)
  })

  it("a box on the target keeps the study's obs_data and params_for_id for its Configure dialog", async () => {
    const wrapper = await mountApp()
    const target = { module_array: 'a.json' }
    wrapper.vm.wf.described.value = {
      loaded: true, path: '/p/enterocyte_calibration_workflow.json',
      workflow: { workflow_name: 'enterocyte', target, steps: [] },
      layout: { positions: {}, links: [], drafts: [{ id: 'new-1', model: target }] },
    }
    wrapper.vm.loadedParamsFilename = 'enterocyte_params_for_id.json'
    await wrapper.vm.onWorkflowDraftAction({ draft: 'new-1', model: target, panel: 'calibration', configure: true })
    expect(wrapper.vm.loadedParamsFilename).toBe('enterocyte_params_for_id.json')
  })

  it("a model box's Simulation opens its model alone and waits for the obs_data to vary", async () => {
    const { openWorkflowView } = await import('./lib/api')
    const wrapper = await mountApp()
    const kir = { module_type: 'i_K1', version: 'v1', parameterisation: 'k1998' }
    wrapper.vm.wf.described.value = {
      loaded: true, path: '/p/enterocyte_calibration_workflow.json',
      workflow: { workflow_name: 'enterocyte', target: { module_array: 'a.json' },
                  steps: [{ id: 'kir', model: kir }] },
      layout: { positions: {}, links: [], drafts: [{ id: 'new-2', model: kir }] },
    }
    openWorkflowView.mockClear()
    const tab = wrapper.vm.leftTab
    await wrapper.vm.onWorkflowDraftAction({ draft: 'new-2', model: kir, simulation: true })
    expect(openWorkflowView).toHaveBeenCalledWith('kir', expect.anything(), { inputs: false })
    expect(wrapper.vm.needsObsData).toBe(true)
    expect(wrapper.vm.simulationDraft).toBe('new-2')
    // no panel makes a simulation: the tab stays, and no run is waiting to make the box
    expect(wrapper.vm.leftTab).toBe(tab)
    expect(wrapper.vm.wf.target.value.draft).toBeUndefined()
    wrapper.vm.onSimulationMade()
    expect(wrapper.vm.simulationDraft).toBe(null)
    expect(wrapper.vm.needsObsData).toBe(false)
  })

  it('a step clicked in the Workflow view opens its panel, and the next run changes it', async () => {
    const { startCalibration } = await import('./lib/api')
    startCalibration.mockClear()
    const wrapper = await mountApp()
    const path = '/w/workflow/study/calibration_workflow.json'
    wrapper.vm.wf.described.value = {
      loaded: true, path,
      workflow: { workflow_name: 'study', steps: [
        { id: 'calibration-1', settings: { param_id_method: 'CMA-ES' } },
        { id: 'calibration-2', settings: {} },
        { id: 'sliders-1', kind: 'set', set: [] },
      ] },
    }
    // by default the latest calibration is changed
    expect(wrapper.vm.workflowSummary).toMatchObject({ mode: 'edit', step: 'calibration-2' })

    const { openWorkflowView } = await import('./lib/api')
    openWorkflowView.mockClear()
    await wrapper.vm.onSelectWorkflowStep('calibration-1')
    // the step becomes the current study, so Imports show its model and data
    expect(openWorkflowView).toHaveBeenCalledWith('calibration-1', expect.anything(), {})
    expect(wrapper.vm.leftTab).toBe('calibration')
    expect(wrapper.vm.workflowSummary).toMatchObject({ mode: 'edit', step: 'calibration-1' })
    wrapper.vm.onRunCalibration({ param_id_method: 'CMA-ES' })
    await flushPromises()
    expect(startCalibration.mock.calls[0][1].workflow_target).toEqual(
      { mode: 'edit', step: 'calibration-1', workflow: path })

    // a step no panel makes is selected with no error, and leaves the panel as it was; a
    // calibration run then does not change it
    await wrapper.vm.onSelectWorkflowStep('sliders-1')
    expect(wrapper.vm.wf.error.value).toBe('')
    expect(wrapper.vm.leftTab).toBe('calibration')
    expect(wrapper.vm.wf.runTarget('calibration')).not.toMatchObject({ step: 'sliders-1' })

    // a second calibration has to be asked for: New step puts a box on the chart, and the
    // next run makes it, once
    const { addWorkflowDraft } = await import('./lib/api')
    addWorkflowDraft.mockResolvedValueOnce({ ...wrapper.vm.wf.described.value, draft: 'new-1' })
    await wrapper.vm.onNewWorkflowStep()
    expect(wrapper.vm.workflowSummary).toMatchObject({ mode: 'new_step', step: 'new-1' })
    wrapper.vm.onRunCalibration({ param_id_method: 'CMA-ES' })
    await flushPromises()
    expect(startCalibration.mock.calls[1][1].workflow_target).toEqual(
      { mode: 'new_step', workflow: path, draft: 'new-1' })
  })

  it('sensitivity payload includes sim_time/pre_time from the protocol', async () => {
    const { startSensitivity } = await import('./lib/api')
    startSensitivity.mockClear()
    const wrapper = await mountApp()
    wrapper.vm.onRunSensitivity({ analysis_type: 'global' })
    await flushPromises()
    expect(startSensitivity).toHaveBeenCalledTimes(1)
    const settings = startSensitivity.mock.calls[0][1]
    expect(settings.sim_time).toBe(7)
    expect(settings.pre_time).toBe(1.5)
  })

  it('UQ payload includes sim_time/pre_time from the protocol', async () => {
    const { startUQ } = await import('./lib/api')
    startUQ.mockClear()
    const wrapper = await mountApp()
    wrapper.vm.onRunUQ({ method: 'mcmc' })
    await flushPromises()
    expect(startUQ).toHaveBeenCalledTimes(1)
    const settings = startUQ.mock.calls[0][1]
    expect(settings.sim_time).toBe(7)
    expect(settings.pre_time).toBe(1.5)
  })

  // CA's emulator staleness fingerprint covers protocol_info's times, so an
  // emulator trained on a different window than the calibration uses is rejected
  // as stale. One source is what keeps them equal.
  it('emulator training uses the same window', async () => {
    startEmulatorTraining.mockClear()
    const wrapper = await mountApp()
    wrapper.vm.onTrainEmulator({ model: 'GaussianProcess' })
    await flushPromises()
    expect(startEmulatorTraining).toHaveBeenCalledTimes(1)
    const settings = startEmulatorTraining.mock.calls[0][1]
    expect(settings.sim_time).toBe(7)
    expect(settings.pre_time).toBe(1.5)
  })

  // The exported pipeline is the study written down; it has to state the same
  // window the GUI ran.
  it('the exported pipeline states the same window', async () => {
    const wrapper = await mountApp()
    expect(wrapper.vm.exportPayload()).toMatchObject({ sim_time: 7, pre_time: 1.5 })
  })

  it("the exported pipeline's UQ stage flag is CA's do_uq", async () => {
    const wrapper = await mountApp()
    const enabled = wrapper.vm.exportPayload().enabled
    expect(enabled).toHaveProperty('do_uq')
    expect(enabled).not.toHaveProperty('do_mcmc')
  })
})

// Pointing Settings -> Python at an environment without autoemulate (a FEniCSx
// conda env, say) leaves every other tab working and emulation impossible. The
// tab has to say so from the outside -- the panel's form quietly degrading is
// what the user reported as a bug (#261).
describe('Emulator tab when emulation is unavailable', () => {
  const UNAVAILABLE = {
    supported: true,
    label: 'Emulator (surrogate model)',
    enable_flag: 'do_emulation',
    use_flag: 'use_emulator',
    options: [],
    models: [],
    available: false,
    interpreter: '/envs/fenicsx/bin/python',
    unavailable_reason:
      'The analysis interpreter /envs/fenicsx/bin/python cannot import autoemulate, ' +
      'which is what provides the emulator models, so there is nothing to train. ' +
      'Install it there with: /envs/fenicsx/bin/python -m pip install ' +
      '"autoemulate>=2.1,<3".',
  }

  it('does not flag the tab, but says what is missing on hover', async () => {
    // An emulator is optional. Marking the tab amber with a warning glyph made a
    // healthy app look faulty for every user who simply is not using one, so the
    // tab stays neutral and the tooltip carries the detail.
    getEmulatorDefaults.mockResolvedValueOnce(UNAVAILABLE)
    const wrapper = shallowMount(App)
    await flushPromises()
    const tab = wrapper.find('[data-testid="kind-emulator"]')
    expect(tab.classes()).not.toContain('warn')
    expect(wrapper.find('[data-testid="tab-emulator-warn"]').exists()).toBe(false)
    expect(tab.attributes('title')).toContain('autoemulate')
  })

  it('leaves the tab alone when emulation is available', async () => {
    getEmulatorDefaults.mockResolvedValueOnce({ ...UNAVAILABLE, available: true })
    const wrapper = shallowMount(App)
    await flushPromises()
    const tab = wrapper.find('[data-testid="kind-emulator"]')
    expect(tab.classes()).not.toContain('warn')
    expect(wrapper.find('[data-testid="tab-emulator-warn"]').exists()).toBe(false)
    expect(tab.attributes('title')).toBeUndefined()
  })

  it('is named Surrogate: emulators are one kind of surrogate, ROMs another', async () => {
    getEmulatorDefaults.mockResolvedValueOnce({ ...UNAVAILABLE, available: true })
    const wrapper = shallowMount(App)
    await flushPromises()
    expect(wrapper.find('[data-testid="kind-emulator"]').text()).toBe('Surrogate')
  })

  // A circulatory_autogen with no emulators at all is the same story from the
  // user's side, and the backend reports it as unavailable too.
  it('treats a circulatory_autogen with no emulator support the same way', async () => {
    // Same story from the other end -- and the same restraint: the panel explains
    // it, the tab does not raise an alarm.
    getEmulatorDefaults.mockResolvedValueOnce({ supported: false, options: [] })
    const wrapper = shallowMount(App)
    await flushPromises()
    expect(wrapper.find('[data-testid="kind-emulator"]').classes()).not.toContain('warn')
  })

  // The tick box is gone while unavailable, so leaving the flag on would be a
  // setting with no control -- and sensitivity / calibration / UQ would keep
  // asking circulatory_autogen for an emulator it cannot load.
  it('switches the analyses back off the emulator', async () => {
    getEmulatorDefaults.mockResolvedValueOnce(UNAVAILABLE)
    const wrapper = shallowMount(App)
    // Ticked before the interpreter was changed under it.
    wrapper.vm.emu.useEmulator.value = true
    await flushPromises()
    expect(wrapper.vm.emu.useEmulator.value).toBe(false)
  })

  it('keeps the flag when emulation is available', async () => {
    getEmulatorDefaults.mockResolvedValueOnce({ ...UNAVAILABLE, available: true })
    const wrapper = shallowMount(App)
    wrapper.vm.emu.useEmulator.value = true
    await flushPromises()
    expect(wrapper.vm.emu.useEmulator.value).toBe(true)
  })

  // Availability is answered by probing the interpreter chosen in Settings, so
  // it is not a constant of the session: changing the interpreter re-asks.
  it('re-reads availability when the interpreter changes', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    getEmulatorDefaults.mockClear()
    getEmulatorDefaults.mockResolvedValueOnce(UNAVAILABLE)
    wrapper.vm.pythonPath = '/envs/fenicsx/bin/python'
    await flushPromises()
    expect(getEmulatorDefaults).toHaveBeenCalled()
    // The re-probe is the point; the tooltip is where its answer surfaces.
    expect(wrapper.find('[data-testid="kind-emulator"]').attributes('title')).toContain(
      'autoemulate',
    )
  })
})

// Issue #333: a calibration with "use the emulator" on minimises the emulator's
// cost, while the line above the plots has always shown the solver's. The two
// are different functions of the same parameters, and nothing said so -- so the
// gap read as a bug. Both numbers, side by side, turn it into a quantity.
describe('App.vue cost line with the emulator in use (#333)', () => {
  const SOLVER = {
    cost: 1234.5,
    n_weighted: 2,
    incomplete: false,
    items: [{ label: 'u', cost: 600 }, { label: 'v', cost: 400 }],
    computed_by: 'circulatory_autogen',
  }
  const EMULATED = {
    cost: 987.6,
    n_weighted: 2,
    incomplete: false,
    items: [{ label: 'u', cost: 500 }, { label: 'v', cost: 400 }],
    computed_by: 'circulatory_autogen',
  }

  // Driven through the real path -- the prediction request, then a run -- rather
  // than by assigning the refs: the two costs are only comparable because they
  // are asked for at the same parameters, and that is the part worth testing.
  const shown = async ({ useEmulator = true, emulatorCost = EMULATED } = {}) => {
    // A trained emulator has to be found for the study, or the tick box unticks
    // itself -- there would be nothing to evaluate.
    getEmulatorInfo.mockResolvedValue({
      emulator_dir: '/out/emulators/m_obs',
      metadata: { feature_labels: ['u'] },
    })
    predictEmulator.mockResolvedValue({ labels: ['u'], values: [1], cost: emulatorCost })
    runProtocol.mockResolvedValue({ experiments: [{ time: [0, 1], outputs: {} }], cost: SOLVER })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.modelId.value = 'abc'
    // A run needs a window, and the protocol is where it comes from.
    wrapper.vm.obs.setObsData({
      protocol_info: { pre_times: [0], sim_times: [[1]] },
      data_items: [],
    })
    await flushPromises()
    wrapper.vm.emu.useEmulator.value = useEmulator
    await flushPromises()
    await wrapper.vm.runSimulation()
    await nextTick()
    return wrapper
  }

  it('shows the model cost and the emulator cost side by side', async () => {
    const wrapper = await shown()
    expect(wrapper.find('[data-testid="cost-value"]').text()).toBe('1235')
    expect(wrapper.find('[data-testid="em-cost-value"]').text()).toBe('987.6')
    expect(wrapper.find('[data-testid="em-cost-label"]').text()).toBe('em cost')
  })

  it('says which cost is over how many observables', async () => {
    const wrapper = await shown()
    const note = wrapper.find('[data-testid="cost-note"]').text()
    expect(note).toContain('cost: 2 of 2 observables')
    expect(note).toContain('em cost: 2 of 2')
  })

  // The answer to "why don't these match?" has to be *here*, where the question
  // is asked, not in a tab the user has no reason to open.
  it('explains that the calibration minimises the em cost', async () => {
    const wrapper = await shown()
    expect(wrapper.find('[data-testid="em-cost-value"]').attributes('title')).toContain(
      'minimises the em cost',
    )
  })

  it('looks exactly as it did when the emulator is not in use', async () => {
    const wrapper = await shown({ useEmulator: false })
    expect(wrapper.find('[data-testid="cost-value"]').text()).toBe('1235')
    expect(wrapper.find('[data-testid="em-cost-value"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="cost-note"]').text()).toContain('2 of 2 observables')
  })

  // A bundle that cannot be scored (no obs_data CA can parse, labels that no
  // longer match) sends no cost. That is a silence, not an error banner.
  it('shows only the model cost when the emulator cannot be scored', async () => {
    const wrapper = await shown({ emulatorCost: null })
    expect(wrapper.find('[data-testid="cost-value"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="em-cost-value"]').exists()).toBe(false)
  })

  // Two costs of two different parameter sets are not a comparison -- but that is a thing
  // to say about the number, not a reason to remove it. It used to be withheld, which made
  // every re-run blank the figure and bring it back a moment later: a flicker on a value
  // that had not become unknown. It is shown and marked instead.
  it('marks the em cost stale rather than hiding it when it trails the run', async () => {
    const wrapper = await shown()
    wrapper.vm.emulatorCostAt = '{"a/alpha":2}'
    await nextTick()
    const value = wrapper.find('[data-testid="em-cost-value"]')
    expect(value.exists()).toBe(true)
    expect(value.attributes('data-stale')).toBe('true')
    expect(value.classes()).toContain('em-cost-stale')
    expect(value.attributes('title')).toMatch(/recomputed/)
  })

  // ...and once it catches up it is an ordinary current figure again.
  it('drops the stale marking once the em cost is of the run on screen', async () => {
    const wrapper = await shown()
    wrapper.vm.emulatorCostAt = wrapper.vm.lastRunAt
    await nextTick()
    const value = wrapper.find('[data-testid="em-cost-value"]')
    expect(value.exists()).toBe(true)
    expect(value.attributes('data-stale')).toBe('false')
    expect(value.classes()).not.toContain('em-cost-stale')
  })

  // The "about one run in ten it never comes back" case. Two refreshes overlap and the
  // *earlier* one resolves last; unguarded, it wrote its own older signature into
  // emulatorCostAt, which then never matched the run again.
  it('ignores a prediction that is overtaken by a newer one', async () => {
    const wrapper = await shown()
    const slow = { labels: ['u'], values: [1], cost: { cost: 111 } }
    const fresh = { labels: ['u'], values: [2], cost: { cost: 222 } }

    let releaseSlow
    predictEmulator.mockImplementationOnce(
      () => new Promise((resolve) => { releaseSlow = () => resolve(slow) }),
    )
    predictEmulator.mockResolvedValueOnce(fresh)

    const first = wrapper.vm.refreshEmulatorFeatures()
    const second = wrapper.vm.refreshEmulatorFeatures()
    await second
    releaseSlow()
    await first
    await nextTick()

    // The newer answer stands, and the older one did not overwrite the signature.
    expect(wrapper.vm.emulatorCost.cost).toBe(222)
    expect(wrapper.vm.emulatorCostAt).toBe(wrapper.vm.paramSignature())
  })
})

// The same capability at the calibration's best fit: which model the Analysis
// tab's per-observable errors and cost describe (#333).
describe('App.vue calibration errors against model or emulator (#333)', () => {
  const BEST = { 'a/alpha': 1.5 }
  const MODEL_COST = { cost: 12, n_weighted: 1, items: [{ label: 'u', percent_error: 5, std_error: 1, cost: 12 }] }
  const EMU_COST = { cost: 9, n_weighted: 1, items: [{ label: 'u', percent_error: 3, std_error: 0.5, cost: 9 }] }

  const withBestFit = async ({ emulator = true } = {}) => {
    getEmulatorInfo.mockResolvedValue(
      emulator
        ? { emulator_dir: '/out/emulators/m_obs', metadata: { feature_labels: ['u'] } }
        : {},
    )
    costAtParams.mockResolvedValue({ cost: MODEL_COST, emulator_cost: EMU_COST })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.modelId.value = 'abc'
    wrapper.vm.obs.setObsData({ data_items: [], has_protocol: false })
    await flushPromises()
    wrapper.vm.calib.bestParams.value = { ...BEST }
    await flushPromises()
    return wrapper
  }

  it('scores the best fit both ways, in one request', async () => {
    costAtParams.mockClear()
    const wrapper = await withBestFit()
    expect(costAtParams).toHaveBeenCalledTimes(1)
    // Physical values for the solver, theta for the emulator -- one point.
    const [, params, options] = costAtParams.mock.calls[0]
    expect(params).toEqual(BEST)
    expect(options.analysisParams).toEqual(BEST)
    expect(wrapper.vm.bestFitScores).toEqual({ model: MODEL_COST, emulator: EMU_COST })
  })

  // The tick box switches between two payloads that are already here. A solver
  // run per click would make it unusable.
  it('does not re-measure when nothing about the best fit changed', async () => {
    const wrapper = await withBestFit()
    costAtParams.mockClear()
    wrapper.vm.calib.bestParams.value = { ...BEST }
    await flushPromises()
    expect(costAtParams).not.toHaveBeenCalled()
  })

  it('asks again for a new best fit', async () => {
    const wrapper = await withBestFit()
    costAtParams.mockClear()
    wrapper.vm.calib.bestParams.value = { 'a/alpha': 2.5 }
    await flushPromises()
    expect(costAtParams).toHaveBeenCalledTimes(1)
  })

  it('offers nothing to compare when the study has no emulator', async () => {
    costAtParams.mockClear()
    const wrapper = await withBestFit({ emulator: false })
    expect(costAtParams).not.toHaveBeenCalled()
    expect(wrapper.vm.bestFitScores).toBe(null)
  })
})

// The emulator's predicted features still draw their dotted overlay when the cost
// cannot be computed, so a silent null left lines on the plot with no number beside
// them and nothing to act on -- which is how this was reported.
describe('em cost says why it is missing', () => {
  const shownWithReason = async (predictResponse) => {
    getEmulatorInfo.mockResolvedValue({
      emulator_dir: '/out/emulators/m_obs',
      metadata: { feature_labels: ['u'] },
    })
    predictEmulator.mockResolvedValue(predictResponse)
    runProtocol.mockResolvedValue({
      experiments: [{ time: [0, 1], outputs: {} }],
      cost: { cost: 1.0, items: [] },
    })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.modelId.value = 'abc'
    wrapper.vm.obs.setObsData({
      protocol_info: { pre_times: [0], sim_times: [[1]] },
      data_items: [],
    })
    await flushPromises()
    wrapper.vm.emu.useEmulator.value = true
    await flushPromises()
    await wrapper.vm.runSimulation()
    await nextTick()
    return wrapper
  }

  const REASON =
    'the emulator has no prediction for "min(T_{p3}) (min heat/T_p3)". Its features were ' +
    'fixed when it was trained, so an observable added or renamed since is not among them ' +
    '-- retrain the emulator for this obs_data'

  it('renders the backend reason where the number would be', async () => {
    const wrapper = await shownWithReason({
      labels: ['u'], values: [1], cost: null, cost_unavailable: REASON,
    })
    const note = wrapper.find('[data-testid="em-cost-unavailable"]')
    expect(note.exists()).toBe(true)
    expect(note.text()).toContain('min(T_{p3})')
    // ...and no em cost value, since there is none.
    expect(wrapper.find('[data-testid="em-cost-value"]').exists()).toBe(false)
  })

  it('says nothing once a cost is available', async () => {
    const wrapper = await shownWithReason({
      labels: ['u'], values: [1], cost: { cost: 2.5, items: [] },
    })
    expect(wrapper.find('[data-testid="em-cost-unavailable"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="em-cost-value"]').text()).toBe('2.5')
  })
})

// The guided tour anchors on data-testid, so the anchors are asserted the same
// way tested elements are -- a rename that breaks the tour breaks a test first.
// Emulator only (#361): with a trained emulator, the sliders can drive the emulator alone and leave the
// (slow) model to a button.
describe('App.vue Emulator only (#361)', () => {
  const setup = async ({ trained = true } = {}) => {
    getEmulatorInfo.mockResolvedValue({
      emulator_dir: '/out/emulators/m_obs',
      metadata: trained ? { feature_labels: ['u'] } : null,
    })
    predictEmulator.mockResolvedValue({ labels: ['u'], values: [7], cost: null })
    runProtocol.mockResolvedValue({ experiments: [{ time: [0, 1], outputs: {} }], cost: null })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.modelId.value = 'abc'
    wrapper.vm.obs.setObsData({ protocol_info: { pre_times: [0], sim_times: [[1]] }, data_items: [] })
    wrapper.vm.sliders.addSlider('a/alpha', { min: 0, max: 2, value: 1 })
    await flushPromises()
    vi.advanceTimersByTime(1000)
    await flushPromises()
    return wrapper
  }
  const panel = (wrapper) => wrapper.findComponent({ name: 'ControlPanel' })
  const moveSlider = async (wrapper, value) => {
    wrapper.vm.sliders.setValue('a/alpha', value)
    await nextTick()
    vi.advanceTimersByTime(1000)
    await flushPromises()
  }

  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('offers the switch only when a trained emulator is loaded', async () => {
    expect(panel(await setup({ trained: false })).props('emulatorAvailable')).toBe(false)
    expect(panel(await setup()).props('emulatorAvailable')).toBe(true)
  })

  it('with it on, a slider move runs no model and redraws the emulator features', async () => {
    const wrapper = await setup()
    panel(wrapper).vm.$emit('update:emulatorOnly', true)
    await flushPromises()
    runProtocol.mockClear()
    predictEmulator.mockClear()
    await moveSlider(wrapper, 1.5)
    expect(runProtocol).not.toHaveBeenCalled()
    expect(predictEmulator).toHaveBeenCalledWith('abc', expect.objectContaining({ 'a/alpha': 1.5 }), expect.anything())
    expect(wrapper.vm.emulatorFeatureMap).toEqual({ u: 7 })
  })

  it('runs the model from Run full model, and again when the switch is turned off', async () => {
    const wrapper = await setup()
    wrapper.vm.emu.emulatorOnly.value = true
    await flushPromises()
    await moveSlider(wrapper, 1.5)
    runProtocol.mockClear()
    panel(wrapper).vm.$emit('run-full')
    await flushPromises()
    expect(runProtocol).toHaveBeenCalledTimes(1)
    runProtocol.mockClear()
    wrapper.vm.emu.emulatorOnly.value = false
    await nextTick()
    vi.advanceTimersByTime(1000)
    await flushPromises()
    expect(runProtocol).toHaveBeenCalledTimes(1)
  })

  it('a run scheduled before App unmounts never starts', async () => {
    const wrapper = await setup({ trained: false })
    runProtocol.mockClear()
    wrapper.vm.sliders.setValue('a/alpha', 1.5)
    await nextTick()
    wrapper.unmount()
    vi.advanceTimersByTime(1000)
    await flushPromises()
    expect(runProtocol).not.toHaveBeenCalled()
  })

  it('without it, a slider move runs the model as before', async () => {
    const wrapper = await setup()
    runProtocol.mockClear()
    await moveSlider(wrapper, 1.5)
    expect(runProtocol).toHaveBeenCalledTimes(1)
  })
})

describe('tour anchors', () => {
  it('marks the Output plots pane', () => {
    const wrapper = shallowMount(App)
    expect(wrapper.find('[data-testid="plot-groups"]').exists()).toBe(true)
  })
})

// The tour itself: App owns the step index and the "have they seen it" flag,
// and the overlay is a stub under shallowMount -- so these assert on the stub's
// props, not on rendered bubble DOM (TourOverlay.test.js covers that).
describe('guided tour', () => {
  beforeEach(() => {
    localStorage.clear()
  })
  afterEach(() => {
    localStorage.clear()
  })

  const overlay = (wrapper) => wrapper.findComponent(TourOverlay)

  it('offers a Tutorial button in the top bar', () => {
    const wrapper = shallowMount(App)
    expect(wrapper.find('[data-testid="tour-start"]').exists()).toBe(true)
    // Nothing runs until it is asked for.
    expect(overlay(wrapper).exists()).toBe(false)
  })

  it('pulses only until the tour has been met once', async () => {
    const fresh = shallowMount(App)
    expect(fresh.find('[data-testid="tour-start"]').classes()).toContain('tour-pulse')

    localStorage.setItem('cuflynx-tour-seen', '1')
    const seen = shallowMount(App)
    expect(seen.find('[data-testid="tour-start"]').classes()).not.toContain('tour-pulse')
  })

  it('opens the overlay at step 0 with the whole step list', async () => {
    const wrapper = shallowMount(App)
    await wrapper.find('[data-testid="tour-start"]').trigger('click')
    await nextTick()
    const tour = overlay(wrapper)
    expect(tour.exists()).toBe(true)
    expect(tour.props('step')).toBe(0)
    expect(tour.props('steps')).toBe(TOUR_STEPS)
    expect(tour.props('steps').length).toBe(43)
    // The ctx is getters over App's own state, read on the overlay's tick.
    expect(typeof tour.props('ctx').hasModel).toBe('function')
    expect(tour.props('ctx').hasModel()).toBe(false)
    // Starting it is itself an answer to "have they met it".
    expect(localStorage.getItem('cuflynx-tour-seen')).toBe('1')
  })

  it('closes on the overlay saying so, and remembers', async () => {
    const wrapper = shallowMount(App)
    await wrapper.find('[data-testid="tour-start"]').trigger('click')
    await nextTick()
    overlay(wrapper).vm.$emit('close', 'skip')
    await nextTick()
    expect(overlay(wrapper).exists()).toBe(false)
    expect(localStorage.getItem('cuflynx-tour-seen')).toBe('1')
    expect(wrapper.find('[data-testid="tour-start"]').classes()).not.toContain('tour-pulse')
  })

  // Skipping is "not now", not "never again": reopening resumes where it was
  // left, rather than replaying from 1 -- which, with a model already loaded,
  // then skipped forward past every step about getting one and landed the user
  // in the middle with nothing behind them.
  it('resumes where it was skipped', async () => {
    const wrapper = shallowMount(App)
    await wrapper.find('[data-testid="tour-start"]').trigger('click')
    await nextTick()
    overlay(wrapper).vm.$emit('update:step', 19)
    await nextTick()

    overlay(wrapper).vm.$emit('close', 'skip')
    await nextTick()
    await wrapper.find('[data-testid="tour-start"]').trigger('click')
    await nextTick()
    expect(overlay(wrapper).props('step')).toBe(19)
  })

  // Finishing is different: there is nothing left to resume, so the next run
  // starts at the top.
  it('starts again from the beginning once it has been finished', async () => {
    const wrapper = shallowMount(App)
    await wrapper.find('[data-testid="tour-start"]').trigger('click')
    await nextTick()
    overlay(wrapper).vm.$emit('update:step', 19)
    await nextTick()
    expect(overlay(wrapper).props('step')).toBe(19)

    overlay(wrapper).vm.$emit('close', 'finish')
    await nextTick()
    await wrapper.find('[data-testid="tour-start"]').trigger('click')
    await nextTick()
    expect(overlay(wrapper).props('step')).toBe(0)
  })
})

// Reopening a working dir (#255). Everything a finished run left is on
// disk; before this, clicking Load filled the result panels and left the study
// itself -- the model, its obs_data, its params_for_id -- on the floor, and the
// Progress tab and the sensitivity heatmap empty beside results that had loaded.
describe('App.vue reopening a working dir', () => {
  const STUDY = {
    model: '/out/Model_calibrated.cellml',
    model_is_calibrated: true,
    obs_data: '/out/run/abc_obs_data_260824_091622.json',
    params_for_id: '/out/run/abc_params_for_id_260824_091622.json',
    file_prefix: 'Model',
  }
  const OPENED = {
    model_id: 'reopened-1',
    name: 'Model',
    model_filename: 'Model_calibrated.cellml',
    model_is_calibrated: true,
    variable_count: 12,
    params: [],
    odes: [],
    obs_data: {
      filename: 'abc_obs_data_260824_091622.json',
      data_items: [{ data_item_name: 'x' }],
      prediction_items: [],
      protocol_info: { pre_times: [0], sim_times: [[1]] },
      n_experiments: 1,
    },
    params_for_id: {
      filename: 'abc_params_for_id_260824_091622.json',
      params: [{ name: 'a/alpha', qnames: ['a/alpha'], min: 0.1, max: 3 }],
    },
    warnings: [],
    study_paths: { run_dir: '/out/run' },
  }
  const FOUND = (over = {}) => ({
    dir: '/out',
    run_dir: '/out/run',
    found: ['calibration', 'progress', 'sensitivity', 'study inputs'],
    missing: [],
    study: STUDY,
    calibration: { best: { params: { 'a/alpha': 2 }, cost: 0.5 }, modifiers: [] },
    progress: {
      param_names: ['a/alpha'],
      cost_history: [[0.9], [0.5]],
      param_history: [[0.2], [0.4]],
      start_costs: [],
      start_params: { param_names: [], starts: [] },
      grad_history: [],
      start_grads: { param_names: [], starts: [] },
    },
    sensitivity: {
      sobol: {
        indices: { S1: { 'a/x': { 'a/alpha': 0.4 } } },
        param_names: ['a/alpha'],
        output_names: ['a/x'],
      },
      local: null,
    },
    uq: {
      params: [{ name: 'a/alpha', mean: 1, sd: 0.1 }],
      progress: {
        steps: 40,
        walkers: 4,
        num_params: 1,
        param_labels: ['a/alpha'],
        walkers_shown: 4,
        trace_steps: [0, 39],
        traces: [[[1, 2]]],
        cumulative_mean: { steps: [0, 39], means: [[1, 1.1]] },
        autocorrelation: { lags: [0, 1], values: [[1, 0.5]] },
      },
    },
    emulator: {},
    ...over,
  })

  beforeEach(() => {
    loadWorkingDir.mockReset()
    openStudyFromOutputs.mockReset()
  })

  const load = async (found = FOUND()) => {
    loadWorkingDir.mockResolvedValue(found)
    openStudyFromOutputs.mockResolvedValue(OPENED)
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.workingDir = '/out'
    await nextTick()
    await wrapper.vm.loadOutputsFromDirectory()
    await flushPromises()
    return wrapper
  }

  it('brings back the model, obs_data and params_for_id the run was made from', async () => {
    const wrapper = await load()
    // Asked for by the study's file_prefix -- the stem of the file the user
    // loaded, which is what CA names its outputs after. Passing the CellML
    // <model name> here is what made `generated_models/<prefix>` unfindable.
    expect(openStudyFromOutputs).toHaveBeenCalledWith('/out', '/out/run', null)
    expect(wrapper.vm.model.modelId.value).toBe('reopened-1')
    expect(wrapper.vm.obs.dataItems.value).toHaveLength(1)
    expect(Object.keys(wrapper.vm.paramsForId.paramSpecs.value)).toEqual(['a/alpha'])
    expect(wrapper.vm.paramsForId.filename.value).toBe('abc_params_for_id_260824_091622.json')
  })

  it('installs the study before the results, which a model load would clear', async () => {
    // onModelLoaded clears the obs/params stores and every derived one, so a
    // best fit applied first would be wiped by the study that produced it.
    const wrapper = await load()
    expect(wrapper.vm.calib.bestParams.value).toEqual({ 'a/alpha': 2 })
    expect(wrapper.vm.obs.dataItems.value).toHaveLength(1)
  })

  it('fills the Progress tab from the history the run recorded', async () => {
    const wrapper = await load()
    expect(wrapper.vm.calib.costHistory.value).toEqual([[0.9], [0.5]])
    expect(wrapper.vm.calib.paramHistory.value.generations).toEqual([[0.2], [0.4]])
    expect(wrapper.vm.calib.paramHistory.value.paramNames).toEqual(['a/alpha'])
  })

  it("shows CA's best cost as the best fit's, not the last one in the history", async () => {
    const base = FOUND()
    const wrapper = await load({
      ...base, calibration: { best: { params: { 'a/alpha': 2 }, cost: 0.4 }, modifiers: [] } })
    wrapper.vm.calib.percentError.value = [1]
    wrapper.vm.calib.errorLabels.value = ['x (max)']
    expect(wrapper.vm.bestFitBaseline.cost).toBe(0.4)
    wrapper.vm.calib.cost.value = null
    expect(wrapper.vm.bestFitBaseline.cost).toBe(0.5)
  })

  it('drops the answer when a model was loaded while the folder was read', async () => {
    let answer
    loadWorkingDir.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.workingDir = '/out'
    await nextTick()
    const reading = wrapper.vm.loadOutputsFromDirectory()
    await wrapper.vm.onModelLoaded({ model_id: 'dropped', name: 'mine' })
    answer(FOUND())
    await reading
    await flushPromises()
    expect(openStudyFromOutputs).not.toHaveBeenCalled()
    expect(wrapper.vm.model.modelId.value).toBe('dropped')
    expect(wrapper.vm.loadedOutputsSummary).toBe('')
  })

  it('shows the workflow the server opened, though its answer came after another model', async () => {
    let answer
    loadWorkingDir.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.workingDir = '/out'
    await nextTick()
    const reading = wrapper.vm.loadOutputsFromDirectory()
    await wrapper.vm.onModelLoaded({ model_id: 'dropped', name: 'mine' })
    getWorkflow.mockResolvedValueOnce({ loaded: true, path: '/out/b.json', status: { steps: {} } })
    answer({ ...FOUND(), study_workflow: { path: '/out/b.json', opened: true } })
    await reading
    await flushPromises()
    expect(wrapper.vm.wf.described.value.path).toBe('/out/b.json')
    expect(wrapper.vm.model.modelId.value).toBe('dropped')
  })

  it('fills the Progress tab from a run that recorded parameters and no costs (CMA-ES)', async () => {
    const base = FOUND()
    const wrapper = await load({ ...base, progress: { ...base.progress, cost_history: [] } })
    expect(wrapper.vm.calib.costHistory.value).toEqual([])
    expect(wrapper.vm.calib.paramHistory.value.generations).toEqual([[0.2], [0.4]])
  })

  it('fills the sensitivity heatmap, which is read off a saved run', async () => {
    // `sa.indices` is a computed over the selected result: the old code assigned
    // to it, which changed nothing at all and left this panel empty.
    const wrapper = await load()
    expect(wrapper.vm.sa.indices.value).toEqual({ S1: { 'a/x': { 'a/alpha': 0.4 } } })
    expect(wrapper.vm.sa.paramNames.value).toEqual(['a/alpha'])
    expect(wrapper.vm.sa.results.value).toHaveLength(1)
  })

  it('reloading the same directory refreshes its run rather than stacking copies', async () => {
    const wrapper = await load()
    await wrapper.vm.loadOutputsFromDirectory()
    await flushPromises()
    expect(wrapper.vm.sa.results.value).toHaveLength(1)
  })

  it("fills the Analysis tab's per-observable errors from the run's error vectors", async () => {
    // CA's reader names them percent_error / std_error / error_labels, as a live run does.
    const wrapper = await load(FOUND({
      calibration: {
        best: { params: { 'a/alpha': 2 }, cost: 0.5 }, modifiers: [],
        error_vectors: { percent_error: [-4.5, 15.9], std_error: [-1, 1.6],
          error_labels: ['\\tau_{T0}', 'T0'] },
      },
    }))
    expect(wrapper.vm.calib.percentError.value).toEqual([-4.5, 15.9])
    expect(wrapper.vm.calib.stdError.value).toEqual([-1, 1.6])
    expect(wrapper.vm.calib.errorLabels.value).toEqual(['\\tau_{T0}', 'T0'])
  })

  it("shows a profile-likelihood run's profiles in the Analysis tab", async () => {
    const profiles = [{ param_name: 'a/alpha', best_val: 2, param_values: [1, 2, 3],
      costs: [3, 0.5, 2], ci_95: { lower: 1.5, upper: 2.6, cost_threshold: 1.2 } }]
    const wrapper = await load(FOUND({
      identifiability: { method: 'profile_likelihood', profiles } }))
    expect(wrapper.vm.iaJob.profiles.value).toEqual(profiles)
  })

  it('fills the UQ Progress tab from the chain behind the posterior', async () => {
    // The posterior says where the sampler ended up; these are the trace,
    // cumulative-mean and autocorrelation views of the run that got there.
    const wrapper = await load()
    expect(wrapper.vm.uq.progress.value.steps).toBe(40)
    expect(wrapper.vm.uq.progress.value.param_labels).toEqual(['a/alpha'])
    expect(wrapper.vm.uq.params.value).toHaveLength(1)
  })

  it('fills every panel from the study workflow steps the server read', async () => {
    const band = { available: true, labels: ['a/x'], lo: [-1], median: [0], hi: [1] }
    const wrapper = await load(FOUND({
      sensitivity: {
        sobol: { indices: { S1: { 'x (Exp0, Sub0)': { 'a/alpha': 0.4 } } },
          param_names: ['a/alpha'], output_names: ['x (Exp0, Sub0)'] },
        local: { indices: { local: { 'x (Exp0, Sub0)': { 'a/alpha': -0.7 } } },
          param_names: ['a/alpha'], output_names: ['x (Exp0, Sub0)'] },
      },
      uq: { params: [{ qname: 'a/alpha', mean: 1 }], method: 'laplace',
        coverage: { coverage: { levels: {} } }, posterior_predictive: band, progress: null },
      study_steps: { calibration: 'calibration-2', sobol: 'sobol-1', local: 'local-sa-1',
        uq: 'laplace-1' },
    }))
    expect(wrapper.vm.calib.bestParams.value).toEqual({ 'a/alpha': 2 })
    expect(wrapper.vm.sa.results.value.map((r) => r.method).sort()).toEqual(['local', 'sobol'])
    expect(wrapper.vm.uq.method.value).toBe('laplace')
    expect(wrapper.vm.uq.posteriorPredictive.value).toEqual(band)
    expect(wrapper.vm.uq.coverage.value).toEqual({ coverage: { levels: {} } })
    expect(wrapper.vm.loadedOutputsSummary).toContain(
      'From study workflow steps: calibration calibration-2, sobol sobol-1, local local-sa-1, '
      + 'uq laplace-1')
  })

  it('a step with no posterior leaves the posterior and its predictive check as they were', async () => {
    const band = { available: true, labels: ['a/x'], lo: [-1], median: [0], hi: [1] }
    const coverage = { coverage: { levels: {} } }
    const wrapper = await load(FOUND({
      uq: { params: [{ qname: 'a/alpha', mean: 1 }], method: 'mcmc', coverage,
        posterior_predictive: band, progress: null },
    }))
    loadWorkingDir.mockResolvedValue(FOUND({ uq: undefined }))
    await wrapper.vm.loadOutputsFromDirectory()
    await flushPromises()
    expect(wrapper.vm.uq.params.value).toHaveLength(1)
    expect(wrapper.vm.uq.coverage.value).toEqual(coverage)
    expect(wrapper.vm.uq.posteriorPredictive.value).toEqual(band)
  })

  it('a directory with no chain leaves the trace plots as they were', async () => {
    // Same rule the live poll follows: a payload with no steps is not a chain,
    // and must not replace one already on screen.
    const wrapper = await load()
    await wrapper.vm.loadOutputsFromDirectory()
    await flushPromises()
    loadWorkingDir.mockResolvedValue(FOUND({ uq: { params: [], progress: null } }))
    await wrapper.vm.loadOutputsFromDirectory()
    await flushPromises()
    expect(wrapper.vm.uq.progress.value.steps).toBe(40)
  })

  it('asks by file_prefix, not by the name inside the CellML', async () => {
    const wrapper = await load()
    wrapper.vm.model.setModel({
      model_id: 'm', name: 'CardiovascularSystem', filename: '3compartment_flat.cellml',
    })
    await nextTick()
    await wrapper.vm.loadOutputsFromDirectory()
    await flushPromises()
    expect(loadWorkingDir.mock.calls.at(-1)[1]).toBe('3compartment_flat')
    expect(openStudyFromOutputs.mock.calls.at(-1)[2]).toBe('3compartment_flat')
  })

  it('says which study it opened, and that the model is the calibrated one', async () => {
    const wrapper = await load()
    expect(wrapper.vm.loadedOutputsSummary).toContain('Opened Model')
    expect(wrapper.vm.loadedOutputsSummary).toContain('calibrated model')
  })

  it('says the solver settings a study brought as a note, not as a failure to open it', async () => {
    loadWorkingDir.mockResolvedValue(FOUND())
    openStudyFromOutputs.mockResolvedValue({
      ...OPENED,
      warnings: ['Solver options taken from this study: MaximumStep=0.0005.'],
    })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.workingDir = '/out'
    await wrapper.vm.loadOutputsFromDirectory()
    await flushPromises()
    const summary = wrapper.vm.loadedOutputsSummary
    expect(summary).toContain('Opened Model')
    expect(summary).toContain('. Solver options taken from this study: MaximumStep=0.0005')
    expect(summary).not.toContain('Could not open')
  })

  it('opens no study, and reports no failure, from a folder with inputs but no run (#641)', async () => {
    loadWorkingDir.mockResolvedValue(FOUND({ study: { ...STUDY, model: null, model_is_calibrated: false } }))
    openStudyFromOutputs.mockClear()
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.workingDir = '/out'
    await wrapper.vm.loadOutputsFromDirectory()
    await flushPromises()
    expect(openStudyFromOutputs).not.toHaveBeenCalled()
    expect(wrapper.vm.loadedOutputsSummary).not.toContain('Could not open')
  })

  it('says which part of an opened study could not be read', async () => {
    loadWorkingDir.mockResolvedValue(FOUND())
    openStudyFromOutputs.mockResolvedValue({
      ...OPENED,
      params_for_id: { filename: 'p.csv', error: 'no rows' },
    })
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.workingDir = '/out'
    await wrapper.vm.loadOutputsFromDirectory()
    await flushPromises()
    expect(wrapper.vm.loadedOutputsSummary).toContain(
      'Opened Model (calibrated model). Could not open part of the study: p.csv: no rows')
  })

  it('shows what the reload loaded in the status bar, until another model is loaded', async () => {
    const wrapper = await load()
    const bar = () => wrapper.findComponent({ name: 'StatusBar' })
    expect(bar().props('info')).toContain('Opened Model')
    await wrapper.vm.onModelLoaded({ model_id: 'other', name: 'Other', filename: 'o.cellml' })
    await flushPromises()
    expect(bar().props('info')).toBe('')
  })

  it('still shows the results when the study cannot be opened', async () => {
    // Results are worth showing even when the model that produced them is not
    // loadable -- but the failure is said out loud rather than left as an empty
    // Parameters tab beside a full Analysis one.
    openStudyFromOutputs.mockRejectedValue({
      response: { data: { detail: 'no model to open in /out' } },
    })
    loadWorkingDir.mockResolvedValue(FOUND())
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.workingDir = '/out'
    await wrapper.vm.loadOutputsFromDirectory()
    await flushPromises()
    expect(wrapper.vm.calib.bestParams.value).toEqual({ 'a/alpha': 2 })
    expect(wrapper.vm.loadedOutputsSummary).toContain('no model to open')
  })

  it('does not ask for a study when the directory holds only results', async () => {
    await load(FOUND({ study: { model: null, obs_data: null, params_for_id: null } }))
    expect(openStudyFromOutputs).not.toHaveBeenCalled()
  })
})

// The params editor's baseline column (#350) is only useful if the value it sets
// leaves the dialog. This is the join between the two halves that are unit-tested
// either side of it: the dialog emits `baselines`, useSliders holds fixed values,
// and App is what connects them to the values the model is actually given.
describe('a baseline set on a parameter that is not calibrated (#350)', () => {
  function paramValues(wrapper) {
    // The same object App hands FileImport as `:param-values`, which is what a
    // PhLynx send with source "current" posts and what the writer substitutes
    // into the CellML.
    return wrapper.findComponent({ name: 'FileImport' }).props('paramValues')
  }

  it('reaches the values the model is given, for calibrated and uncalibrated alike', async () => {
    const wrapper = shallowMount(App, { attachTo: document.body })
    await flushPromises()

    wrapper.findComponent({ name: 'FileImport' }).vm.$emit('params-loaded', {
      params: [{ qname: 'aortic_root/C', min: 1e-9, max: 5e-8, initial_value: 1e-8 }],
      filename: 'p.json',
      baselines: {
        'aortic_root/C': 2e-8, // calibrated: becomes the slider's start point
        'parameters/R_pvn': 4.2e6, // not calibrated: has no slider at all
      },
    })
    await flushPromises()

    const values = paramValues(wrapper)
    // Without the fixed-value half, this key is simply absent and the solver --
    // and the exported CellML -- keep the model's own value.
    expect(values['parameters/R_pvn']).toBe(4.2e6)
    expect(values['aortic_root/C']).toBe(2e-8)
    wrapper.unmount()
  })

  it('lets a later slider move win over the baseline it started from', async () => {
    // The calibrated half is a *starting point*, not a fixed value: a fixed value
    // shadowing the slider would let the run and the handle disagree.
    const wrapper = shallowMount(App, { attachTo: document.body })
    await flushPromises()

    wrapper.findComponent({ name: 'FileImport' }).vm.$emit('params-loaded', {
      params: [{ qname: 'aortic_root/C', min: 1e-9, max: 5e-8, initial_value: 1e-8 }],
      filename: 'p.json',
      baselines: { 'aortic_root/C': 2e-8 },
    })
    await flushPromises()

    wrapper.vm.sliders.setValue('aortic_root/C', 3e-8)
    await nextTick()
    expect(paramValues(wrapper)['aortic_root/C']).toBe(3e-8)
    wrapper.unmount()
  })

  it('a params file with no baselines leaves the values alone', async () => {
    // Loading a params_for_id from disk carries none, and must not clear
    // anything or invent a fixed value.
    const wrapper = shallowMount(App, { attachTo: document.body })
    await flushPromises()

    wrapper.findComponent({ name: 'FileImport' }).vm.$emit('params-loaded', {
      params: [{ qname: 'aortic_root/C', min: 1e-9, max: 5e-8, initial_value: 1e-8 }],
      filename: 'p.json',
    })
    await flushPromises()

    const values = paramValues(wrapper)
    expect(values['aortic_root/C']).toBe(1e-8)
    expect(Object.keys(values)).toEqual(['aortic_root/C'])
    wrapper.unmount()
  })
})

describe('App.vue: calibrating PhLynx selections (PhLynx #492)', () => {
  const SELECTION_WORKFLOW = {
    loaded: true, path: '/up/workflows/m1/calibration_workflow.json',
    workflow: { workflow_name: 'from_phlynx', steps: [{ id: 'left', model: { select: ['C'] } }] },
    plan: { steps: [{ id: 'left', model: { select: ['C'] } }] },
  }
  const UNSET = {
    response: { data: { detail: {
      message: 'step "left": 1 parameter(s) have no value: C/x.',
      unset_parameters: { step_id: 'left', names: ['C/x'] },
    } } },
  }

  beforeEach(() => {
    vi.clearAllMocks()
  })

  // The Workflow view's chart, entered from the Workflow bar when none is loaded (a loaded
  // one is always shown); WorkflowPanel's props and events pass through it.
  async function openView(wrapper) {
    if (!wrapper.findComponent({ name: 'WorkflowBar' }).props('level')) {
      wrapper.findComponent({ name: 'WorkflowBar' }).vm.$emit('enter')
      await flushPromises()
    }
    return wrapper.findComponent({ name: 'WorkflowView' })
  }

  it('opens an archive whose workflow calibrates selections straight away', async () => {
    loadWorkflow.mockResolvedValueOnce(SELECTION_WORKFLOW)
    openWorkflowView.mockResolvedValueOnce(null)
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.findComponent({ name: 'FileImport' }).vm.$emit('model-loaded', {
      model_id: 'm1', model_filename: 'whole.cellml',
      calibration_workflow: { filename: 'calibration_workflow.json',
                              path: SELECTION_WORKFLOW.path, select_steps: ['left'] },
    })
    await flushPromises()
    expect(loadWorkflow).toHaveBeenCalledWith(expect.objectContaining({ path: SELECTION_WORKFLOW.path }))
    expect(wrapper.findComponent({ name: 'WorkflowBar' }).props('level')).toBe('chart')
    expect(wrapper.findComponent({ name: 'WorkflowView' }).exists()).toBe(true)
  })

  it('re-reads the open workflow after an editor saves a params_for_id or obs_data', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    getWorkflow.mockResolvedValueOnce({ loaded: true, workflow: { workflow_name: 'w' } })
    await wrapper.vm.wf.refresh()
    const fileImport = wrapper.findComponent({ name: 'FileImport' })
    const before = getWorkflow.mock.calls.length
    // a params file loaded from disk is not a save: nothing it names changed
    fileImport.vm.$emit('params-loaded', { params: [], filename: 'p.json' })
    await flushPromises()
    expect(getWorkflow.mock.calls.length).toBe(before)
    getWorkflow.mockResolvedValue({ loaded: true, workflow: { workflow_name: 'w' } })
    fileImport.vm.$emit('params-loaded', { params: [], filename: 'p.json', saved_path: '/w/p.json' })
    await flushPromises()
    expect(getWorkflow.mock.calls.length).toBe(before + 1)
    fileImport.vm.$emit('obs-data-loaded', { filename: 'o.json', saved_path: '/w/o.json' })
    await flushPromises()
    expect(getWorkflow.mock.calls.length).toBe(before + 2)
    getWorkflow.mockResolvedValue(null)
    wrapper.unmount()
  })

  it('re-reads the study workflow when the Workflow view is opened', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    const before = getWorkflow.mock.calls.length
    expect(wrapper.findComponent({ name: 'WorkflowView' }).exists()).toBe(false)
    await openView(wrapper)
    expect(getWorkflow.mock.calls.length).toBe(before + 1)
  })

  it('only offers a workflow without selections', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.findComponent({ name: 'FileImport' }).vm.$emit('model-loaded', {
      model_id: 'm2', calibration_workflow: { filename: 'w.json', path: '/w.json', select_steps: [] },
    })
    await flushPromises()
    expect(loadWorkflow).not.toHaveBeenCalled()
    expect((await openView(wrapper)).vm.$attrs.offered.path).toBe('/w.json')
  })

  it('gives a step the file the user picked, as text or as an obs_data document', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    const panel = await openView(wrapper)
    // a picked File, by what App reads of it (jsdom's File has no text())
    const file = (name, text) => ({ name, text: async () => text })
    panel.vm.$emit('pick-input', { stepId: 'left', role: 'params_for_id',
                                   file: file('p.csv', 'vessel_name,param_name\n') })
    await flushPromises()
    expect(saveWorkflowStepInput).toHaveBeenLastCalledWith('left', 'params_for_id', 'vessel_name,param_name\n')
    panel.vm.$emit('pick-input', { stepId: 'right', role: 'obs_data',
                                   file: file('o.json', '{"protocol_info": {}}') })
    await flushPromises()
    expect(saveWorkflowStepInput).toHaveBeenLastCalledWith('right', 'obs_data', { protocol_info: {} })
    saveWorkflowStepInput.mockClear()
    panel.vm.$emit('pick-input', { stepId: 'right', role: 'obs_data', file: file('bad.json', '{nope') })
    await flushPromises()
    expect(saveWorkflowStepInput).not.toHaveBeenCalled()
  })

  it("offers a step's own variables in its obs_data editor, never the open tab's", async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    const panel = await openView(wrapper)
    const editor = () => wrapper.findComponent({ name: 'EditObsDataDialog' })
    const edit = async (stepId) => {
      panel.vm.$emit('edit-input', { stepId, role: 'obs_data', preselect: [] })
      await flushPromises()
    }
    let answer
    getWorkflowStepVariables.mockReturnValueOnce(new Promise((resolve) => { answer = resolve }))
    await edit('left')
    // open at once, waiting for the step's names
    expect(editor().props('modelVariables')).toBeNull()
    const own = { params: ['Frog/K'], odes: [], algebraic: ['Frog/S_eq'], all_names: [] }
    answer(own)
    await flushPromises()
    expect(getWorkflowStepVariables).toHaveBeenLastCalledWith('left')
    expect(editor().props('modelVariables')).toEqual(own)

    // a step whose model cannot be built yet is still edited
    getWorkflowStepVariables.mockRejectedValueOnce(new Error('422'))
    await edit('right')
    expect(editor().props('modelVariables')).toEqual({})
  })

  it("opens a step's protocol on its unset parameters, and the step again once saved", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const wrapper = shallowMount(App)
    await flushPromises()
    getWorkflowStepInput.mockResolvedValueOnce({
      path: '/w/left_obs_data.json', content: '{"protocol_info": {"pre_times": [0]}}' })
    openWorkflowView.mockRejectedValueOnce(UNSET)
    ;(await openView(wrapper)).vm.$emit('select', 'left')
    await flushPromises()
    expect(getWorkflowStepInput).toHaveBeenCalledWith('left', 'obs_data')
    const editor = wrapper.findComponent({ name: 'EditObsDataDialog' })
    expect(editor.exists()).toBe(true)
    expect(editor.props('preselect')).toEqual(['C/x'])
    expect(editor.props('document')).toEqual({ protocol_info: { pre_times: [0] } })
    expect(wrapper.findComponent({ name: 'WorkflowView' }).vm.$attrs.unset).toEqual(
      { step_id: 'left', names: ['C/x'] })

    // Save writes the step's obs_data; once the editor closes, the step opens again
    const saved = await editor.props('save')({ protocol_info: { params_to_change: { 'C/x': [[1]] } } })
    expect(saveWorkflowStepInput).toHaveBeenCalledWith(
      'left', 'obs_data', { protocol_info: { params_to_change: { 'C/x': [[1]] } } })
    openWorkflowView.mockResolvedValueOnce(null)
    editor.vm.$emit('saved', saved)
    editor.vm.$emit('update:visible', false)
    await vi.advanceTimersByTimeAsync(5)
    await flushPromises()
    expect(wrapper.findComponent({ name: 'EditObsDataDialog' }).exists()).toBe(false)
    expect(openWorkflowView.mock.lastCall[0]).toBe('left')
    vi.useRealTimers()
  })
})

// A user_inputs.yaml's solver settings are adopted server-side -- from inside an
// .omex, a reopened run directory, or the Settings picker -- so the Settings
// dialog has to re-read them rather than keep showing (and later POSTing back)
// the ones it loaded at startup.
describe('solver settings adopted from a user_inputs.yaml', () => {
  const ADOPTED = {
    ca_dir: '',
    ca_exists: true,
    generated_model_format: 'cellml',
    solver: 'CVODE_myokit',
    solver_info: { MaximumStep: 0.0001, dt: 0.01 },
  }

  it('re-reads the config after a study is imported', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    getConfig.mockClear()
    getConfig.mockResolvedValueOnce(ADOPTED)

    await wrapper.vm.onModelLoaded({ model_id: 'm1', name: 'm', solver_settings: {} })
    await flushPromises()

    expect(getConfig).toHaveBeenCalledTimes(1)
    expect(wrapper.vm.solverInfo.MaximumStep).toBe(0.0001)
  })

  it('loads a picked user_inputs.yaml and shows what it adopted', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    uploadUserInputs.mockResolvedValueOnce({
      ...ADOPTED,
      solver_settings: { solver: 'CVODE_myokit', solver_info: { MaximumStep: 0.0001 }, dt: 0.01 },
      warnings: ['Ignored MaximumNumberOfSteps from u.yaml: CVODE_myokit does not use it.'],
    })
    const file = new File(['solver_info: {}'], 'u.yaml')
    const target = { files: [file], value: 'C:/fakepath/u.yaml' }

    await wrapper.vm.onUserInputsPicked({ target })
    await flushPromises()

    expect(uploadUserInputs).toHaveBeenCalledWith(file, expect.any(String))
    expect(target.value).toBe('') // the same file can be picked again
    expect(wrapper.vm.solverInfo.MaximumStep).toBe(0.0001)
    expect(wrapper.vm.userInputsMessage).toContain('CVODE_myokit')
    expect(wrapper.vm.userInputsWarnings.join(' ')).toContain('MaximumNumberOfSteps')
  })

  it('reports a file the server would not read', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    uploadUserInputs.mockRejectedValueOnce({ response: { data: { detail: 'u.yaml could not be read as YAML' } } })
    await wrapper.vm.onUserInputsPicked({ target: { files: [new File(['x'], 'u.yaml')], value: '' } })
    await flushPromises()
    expect(wrapper.vm.userInputsWarnings).toEqual(['u.yaml could not be read as YAML'])
  })
})

describe('the pipeline export', () => {
  // The bundle reproduces the study only if it runs on the same forward model: the
  // Emulator tab's state travels with the export.
  it('sends the emulator the analyses use and the panel settings', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.model.modelId.value = 'abc'
    wrapper.vm.emu.useEmulator.value = true
    wrapper.vm.emu.selectedDir.value = '/w/emulators/m_obs'
    wrapper.vm.emuSettings = { num_train_samples: 64, min_r2: 0.9 }
    exportPipeline.mockClear()
    await wrapper.vm.confirmExportPipeline()
    const payload = exportPipeline.mock.calls[0][0]
    expect(payload.use_emulator).toBe(true)
    expect(payload.emulator_dir).toBe('/w/emulators/m_obs')
    expect(payload.emulator).toEqual({ num_train_samples: 64, min_r2: 0.9 })
  })
})

describe('App.vue Identifiability tab', () => {
  it('sits before Sensitivity in the analysis menu', () => {
    const wrapper = shallowMount(App)
    const ids = wrapper
      .findAll('.left-tabs option')
      .map((b) => b.attributes('data-testid'))
    expect(ids).toContain('kind-ia')
    expect(ids.indexOf('kind-ia')).toBe(ids.indexOf('kind-sensitivity') - 1)
    expect(ids.indexOf('kind-ia')).toBeGreaterThan(ids.indexOf('kind-emulator'))
  })

  it('a reduction run says which workflow step it is, and the chart is read again after it', async () => {
    vi.useFakeTimers()
    try {
      getParamReductionStatus.mockResolvedValue({ state: 'done', lines: [], next_offset: 0,
        reduction: { selected: [{ parameter: 'm/alpha' }], report_dir: '/r' } })
      const wrapper = shallowMount(App)
      await flushPromises()
      startParamReduction.mockClear()
      const before = getWorkflow.mock.calls.length
      await wrapper.find('[data-testid="tab-kind-select"]').setValue('ia')
      wrapper.findComponent({ name: 'IAPanel' }).vm.$emit('run-reduction', { source: 'existing',
        param_reduction_options: { method: 'pca', sensitivity_dir: '/sa' } })
      await flushPromises()
      const settings = startParamReduction.mock.calls[0][1]
      expect(settings.workflow_target).toEqual(expect.objectContaining({ mode: 'default' }))
      for (let i = 0; i < 5; i += 1) {
        await vi.advanceTimersByTimeAsync(1000)
        await flushPromises()
      }
      expect(getWorkflow.mock.calls.length).toBeGreaterThan(before)
    } finally {
      getParamReductionStatus.mockResolvedValue({ state: 'error', lines: [], error: '' })
      vi.useRealTimers()
    }
  })

  it('a finished reduction opens the Analysis tab on its section, where its results are', async () => {
    vi.useFakeTimers()
    try {
      getParamReductionStatus.mockResolvedValue({ state: 'done', lines: [], next_offset: 0,
        reduction: { selected: [{ parameter: 'm/alpha' }], report_dir: '/r' } })
      const wrapper = shallowMount(App)
      await flushPromises()
      await wrapper.find('[data-testid="tab-kind-select"]').setValue('ia')
      wrapper.findComponent({ name: 'IAPanel' }).vm.$emit('run-reduction', { source: 'existing',
        param_reduction_options: { method: 'pca', sensitivity_dir: '/sa' } })
      for (let i = 0; i < 10; i += 1) {
        await vi.advanceTimersByTimeAsync(1000)
        await flushPromises()
      }
      expect(wrapper.find('[data-testid="tab-analysis"]').classes()).toContain('active')
      expect(wrapper.findComponent({ name: 'AnalysisPanel' }).props('focus')).toBe('reduction')
    } finally {
      getParamReductionStatus.mockResolvedValue({ state: 'error', lines: [], error: '' })
      vi.useRealTimers()
    }
  })

  it('"Calibrate these" adopts the reduced params_for_id and opens Calibration', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    // the results, with Calibrate these, are in the Analysis tab
    wrapper.findComponent({ name: 'AnalysisPanel' }).vm.$emit('adopt-reduction', '/out/sa/param_reduction')
    await flushPromises()

    expect(adoptReducedParams).toHaveBeenCalledWith(null, '/out/sa/param_reduction')
    expect(wrapper.vm.leftTab).toBe('calibration')
    expect(wrapper.find('[data-testid="tab-kind"]').classes()).toContain('active')
    expect(wrapper.findComponent({ name: 'FileImport' }).props('loadedFilename')).toBe(
      'reduced_params_for_id.json',
    )
  })
})

describe('clicking a plotted point sets the parameters (#272)', () => {
  it('puts the point on the sliders, a group on its one slider, and says what it did', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.paramsForId.importParams([
      { qname: 'a/p', min: 0, max: 10, initial_value: 1 },
      { qname: 'a/k', qnames: ['a/k', 'b/k'], min: 0, max: 1, initial_value: 0.5 },
    ])
    wrapper.findComponent({ name: 'ProgressPanel' }).vm.$emit('set-params', {
      labels: ['a p', 'a/k+b/k', 'c/z'],
      values: [4, 0.2, 9],
      source: 'generation 3',
    })
    await nextTick()

    expect(wrapper.vm.sliders.sliders['a/p'].value).toBe(4)
    expect(wrapper.vm.sliders.sliders['a/k'].value).toBe(0.2)
    // no stray slider for a group member, nor for a parameter without one
    expect(wrapper.vm.sliders.sliders['b/k']).toBeUndefined()
    expect(wrapper.vm.sliders.sliders['c/z']).toBeUndefined()
    // (shallowMount stubs the Message, so its text is read from the state it shows)
    expect(wrapper.find('[data-testid="point-notice"]').exists()).toBe(true)
    expect(wrapper.vm.pointNotice).toEqual({
      text: 'Parameters set to generation 3 (2 values).',
      unmatched: ['c/z'],
    })
  })
})

describe('App.vue: the workflow, the level above each step (#467)', () => {
  const DESCRIBED = {
    loaded: true, path: '/p/w.json',
    workflow: { workflow_name: 'w', target: { cellml_model_path: 'm.cellml' },
                steps: [{ id: 'calib-1' }, { id: 'sobol-1', kind: 'sensitivity' }] },
  }
  const bar = (wrapper) => wrapper.findComponent({ name: 'WorkflowBar' })
  const view = (wrapper) => wrapper.findComponent({ name: 'WorkflowView' })
  const miniMap = (wrapper) => wrapper.findComponent({ name: 'WorkflowMiniMap' })
  const centre = (wrapper) => wrapper.find('.col-center')

  // a workflow loaded, which shows its chart
  async function atChart() {
    // mounting follows the working dir after 400 ms, and its answer (no workflow) would
    // replace the one set here on a slow machine: let it answer first
    vi.useFakeTimers()
    const wrapper = shallowMount(App)
    vi.runOnlyPendingTimers()
    vi.useRealTimers()
    await flushPromises()
    expect(followWorkingDir).toHaveBeenCalled()
    wrapper.vm.wf.described.value = DESCRIBED
    await flushPromises()
    // a workflow loaded opens nothing by itself: the user goes in, as with the bar's entry
    wrapper.vm.workflowOpen = true
    await flushPromises()
    return wrapper
  }

  async function intoStep(wrapper, id = 'calib-1') {
    view(wrapper).vm.$emit('open-step', id)
    await flushPromises()
  }

  beforeEach(() => vi.clearAllMocks())

  it('the chart has the centre column, with no step tabs and no mini map', async () => {
    const wrapper = await atChart()
    expect(view(wrapper).exists()).toBe(true)
    expect(centre(wrapper).classes()).toContain('wf-open')
    expect(miniMap(wrapper).exists()).toBe(false)
    expect(bar(wrapper).props('step')).toBe(null)
  })

  it("opening a step shows the breadcrumb, the mini map and that step's tabs", async () => {
    const { openWorkflowView } = await import('./lib/api')
    const wrapper = await atChart()
    await intoStep(wrapper)
    // the step loads as the study, as a click in the workflow loads it
    expect(openWorkflowView).toHaveBeenCalledWith('calib-1', expect.anything(), {})
    expect(bar(wrapper).props('step')).toBe('calib-1')
    expect(bar(wrapper).props('level')).toBe('step')
    expect(miniMap(wrapper).exists()).toBe(true)
    expect(miniMap(wrapper).props('current')).toBe('calib-1')
    expect(miniMap(wrapper).props('steps').map((s) => s.id)).toEqual(['calib-1', 'sobol-1'])
    expect(view(wrapper).exists()).toBe(false)
    expect(centre(wrapper).classes()).not.toContain('wf-open')
    expect(wrapper.find('[data-testid="tab-plots"]').classes()).toContain('active')
  })

  it('a tab clicked inside a step stays inside the step', async () => {
    const wrapper = await atChart()
    await intoStep(wrapper)
    await wrapper.find('[data-testid="tab-analysis"]').trigger('click')
    expect(wrapper.find('[data-testid="tab-analysis"]').classes()).toContain('active')
    expect(bar(wrapper).props('step')).toBe('calib-1')
    expect(miniMap(wrapper).exists()).toBe(true)
    expect(wrapper.vm.workflowOpen).toBe(true)
  })

  it('back returns to the chart', async () => {
    const wrapper = await atChart()
    await intoStep(wrapper)
    bar(wrapper).vm.$emit('back')
    await flushPromises()
    expect(view(wrapper).exists()).toBe(true)
    expect(miniMap(wrapper).exists()).toBe(false)
    expect(bar(wrapper).props('step')).toBe(null)
    expect(bar(wrapper).props('level')).toBe('chart')
  })

  it('a loaded workflow is always shown: only the chart or a step', async () => {
    const wrapper = await atChart()
    expect(bar(wrapper).props('loaded')).toBe(true)
    // the root crumb at the chart is plain text; the entry's event does nothing
    bar(wrapper).vm.$emit('enter')
    await flushPromises()
    expect(bar(wrapper).props('level')).toBe('chart')
    expect(view(wrapper).exists()).toBe(true)
    wrapper.vm.workflowOpen = false
    await flushPromises()
    expect(view(wrapper).exists()).toBe(true)
    // inside a step, the tabs stay in it
    await intoStep(wrapper)
    for (const tab of ['plots', 'progress', 'analysis']) {
      await wrapper.find(`[data-testid="tab-${tab}"]`).trigger('click')
      expect(bar(wrapper).props('level')).toBe('step')
    }
  })

  describe("the bar's Step view, at the chart", () => {
    const stepView = async (wrapper) => {
      bar(wrapper).vm.$emit('step-view')
      await flushPromises()
    }

    it('with no step picked or open, goes into the first step: its mini map and tabs', async () => {
      const { openWorkflowView } = await import('./lib/api')
      const wrapper = await atChart()
      await stepView(wrapper)
      expect(openWorkflowView).toHaveBeenCalledWith('calib-1', expect.anything(), {})
      expect(bar(wrapper).props('level')).toBe('step')
      expect(bar(wrapper).props('step')).toBe('calib-1')
      expect(miniMap(wrapper).exists()).toBe(true)
      expect(view(wrapper).exists()).toBe(false)
      // the workflow stays loaded: Step view closes nothing
      expect(wrapper.vm.wf.loaded.value).toBe(true)
    })

    it('goes back into the step last open', async () => {
      const wrapper = await atChart()
      await intoStep(wrapper, 'sobol-1')
      bar(wrapper).vm.$emit('back')
      await flushPromises()
      await stepView(wrapper)
      expect(bar(wrapper).props('step')).toBe('sobol-1')
    })

    it('goes into the box last clicked on the chart', async () => {
      const wrapper = await atChart()
      await intoStep(wrapper, 'calib-1')
      bar(wrapper).vm.$emit('back')
      await flushPromises()
      view(wrapper).vm.$emit('pick', 'sobol-1')
      await flushPromises()
      await stepView(wrapper)
      expect(bar(wrapper).props('step')).toBe('sobol-1')
    })

    it('with a workflow of no steps, goes back to the study, the workflow still loaded', async () => {
      const wrapper = shallowMount(App)
      await flushPromises()
      wrapper.vm.wf.described.value = { ...DESCRIBED, workflow: { ...DESCRIBED.workflow, steps: [] } }
      await flushPromises()
      wrapper.vm.workflowOpen = true
      await flushPromises()
      await stepView(wrapper)
      expect(bar(wrapper).props('level')).toBe(null)
      expect(wrapper.vm.wf.loaded.value).toBe(true)
    })
  })

  it("a workflow a tab's run loads leaves the study in front; the bar's entry opens it", async () => {
    // Finbar teaches from the tabs: their runs make and reload the study workflow, and
    // someone working there need never be taken to it
    const wrapper = shallowMount(App)
    await flushPromises()
    wrapper.vm.wf.described.value = DESCRIBED
    await flushPromises()
    expect(bar(wrapper).props('level')).toBe(null)
    expect(view(wrapper).exists()).toBe(false)
    bar(wrapper).vm.$emit('enter')
    await flushPromises()
    expect(bar(wrapper).props('level')).toBe('chart')
    expect(view(wrapper).exists()).toBe(true)
  })

  it('with none loaded, the entry opens the chart, and Step view leaves it for the study', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    bar(wrapper).vm.$emit('enter')
    await flushPromises()
    expect(bar(wrapper).props('level')).toBe('chart')
    expect(bar(wrapper).props('loaded')).toBe(false)
    expect(view(wrapper).exists()).toBe(true)
    bar(wrapper).vm.$emit('step-view')
    await flushPromises()
    expect(bar(wrapper).props('level')).toBe(null)
    expect(view(wrapper).exists()).toBe(false)
  })

  it('a dot of the mini map moves to that step', async () => {
    const { openWorkflowView } = await import('./lib/api')
    const wrapper = await atChart()
    await intoStep(wrapper)
    openWorkflowView.mockClear()
    miniMap(wrapper).vm.$emit('open', 'sobol-1')
    await flushPromises()
    expect(openWorkflowView).toHaveBeenCalledWith('sobol-1', expect.anything(), {})
    expect(bar(wrapper).props('step')).toBe('sobol-1')
    expect(miniMap(wrapper).props('current')).toBe('sobol-1')
  })

  it("Details, inside a step, shows the step's details on the chart", async () => {
    const wrapper = await atChart()
    await intoStep(wrapper)
    bar(wrapper).vm.$emit('details')
    await flushPromises()
    expect(view(wrapper).exists()).toBe(true)
    expect(view(wrapper).props('inspect')).toBe('calib-1')
  })

  it('a step deleted while inside it goes back to the chart', async () => {
    const wrapper = await atChart()
    await intoStep(wrapper)
    wrapper.vm.wf.described.value = { ...DESCRIBED,
      workflow: { ...DESCRIBED.workflow, steps: [{ id: 'sobol-1', kind: 'sensitivity' }] } }
    await flushPromises()
    expect(view(wrapper).exists()).toBe(true)
  })
})

describe('App.vue: a step opened to look at it (#467, user testing)', () => {
  const MODEL = 'opened-step-model'
  const DESCRIBED = {
    loaded: true, path: '/p/w.json',
    workflow: { workflow_name: 'w', target: { cellml_model_path: 'm.cellml' },
                steps: [{ id: 'calib-1', settings: { optimiser_options: { num_calls_to_function: 112 } } },
                        { id: 'calib-2' }] },
    // calib-1 has run; calib-2 has not
    status: { steps: { 'calib-1': { status: 'done', best_cost: 0.1 } } },
  }
  const study = (id) => ({
    model_id: MODEL, model_filename: 'm.cellml',
    obs_data: { filename: 'o.json', protocol_info: { pre_times: [0], sim_times: [[5]] },
                data_items: [] },
    params_for_id: { filename: 'p.json',
                     params: [{ qname: 'm/a', min: 0, max: 2, initial_value: 1 }] },
    workflow_view: { view: id },
  })
  const settle = () => new Promise((resolve) => setTimeout(resolve, 400))
  const runsOfStep = () => runProtocol.mock.calls.filter((c) => c[0] === MODEL)
  const view = (wrapper) => wrapper.findComponent({ name: 'WorkflowView' })
  const miniMap = (wrapper) => wrapper.findComponent({ name: 'WorkflowMiniMap' })

  async function atChart(options = {}) {
    const wrapper = shallowMount(App, options)
    await flushPromises()
    wrapper.vm.wf.described.value = DESCRIBED
    await flushPromises()
    // a workflow loaded opens nothing by itself: the user goes in, as with the bar's entry
    wrapper.vm.workflowOpen = true
    await flushPromises()
    return wrapper
  }

  beforeEach(() => {
    vi.clearAllMocks()
    openWorkflowView.mockImplementation((id) => Promise.resolve(study(id)))
    runProtocol.mockResolvedValue({ experiments: [] })
  })
  afterEach(() => {
    openWorkflowView.mockReset().mockResolvedValue(null)
  })

  // #831: a step never run showed the calibration of the step opened before it
  describe("a step's tab shows only its own calibration", () => {
    const ran = { found: ['calibration'], missing: [],
      calibration: { best: { params: { 'm/a': 1.2 }, cost: 1.371 } },
      progress: { cost_history: [[2.0], [1.371]] } }
    const opens = (id) => (id === 'calib-1'
      ? { ...study(id), workflow_view: { view: id, param_id_output_dir: '/run/calib-1' } }
      : study(id))
    async function open(wrapper, id) {
      if (id === 'calib-1') loadWorkingDir.mockResolvedValueOnce(ran)
      await wrapper.vm.onSelectWorkflowTab(id)
      await flushPromises()
    }

    it('a step never run shows no cost, best fit or progress; the step that ran keeps its own',
      async () => {
        openWorkflowView.mockImplementation((id) => Promise.resolve(opens(id)))
        const wrapper = await atChart()
        await open(wrapper, 'calib-1')
        expect(wrapper.vm.calib.cost.value).toBe(1.371)
        await open(wrapper, 'calib-2')
        expect(wrapper.vm.calib.cost.value).toBeNull()
        expect(wrapper.vm.calib.bestParams.value).toBeNull()
        expect(wrapper.vm.calib.costHistory.value).toEqual([])
        expect(wrapper.vm.calib.state.value).toBe('idle')
        await open(wrapper, 'calib-1')
        expect(wrapper.vm.calib.cost.value).toBe(1.371)
        expect(wrapper.vm.calib.bestParams.value).toEqual({ 'm/a': 1.2 })
      })

    it("a calibration running from the panel keeps its result when a step's tab opens",
      async () => {
        const wrapper = await atChart()
        wrapper.vm.calib.state.value = 'running'
        wrapper.vm.calib.cost.value = 5
        await open(wrapper, 'calib-2')
        expect(wrapper.vm.calib.cost.value).toBe(5)
        wrapper.vm.calib.state.value = 'idle'
      })

    it("a step's cancelled or failed workflow run keeps its curves on its own tab and parts only",
      async () => {
        const wrapper = await atChart()
        const curves = { step: 'calib-1', cost_history: [[3.0], [2.5]] }
        wrapper.vm.wf.stepProgress.value = curves
        wrapper.vm.calib.applyProgress(curves)
        await open(wrapper, 'calib-2')
        expect(wrapper.vm.calib.costHistory.value).toEqual([])
        await wrapper.vm.onSelectWorkflowTab('calib-1')
        await flushPromises()
        expect(wrapper.vm.calib.costHistory.value).toEqual([[3.0], [2.5]])
        await open(wrapper, 'calib-1x')
        expect(wrapper.vm.calib.costHistory.value).toEqual([])
        await open(wrapper, 'calib-1/part-a')
        expect(wrapper.vm.calib.costHistory.value).toEqual([[3.0], [2.5]])
        wrapper.vm.wf.stepProgress.value = null
      })

    /** A panel's calibration saved as `step` of `workflow`, its status read once as `status`. */
    async function runFromPanel(wrapper, status, step = 'calib-2', workflow = '/p/w.json') {
      const api = await import('./lib/api')
      api.getCalibrationStatus.mockReset().mockResolvedValue({ state: 'running', log: '' })
        .mockResolvedValueOnce({ study_step: { step, workflow, step_dir: `/run/${step}` }, ...status })
      api.getCalibrationProgress.mockResolvedValueOnce({ cost_history: [[4.0]] })
      await wrapper.vm.calib.start('m', {})
      await flushPromises()
    }
    const stopped = { state: 'cancelled', lines: ['generation 1'], cost: 4 }

    it("a stopped panel calibration saved as a step comes back on that step's tab", async () => {
      openWorkflowView.mockImplementation((id) => Promise.resolve(opens(id)))
      const wrapper = await atChart()
      const c = wrapper.vm.calib
      await runFromPanel(wrapper, stopped)
      await open(wrapper, 'calib-2')
      expect([c.shownState.value, c.cost.value, c.lines.value, c.costHistory.value])
        .toEqual(['cancelled', 4, ['generation 1'], [[4.0]]])
      await open(wrapper, 'calib-1')
      expect([c.shownState.value, c.cost.value, c.lines.value])
        .toEqual(['idle', 1.371, []])
      await open(wrapper, 'calib-2')
      expect([c.shownState.value, c.cost.value, c.lines.value, c.costHistory.value])
        .toEqual(['cancelled', 4, ['generation 1'], [[4.0]]])
    })

    it("a panel calibration running as a step shows only on its tab, and its end changes no other",
      async () => {
        const api = await import('./lib/api')
        const wrapper = await atChart()
        const c = wrapper.vm.calib
        const panel = () => wrapper.findComponent({ name: 'CalibrationPanel' })
        await runFromPanel(wrapper, { state: 'running', lines: ['generation 1'] })
        await open(wrapper, 'calib-3')
        expect([c.shownState.value, c.lines.value, c.costHistory.value]).toEqual(['idle', [], []])
        expect(panel().props('runningElsewhere')).toBe('calib-2')
        api.getCalibrationStatus.mockResolvedValue({
          state: 'done', best_params: { 'm/a': 9 }, cost: 2 })
        await new Promise((r) => setTimeout(r, 1100)) // the next poll: the run ends
        await flushPromises()
        expect(c.state.value).toBe('done')
        expect([c.shownState.value, c.cost.value, c.bestParams.value, wrapper.vm.hasBestFit])
          .toEqual(['idle', null, null, false])
        expect(wrapper.vm.sliders.paramDict.value['m/a']).not.toBe(9)
        expect(panel().props('runningElsewhere')).toBeNull()
        await open(wrapper, 'calib-2')
        expect([c.shownState.value, c.cost.value, c.bestParams.value])
          .toEqual(['done', 2, { 'm/a': 9 }])
        api.getCalibrationStatus.mockResolvedValue({ state: 'running', log: '' })
      })

    // review-gui at 16e0db2f: the newest run of a step is the one shown
    describe('a workflow run of the step a panel calibration is saved as', () => {
      afterEach(settle)
      const ended = { state: 'done', lines: ['generation 1'], cost: 4, best_params: { 'm/a': 3 } }
      /** The workflow run ending with `states`; calib-1's tab, reopened, reads `ran`. */
      async function runEnds(wrapper, states) {
        const { getWorkflowStatus } = await import('./lib/api')
        loadWorkingDir.mockResolvedValueOnce(ran)
        getWorkflowStatus.mockResolvedValueOnce({ state: 'done', lines: [], next_offset: 0,
          step_states: states })
        await wrapper.vm.wf.run({ only: 'calib-1' })
        await flushPromises()
      }

      it('Run only that step shows the new run live, then its cost and best fit', async () => {
        openWorkflowView.mockImplementation((id) => Promise.resolve(opens(id)))
        const wrapper = await atChart()
        const c = wrapper.vm.calib
        await runFromPanel(wrapper, ended, 'calib-1')
        await open(wrapper, 'calib-1')
        expect([c.shownState.value, c.cost.value]).toEqual(['done', 4])
        wrapper.vm.wf.jobStates.value = { 'calib-1': 'running' }
        wrapper.vm.wf.stepProgress.value = { step: 'calib-1', cost_history: [[9.0], [8.0]] }
        await flushPromises()
        expect([c.shownState.value, c.cost.value, c.costHistory.value])
          .toEqual(['idle', null, [[9.0], [8.0]]])
        wrapper.vm.wf.stepProgress.value = null
        await runEnds(wrapper, { 'calib-1': 'done' })
        expect([c.cost.value, c.bestParams.value]).toEqual([1.371, { 'm/a': 1.2 }])
      })

      it('Run all, which reaches that step, shows its new results', async () => {
        openWorkflowView.mockImplementation((id) => Promise.resolve(opens(id)))
        const wrapper = await atChart()
        const c = wrapper.vm.calib
        await runFromPanel(wrapper, ended, 'calib-1')
        await open(wrapper, 'calib-1')
        await runEnds(wrapper, { 'calib-1': 'done', 'calib-2': 'done' })
        expect([c.cost.value, c.bestParams.value]).toEqual([1.371, { 'm/a': 1.2 }])
      })

      it("a run of another step only keeps the panel run on its step's tab", async () => {
        openWorkflowView.mockImplementation((id) => Promise.resolve(opens(id)))
        const wrapper = await atChart()
        const c = wrapper.vm.calib
        await runFromPanel(wrapper, ended, 'calib-1')
        await open(wrapper, 'calib-1')
        await runEnds(wrapper, { 'calib-1': 'reused', 'calib-2': 'done' })
        expect([c.shownState.value, c.cost.value, c.bestParams.value])
          .toEqual(['done', 4, { 'm/a': 3 }])
      })
    })

    it('a panel calibration saved as a step shows on that step through another spelling of its workflow',
      async () => {
        openWorkflowView.mockImplementation((id) => Promise.resolve(opens(id)))
        const wrapper = await atChart()
        const c = wrapper.vm.calib
        await runFromPanel(wrapper, { ...stopped, study_step: { step: 'calib-2',
          workflow: '/link/w.json', real_workflow: '/p/w.json', step_dir: '/run/calib-2' } })
        wrapper.vm.wf.described.value = { ...DESCRIBED, path: '/other-link/w.json', real_path: '/p/w.json' }
        await open(wrapper, 'calib-2')
        expect([c.shownState.value, c.cost.value]).toEqual(['cancelled', 4])
      })

    it('a panel calibration saved as a step shows under no tab of another workflow', async () => {
      const wrapper = await atChart()
      const c = wrapper.vm.calib
      await runFromPanel(wrapper, stopped)
      wrapper.vm.wf.described.value = { ...DESCRIBED, path: '/q/other.json' }
      wrapper.vm.wf.selected.value = null
      await flushPromises()
      expect([c.shownState.value, c.cost.value]).toEqual(['idle', null])
    })

    it('a panel calibration saved as a step shows nowhere in another workflow', async () => {
      const wrapper = await atChart()
      const c = wrapper.vm.calib
      await runFromPanel(wrapper, stopped)
      wrapper.vm.wf.described.value = { ...DESCRIBED, path: '/q/other.json' }
      await open(wrapper, 'calib-2')
      expect([c.shownState.value, c.cost.value, c.lines.value]).toEqual(['idle', null, []])
    })
  })

  // #836, #739: a step never run, or failed, showed the sensitivity or UQ results of another step
  describe("a step's tab shows only its own sensitivity and UQ results", () => {
    const sobol = { indices: { S1: [[0.4]] }, param_names: ['m/a'], output_names: ['y'] }
    const posterior = { method: 'mcmc', params: [{ qname: 'm/a', q50: 1.1 }],
      posterior_predictive: { bands: [] } }
    const outputs = { 'sobol-1': { sensitivity: { sobol }, run_dir: '/run/sobol-1' },
      'uq-1': { uq: posterior } }
    const opens = (id) => (outputs[id]
      ? { ...study(id), workflow_view: { view: id, step_outputs: outputs[id] } }
      : study(id))
    async function open(wrapper, id) {
      await wrapper.vm.onSelectWorkflowTab(id)
      await flushPromises()
    }
    afterEach(() => {
      openWorkflowView.mockReset().mockResolvedValue(null)
    })

    it('a step never run shows no sensitivity results; the step that ran shows its own again',
      async () => {
        openWorkflowView.mockImplementation((id) => Promise.resolve(opens(id)))
        const wrapper = await atChart()
        const { sa } = wrapper.vm
        await open(wrapper, 'sobol-1')
        expect(sa.results.value).toHaveLength(1)
        expect(sa.indices.value).toEqual({ S1: [[0.4]] })
        await open(wrapper, 'kir')
        expect(sa.results.value).toEqual([])
        expect(sa.indices.value).toBeNull()
        await open(wrapper, 'sobol-1')
        expect(sa.indices.value).toEqual({ S1: [[0.4]] })
      })

    it("a failed uq step shows no posterior or predictive check of the uq step opened before it",
      async () => {
        openWorkflowView.mockImplementation((id) => Promise.resolve(opens(id)))
        const wrapper = await atChart()
        const { uq } = wrapper.vm
        await open(wrapper, 'uq-1')
        expect(uq.params.value).toHaveLength(1)
        expect(uq.posteriorPredictive.value).toEqual({ bands: [] })
        await open(wrapper, 'uq-2')
        expect(uq.params.value).toEqual([])
        expect(uq.posteriorPredictive.value).toBeNull()
        expect(uq.method.value).toBeNull()
      })

    /** A sensitivity and a UQ run from the panels, saved as sobol-2 and uq-3 of /p/w.json. */
    async function runBothFromPanels(wrapper, state = 'done') {
      const api = await import('./lib/api')
      const saved = (step) => ({ study_step: { step, workflow: '/p/w.json' }, lines: [step] })
      api.getSensitivityStatus.mockReset().mockResolvedValue({ state: 'running', log: '' })
        .mockResolvedValueOnce({ ...saved('sobol-2'), state, ...sobol })
      api.getUQStatus.mockReset().mockResolvedValue({ state: 'running', log: '' })
        .mockResolvedValueOnce({ ...saved('uq-3'), state, ...posterior })
      await wrapper.vm.sa.start('m', { method: 'sobol' })
      await wrapper.vm.uq.start('m', {})
      await flushPromises()
    }
    async function stopBoth(wrapper) {
      const api = await import('./lib/api')
      api.getUQStatus.mockResolvedValue({ state: 'cancelled', params: posterior.params })
      if (wrapper.vm.sa.running.value) await wrapper.vm.sa.cancel()
      if (wrapper.vm.uq.running.value) await wrapper.vm.uq.cancel()
    }

    it("a panel run saved as a step keeps its results on that step's tab only", async () => {
      openWorkflowView.mockImplementation((id) => Promise.resolve(opens(id)))
      const wrapper = await atChart()
      const { sa, uq } = wrapper.vm
      await runBothFromPanels(wrapper)
      await open(wrapper, 'sobol-2')
      expect([sa.shownState.value, sa.indices.value, sa.lines.value])
        .toEqual(['done', sobol.indices, ['sobol-2']])
      expect([uq.shownState.value, uq.params.value]).toEqual(['idle', []])
      await open(wrapper, 'uq-3')
      expect([uq.shownState.value, uq.params.value]).toEqual(['done', posterior.params])
      expect([sa.shownState.value, sa.results.value]).toEqual(['idle', []])
      // another step's own results, read from disk, are its own; the panel runs come back after
      await open(wrapper, 'uq-1')
      expect(uq.params.value).toEqual(posterior.params)
      expect(uq.shownState.value).toBe('idle')
      await open(wrapper, 'kir')
      expect([sa.indices.value, uq.params.value]).toEqual([null, []])
      await open(wrapper, 'sobol-2')
      expect(sa.indices.value).toEqual(sobol.indices)
    })

    it("a panel run going elsewhere says so in its panel, with Cancel, and its tab shows it",
      async () => {
        openWorkflowView.mockImplementation((id) => Promise.resolve(study(id)))
        const wrapper = await atChart()
        const { sa, uq } = wrapper.vm
        await runBothFromPanels(wrapper, 'running')
        await open(wrapper, 'kir')
        expect([sa.running.value, sa.shownState.value, sa.lines.value]).toEqual([true, 'idle', []])
        expect([uq.running.value, uq.shownState.value]).toEqual([true, 'idle'])
        expect(wrapper.vm.saRunningElsewhere).toBe('sobol-2')
        expect(wrapper.vm.uqRunningElsewhere).toBe('uq-3')
        await open(wrapper, 'sobol-2')
        expect([sa.shownState.value, sa.lines.value]).toEqual(['running', ['sobol-2']])
        expect(wrapper.vm.saRunningElsewhere).toBeNull()
        await stopBoth(wrapper)
      })

    it('a workflow run that reaches the step a panel sensitivity or UQ run is saved as replaces it',
      async () => {
        openWorkflowView.mockImplementation((id) => Promise.resolve(opens(id)))
        const wrapper = await atChart()
        const { sa, uq } = wrapper.vm
        await runBothFromPanels(wrapper)
        await open(wrapper, 'sobol-2')
        wrapper.vm.wf.jobStates.value = { 'sobol-2': 'reused', 'uq-3/a': 'running' }
        await flushPromises()
        expect([sa.studyStep.value?.step, sa.shownState.value, sa.indices.value])
          .toEqual(['sobol-2', 'done', sobol.indices])
        expect([uq.studyStep.value, uq.shownState.value, uq.params.value]).toEqual([null, 'idle', []])
        wrapper.vm.wf.jobStates.value = { 'sobol-2': 'running' }
        await flushPromises()
        expect([sa.studyStep.value, sa.shownState.value, sa.indices.value]).toEqual([null, 'idle', null])
      })

    it('a workflow run of its step leaves a panel run still going', async () => {
      openWorkflowView.mockImplementation((id) => Promise.resolve(study(id)))
      const wrapper = await atChart()
      const { sa, uq } = wrapper.vm
      await runBothFromPanels(wrapper, 'running')
      await open(wrapper, 'kir')
      wrapper.vm.wf.jobStates.value = { 'sobol-2': 'running', 'uq-3': 'running' }
      await flushPromises()
      expect([wrapper.vm.saRunningElsewhere, wrapper.vm.uqRunningElsewhere]).toEqual(['sobol-2', 'uq-3'])
      await stopBoth(wrapper)
    })

    it('a panel run saved as no step shows on every tab, and one still going stays', async () => {
      openWorkflowView.mockImplementation((id) => Promise.resolve(study(id)))
      const wrapper = await atChart()
      const { sa, uq } = wrapper.vm
      const api = await import('./lib/api')
      api.getSensitivityStatus.mockReset().mockResolvedValue({ state: 'running', lines: ['go'] })
      api.getUQStatus.mockReset().mockResolvedValue({ state: 'running', lines: ['go'] })
      await sa.start('m', { method: 'sobol' })
      await uq.start('m', {})
      await flushPromises()
      await open(wrapper, 'kir')
      expect([sa.shownState.value, uq.shownState.value]).toEqual(['running', 'running'])
      expect(wrapper.vm.saRunningElsewhere).toBeNull()
      await stopBoth(wrapper)
    })
  })

  // #598: what the open tab is waiting for is read again once a run has finished steps
  describe('a workflow run that finishes steps', () => {
    afterEach(settle) // the live run each study schedules, which would land in the next test
    const waiting = (id, names) => ({
      ...study(id), workflow_view: { view: id, waiting_for: names } })
    /** The chart on the target's tab, opened before its step ran; `run()` then runs it. */
    async function waitingTarget() {
      const { getWorkflowStatus } = await import('./lib/api')
      const wrapper = await atChart()
      openWorkflowView.mockResolvedValueOnce(waiting('target', ['calib-1']))
      await wrapper.vm.onSelectWorkflowTab('target')
      await flushPromises()
      expect(wrapper.vm.wf.view.value.waiting_for).toEqual(['calib-1'])
      openWorkflowView.mockClear()
      openWorkflowView.mockResolvedValue(waiting('target', []))
      const run = async (step = 'done') => {
        getWorkflowStatus.mockResolvedValueOnce({ state: step === 'done' ? 'done' : 'error',
          lines: [], next_offset: 0, step_states: { 'calib-1': step } })
        await wrapper.vm.wf.run()
        await flushPromises()
      }
      return { wrapper, run }
    }

    it('opens the open tab again, so it no longer says a step is not yet calibrated', async () => {
      const { wrapper, run } = await waitingTarget()
      await run()
      expect(openWorkflowView).toHaveBeenCalledTimes(1)
      expect(openWorkflowView).toHaveBeenCalledWith('target', expect.anything(), {})
      expect(wrapper.vm.wf.view.value.waiting_for).toEqual([])
    })

    it('leaves the tab when no step finished', async () => {
      const { run } = await waitingTarget()
      await run('error')
      expect(openWorkflowView).not.toHaveBeenCalled()
    })

    it('leaves a study whose sliders the user has moved', async () => {
      const { wrapper, run } = await waitingTarget()
      wrapper.vm.sliders.setValue('m/a', 1.5)
      await run()
      expect(openWorkflowView).not.toHaveBeenCalled()
    })

    it('leaves a study whose sliders were moved while the tab was still opening', async () => {
      const { wrapper, run } = await waitingTarget()
      let resultsRead
      loadWorkingDir.mockReturnValueOnce(new Promise((resolve) => { resultsRead = resolve }))
      openWorkflowView.mockResolvedValueOnce({
        ...study('target'), workflow_view: { view: 'target', param_id_output_dir: '/run' } })
      const opening = wrapper.vm.onSelectWorkflowTab('target')
      await flushPromises()
      wrapper.vm.sliders.setValue('m/a', 1.5)
      resultsRead({ found: [], missing: [] })
      await opening
      openWorkflowView.mockClear()
      await run()
      expect(openWorkflowView).not.toHaveBeenCalled()
      expect(wrapper.vm.sliders.paramDict.value['m/a']).toBe(1.5)
    })

    it('inside a step, waits for the return to the chart', async () => {
      const { wrapper, run } = await waitingTarget()
      wrapper.vm.workflowLevel = 'step'
      await run()
      expect(openWorkflowView).not.toHaveBeenCalled()
      wrapper.vm.workflowLevel = 'chart'
      await flushPromises()
      expect(openWorkflowView).toHaveBeenCalledTimes(1)
    })

    // #789: Run only from a step's own tab shows its new result there
    it('inside the step the run finished, opens it again at once', async () => {
      const { getWorkflowStatus } = await import('./lib/api')
      const wrapper = await atChart()
      const outputs = (label) => ({ ...study('calib-1'), workflow_view: { view: 'calib-1',
        step_outputs: { found: [], missing: [], sensitivity: { local: {
          indices: [[label]], param_names: ['m/a'], output_names: ['y'] } } } } })
      openWorkflowView.mockResolvedValueOnce(outputs('before'))
      await wrapper.vm.onSelectWorkflowTab('calib-1')
      await flushPromises()
      wrapper.vm.workflowLevel = 'step'
      openWorkflowView.mockClear()
      openWorkflowView.mockResolvedValue(outputs('after'))
      getWorkflowStatus.mockResolvedValueOnce({ state: 'done', lines: [], next_offset: 0,
        step_states: { 'calib-1': 'done' } })
      await wrapper.vm.wf.run({ only: 'calib-1' })
      await flushPromises()
      expect(openWorkflowView).toHaveBeenCalledTimes(1)
      expect(openWorkflowView).toHaveBeenCalledWith('calib-1', expect.anything(), {})
      expect(wrapper.vm.sa.results.value.map((r) => r.indices)).toEqual([[['after']]])
      expect(wrapper.vm.workflowLevel).toBe('step')
    })

    it('inside the step the run finished, a skipped reopen is tried again back on the chart',
      async () => {
        const { getWorkflowStatus } = await import('./lib/api')
        const wrapper = await atChart()
        await wrapper.vm.onSelectWorkflowTab('calib-1')
        await flushPromises()
        wrapper.vm.workflowLevel = 'step'
        openWorkflowView.mockClear()
        const was = wrapper.vm.sliders.paramDict.value['m/a']
        wrapper.vm.sliders.setValue('m/a', 1.5) // moved during the run: no reopen
        getWorkflowStatus.mockResolvedValueOnce({ state: 'done', lines: [], next_offset: 0,
          step_states: { 'calib-1': 'done' } })
        await wrapper.vm.wf.run({ only: 'calib-1' })
        await flushPromises()
        expect(openWorkflowView).not.toHaveBeenCalled()
        wrapper.vm.sliders.setValue('m/a', was) // moved back, then back to the chart
        wrapper.vm.workflowLevel = 'chart'
        await flushPromises()
        expect(openWorkflowView).toHaveBeenCalledTimes(1)
      })
  })

  // T-1052: the left column is Parameters and the Step tab
  const paneShown = (wrapper, name) =>
    wrapper.findComponent({ name }).element.parentElement.style.display !== 'none'

  it('outside the Workflow view, the Step tab is a menu of the analyses', async () => {
    const wrapper = shallowMount(App)
    await flushPromises()
    const tabs = [...wrapper.find('[data-testid="tab-params"]').element.parentElement.children]
      .map((t) => t.dataset.testid)
    expect(tabs).toEqual(['tab-params', 'tab-kind'])
    const menu = wrapper.find('[data-testid="tab-kind-select"]')
    expect(menu.attributes('aria-label')).toBe('Step')
    expect(menu.findAll('option').map((o) => o.text())).toEqual(
      ['Surrogate', 'Identifiability', 'Sensitivity', 'Calibration', 'UQ'])
    await menu.setValue('sensitivity')
    expect(wrapper.vm.leftTab).toBe('sensitivity')
    expect(paneShown(wrapper, 'SensitivityPanel')).toBe(true)
    expect(paneShown(wrapper, 'CalibrationPanel')).toBe(false)
    // Parameters, then the tab again: the analysis last chosen
    await wrapper.find('[data-testid="tab-params"]').trigger('click')
    expect(paneShown(wrapper, 'SensitivityPanel')).toBe(false)
    await wrapper.find('[data-testid="tab-kind"]').trigger('click')
    expect(wrapper.vm.leftTab).toBe('sensitivity')
    expect(wrapper.find('[data-testid="tab-kind"]').classes()).toContain('active')
  })

  it("in the Workflow view the tab is the selected step's kind, with no menu", async () => {
    const wrapper = await atChart()
    await wrapper.find('[data-testid="tab-kind"]').trigger('click')
    expect(wrapper.find('[data-testid="tab-kind-select"]').exists()).toBe(false)
    // no step selected: no panel, and what to do
    expect(wrapper.find('[data-testid="tab-kind-name"]').text()).toBe('Step')
    expect(wrapper.find('[data-testid="tab-kind-empty"]').text()).toBe(
      'Select a step in the workflow to see its settings.')
    expect(paneShown(wrapper, 'CalibrationPanel')).toBe(false)
    // a calibration step selected: its panel
    wrapper.vm.leftTab = 'uq'
    view(wrapper).vm.$emit('select-step', 'calib-1')
    await flushPromises()
    expect(wrapper.find('[data-testid="tab-kind-name"]').text()).toBe('Calibration')
    expect(wrapper.find('[data-testid="tab-kind-empty"]').exists()).toBe(false)
    expect(paneShown(wrapper, 'CalibrationPanel')).toBe(true)
    // out of the view: the menu again, on the analysis that was open
    wrapper.vm.workflowLevel = null
    await flushPromises()
    expect(wrapper.find('[data-testid="tab-kind-select"]').element.value).toBe('calibration')
    expect(paneShown(wrapper, 'CalibrationPanel')).toBe(true)
  })

  it('opening a step while its tab is open shows its panel; a kind with no panel says so', async () => {
    const wrapper = await atChart()
    wrapper.vm.leftTab = 'sensitivity'
    view(wrapper).vm.$emit('open-step', 'calib-1')
    await flushPromises()
    expect(wrapper.vm.leftTab).toBe('calibration')
    wrapper.vm.wf.described.value = { ...DESCRIBED, workflow: { ...DESCRIBED.workflow,
      steps: [...DESCRIBED.workflow.steps, { id: 'sw', kind: 'sweep', result_from: 'calib-1' }] } }
    wrapper.vm.wf.editStep('sw')
    await flushPromises()
    expect(wrapper.find('[data-testid="tab-kind-name"]').text()).toBe('Sweep')
    expect(wrapper.find('[data-testid="tab-kind-empty"]').text()).toBe(
      'A sweep step is set up in the workflow, not here.')    // a kind of two words is named in words
    wrapper.vm.wf.described.value = { ...DESCRIBED, workflow: { ...DESCRIBED.workflow,
      steps: [...DESCRIBED.workflow.steps, { id: 'both', kind: 'shared_fit', parts: [] }] } }
    wrapper.vm.wf.editStep('both')
    await flushPromises()
    expect(wrapper.find('[data-testid="tab-kind-name"]').text()).toBe('Shared fit')
    expect(wrapper.find('[data-testid="tab-kind-empty"]').text()).toBe(
      'A shared fit step is set up in the workflow, not here.')
  })

  it("a box clicked in the workflow is the tab's step: its panel, with its settings", async () => {
    const filled = []
    const CalibrationPanel = {
      name: 'CalibrationPanel',
      template: '<div />',
      setup(_, { expose }) { expose({ applySettings: (v) => filled.push(v) }) },
    }
    const wrapper = await atChart({ global: { stubs: { CalibrationPanel } } })
    await wrapper.find('[data-testid="tab-kind"]').trigger('click')
    view(wrapper).vm.$emit('pick', 'calib-1')
    await flushPromises()
    expect(wrapper.vm.wf.target.value).toEqual({ mode: 'edit', step: 'calib-1' })
    expect(filled.at(-1)).toMatchObject({ num_calls_to_function: 112 })
    expect(wrapper.find('[data-testid="tab-kind-name"]').text()).toBe('Calibration')
    expect(paneShown(wrapper, 'CalibrationPanel')).toBe(true)
    // a figure box: no panel makes it, so the tab says where it is set up
    wrapper.vm.wf.described.value = { ...DESCRIBED, workflow: { ...DESCRIBED.workflow,
      steps: [...DESCRIBED.workflow.steps, { id: 'fig', kind: 'figure' }] } }
    view(wrapper).vm.$emit('pick', 'fig')
    await flushPromises()
    expect(wrapper.vm.wf.target.value).toEqual({ mode: 'edit', step: 'calib-1' })
    expect(wrapper.find('[data-testid="tab-kind-name"]').text()).toBe('Figure')
    expect(paneShown(wrapper, 'CalibrationPanel')).toBe(false)
  })

  it("a draft box's choice is the tab's kind while it is the step a run makes", async () => {
    const wrapper = await atChart()
    await wrapper.vm.onWorkflowDraftAction({ draft: 'new-1', panel: 'uq' })
    await flushPromises()
    expect(wrapper.vm.wf.target.value).toEqual({ mode: 'new_step', draft: 'new-1' })
    expect(wrapper.find('[data-testid="tab-kind-name"]').text()).toBe('UQ')
    expect(paneShown(wrapper, 'UQPanel')).toBe(true)
  })

  it('a step that has run shows its saved results and starts no live run', async () => {
    const wrapper = await atChart()
    view(wrapper).vm.$emit('open-step', 'calib-1')
    await flushPromises()
    await settle()
    await flushPromises()
    expect(wrapper.vm.model.modelId.value).toBe(MODEL)
    expect(wrapper.vm.canRun).toBe(true)
    expect(runsOfStep()).toHaveLength(0)
    expect(simulate).not.toHaveBeenCalled()
    const saved = wrapper.find('[data-testid="workflow-step-saved"]')
    expect(saved.exists()).toBe(true)
    expect(saved.text()).toContain("Showing calib-1's saved results in Progress and Analysis")
  })

  it('Simulate runs it live, and so does a parameter changed', async () => {
    const wrapper = await atChart()
    view(wrapper).vm.$emit('open-step', 'calib-1')
    await flushPromises()
    await settle()
    const simulated = [{ time: [0, 1], outputs: {} }]
    runProtocol.mockResolvedValueOnce({ experiments: simulated })
    await wrapper.find('[data-testid="workflow-step-simulate"]').trigger('click')
    await flushPromises()
    expect(runsOfStep()).toHaveLength(1)
    expect(wrapper.find('[data-testid="workflow-step-saved"]').exists()).toBe(false)
    expect(wrapper.vm.sim.experiments.value).toBe(simulated)

    // opened again (another step, then back): its Simulate run is shown again, with no new
    // run, until a value is changed
    miniMap(wrapper).vm.$emit('open', 'calib-2')
    await flushPromises()
    await settle()
    expect(wrapper.vm.sim.experiments.value).not.toBe(simulated)
    runProtocol.mockClear()
    miniMap(wrapper).vm.$emit('open', 'calib-1')
    await flushPromises()
    await settle()
    expect(runsOfStep()).toHaveLength(0)
    expect(wrapper.find('[data-testid="workflow-step-saved"]').exists()).toBe(false)
    expect(wrapper.vm.sim.experiments.value).toBe(simulated)
    wrapper.vm.sliders.setValue('m/a', 1.5)
    await flushPromises()
    await settle()
    await flushPromises()
    expect(runsOfStep()).toHaveLength(1)
    expect(wrapper.find('[data-testid="workflow-step-saved"]').exists()).toBe(false)
  })

  it('a step that has run says so while it loads, not showing the plots of the step left', async () => {
    const wrapper = await atChart()
    view(wrapper).vm.$emit('open-step', 'calib-2')
    await flushPromises()
    await settle()
    expect(wrapper.find('[data-testid="workflow-step-saved"]').exists()).toBe(false)
    miniMap(wrapper).vm.$emit('open', 'calib-1')
    for (let i = 0; i < 20 && !wrapper.vm.loadingStudy; i++) await nextTick()
    expect(wrapper.vm.loadingStudy).toBe('calib-1')
    await nextTick()
    // the sliders are still the study left, so its best fit is not put on them meanwhile (#729)
    wrapper.vm.calib.bestParams.value = { 'm/a': 1 }
    await nextTick()
    expect(wrapper.findComponent({ name: 'ControlPanel' }).props('hasBestFit')).toBe(false)
    expect(wrapper.find('[data-testid="workflow-step-saved"]').text()).toContain('calib-1')
    expect(wrapper.find('[data-testid="workflow-step-simulate"]').attributes('disabled')).toBe('true')
    await flushPromises()
    await settle()
    expect(wrapper.vm.loadingStudy).toBe('')
    expect(wrapper.find('[data-testid="workflow-step-simulate"]').attributes('disabled')).not.toBe('true')
  })

  it('a step with a kept run keeps the plots on screen until its own replace them', async () => {
    const wrapper = await atChart()
    const saved = () => wrapper.find('[data-testid="workflow-step-saved"]').exists()
    const cost = () => {
      const el = wrapper.find('[data-testid="cost-value"]')
      return el.exists() ? el.text() : null
    }
    const run = (total) => ({ experiments: [{ time: [0, 1], outputs: {} }],
      cost: { cost: total, n_scored: 1, n_total: 1 } })
    view(wrapper).vm.$emit('open-step', 'calib-1')
    await flushPromises()
    await settle()
    runProtocol.mockResolvedValueOnce(run(1))
    await wrapper.find('[data-testid="workflow-step-simulate"]').trigger('click')
    await flushPromises()
    runProtocol.mockResolvedValueOnce(run(2))
    miniMap(wrapper).vm.$emit('open', 'calib-2')
    await flushPromises()
    await settle()
    await flushPromises()
    const left = cost()
    // every render of the load: the step left's plots, never the note, nor the top bar's
    // "Load an obs_data" for the obs_data on its way
    const seen = []
    const stop = watchEffect(() => {
      void wrapper.vm.loadingStudy
      void wrapper.vm.obs.obsData.value
      void wrapper.vm.model.modelId.value
      if (wrapper.vm.loadingStudy) {
        seen.push([saved(), cost(), wrapper.find('[data-testid="no-protocol"]').exists()])
      }
    }, { flush: 'post' })
    miniMap(wrapper).vm.$emit('open', 'calib-1')
    await flushPromises()
    await settle()
    stop()
    expect(seen.length).toBeGreaterThan(1)
    for (const s of seen) expect(s).toEqual([false, left, false])
    expect(saved()).toBe(false)
    expect(cost()).not.toBe(left)
  })

  it('a step that has not run loads and runs live, as before', async () => {
    const wrapper = await atChart()
    view(wrapper).vm.$emit('open-step', 'calib-2')
    await flushPromises()
    await settle()
    await flushPromises()
    expect(runsOfStep()).toHaveLength(1)
    expect(wrapper.find('[data-testid="workflow-step-saved"]').exists()).toBe(false)
  })

  it('opening a step marks it for editing and fills its panel, leaving the left tab', async () => {
    // the Calibration panel, kept mounted behind another tab: what it is filled with
    const filled = []
    const CalibrationPanel = {
      name: 'CalibrationPanel',
      template: '<div />',
      setup(_, { expose }) { expose({ applySettings: (v) => filled.push(v) }) },
    }
    const wrapper = await atChart({ global: { stubs: { CalibrationPanel } } })
    const leftTab = wrapper.vm.leftTab
    view(wrapper).vm.$emit('open-step', 'calib-1')
    await flushPromises()
    expect(wrapper.vm.wf.target.value).toEqual({ mode: 'edit', step: 'calib-1' })
    expect(filled.at(-1)).toMatchObject({ num_calls_to_function: 112 })
    expect(wrapper.vm.leftTab).toBe(leftTab)
    // the mini map into another step: that step is the one a panel Run changes
    miniMap(wrapper).vm.$emit('open', 'calib-2')
    await flushPromises()
    expect(wrapper.vm.wf.target.value).toEqual({ mode: 'edit', step: 'calib-2' })
    expect(filled.at(-1)).not.toHaveProperty('num_calls_to_function')
    // a click to select it ("Change its settings") also brings its panel to the front
    bar(wrapper).vm.$emit('back')
    await flushPromises()
    view(wrapper).vm.$emit('select-step', 'calib-1')
    await flushPromises()
    expect(wrapper.vm.wf.target.value).toEqual({ mode: 'edit', step: 'calib-1' })
    expect(wrapper.vm.leftTab).toBe('calibration')
  })

  it('one open is one /api/workflow/view, and the open step again is none', async () => {
    const wrapper = await atChart()
    view(wrapper).vm.$emit('open-step', 'calib-1')
    await flushPromises()
    expect(openWorkflowView).toHaveBeenCalledTimes(1)
    // the mini map's dot of the step already open
    miniMap(wrapper).vm.$emit('open', 'calib-1')
    await flushPromises()
    expect(openWorkflowView).toHaveBeenCalledTimes(1)
    miniMap(wrapper).vm.$emit('open', 'calib-2')
    await flushPromises()
    expect(openWorkflowView).toHaveBeenCalledTimes(2)
  })

  const bar = (wrapper) => wrapper.findComponent({ name: 'WorkflowBar' })
})

// A step open for editing runs what its panel shows: the panel's own Run (a split button
// then) and the Workflow view's Run both write the panel's changed settings to the step
// first (T-1051, T-1053).
describe('App.vue runs of the step open for editing', () => {
  const PATH = '/w/workflow/study/calibration_workflow.json'
  let panelNow
  const CalibrationPanelStub = {
    props: ['step', 'writeCalibratedDefault'],
    setup(_, { expose }) {
      expose({ applySettings: (v) => { panelNow = { ...v?.settings ?? v } },
               currentSettings: () => ({ ...panelNow }) })
      return () => null
    },
  }

  const openStep = async (stubs = {}) => {
    const wrapper = shallowMount(App,
      { global: { stubs: { CalibrationPanel: CalibrationPanelStub, ...stubs } } })
    await flushPromises()
    wrapper.vm.model.modelId.value = 'abc'
    wrapper.vm.workingDir = '/w'
    wrapper.vm.wf.described.value = {
      loaded: true, path: PATH,
      workflow: { workflow_name: 'study', steps: [
        { id: 'calibration-1', settings: { param_id_method: 'CMA-ES', num_calls_to_function: 100 } },
        { id: 'calibration-2', settings: {} },
      ] },
    }
    await wrapper.vm.onSelectWorkflowStep('calibration-1')
    await flushPromises()
    const api = await import('./lib/api')
    api.startCalibration.mockClear()
    api.runWorkflow.mockClear()
    return { wrapper, api }
  }
  const writes = (api) => api.startCalibration.mock.calls
    .filter(([, p]) => p.workflow_target?.configure_only)

  it('tells the panel which step it is set to', async () => {
    const { wrapper } = await openStep()
    expect(wrapper.findComponent(CalibrationPanelStub).props('step')).toBe('calibration-1')
  })

  it("the panel's split Run writes its settings to the step, then runs it", async () => {
    const { wrapper, api } = await openStep()
    wrapper.vm.onRunCalibration({ param_id_method: 'CMA-ES', num_calls_to_function: 5, num_cores: 2 },
      { only: 'calibration-1', writeCalibrated: false })
    await flushPromises()
    expect(writes(api)).toHaveLength(1)
    const [, payload] = writes(api)[0]
    expect(payload.num_calls_to_function).toBe(5)
    expect(payload.workflow_target).toMatchObject(
      { mode: 'edit', step: 'calibration-1', workflow: PATH, configure_only: true })
    // the app's solver settings are never the step's (Q-0777)
    expect(payload.workflow_target).not.toHaveProperty('app_solver')
    // only what changed since the panel was filled is the step's to write (T-2224)
    expect(payload.workflow_target.edited).toContain('num_calls_to_function')
    expect(payload.workflow_target.edited).not.toContain('param_id_method')
    expect(api.runWorkflow).toHaveBeenCalledWith(expect.objectContaining(
      { only: 'calibration-1', numCores: 2, writeCalibrated: false }))
    expect(api.startCalibration.mock.invocationCallOrder[0])
      .toBeLessThan(api.runWorkflow.mock.invocationCallOrder[0])
  })

  it("the panel's split Run shows what setting the step up left out (T-2224)", async () => {
    const { wrapper, api } = await openStep()
    const notice = 'This run changes step calibration-1 of workflow study.'
    api.startCalibration.mockResolvedValueOnce({ configured: ['calibration-1'], notices: [notice] })
    wrapper.vm.onRunCalibration({ param_id_method: 'CMA-ES', num_calls_to_function: 5 },
      { only: 'calibration-1', writeCalibrated: false })
    await flushPromises()
    expect(api.runWorkflow).toHaveBeenCalled()
    expect(wrapper.vm.wf.jobNotices.value).toEqual([notice])
    // shown in the step's own tab too, not only in the Workflow view (#766)
    await wrapper.vm.$nextTick()
    // (shallowMount stubs the Message, so its text is read from the state it shows)
    // in one capped wrapper, so several notices never take the settings' room (#766)
    expect(wrapper.findAll('[data-testid="step-job-notices"] [data-testid="step-job-notice"]'))
      .toHaveLength(1)
    expect(wrapper.find('[data-testid="step-job-notices"]').classes()).toContain('step-job-notices')
    expect(wrapper.vm.stepJobNotices).toEqual([notice])
    wrapper.vm.leftTab = 'uq'
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="step-job-notice"]').exists()).toBe(false)
  })

  it.each([false, true])("the Configure dialog's Save (and run now: %s) shows the step's solver notices", async (run) => {
    const { wrapper, api } = await openStep()
    const notice = 'Step calibration-2 runs as casadi_python, which its workflow\'s solver '
      + 'CVODE_myokit cannot run, so the step was given casadi_integrator, the default for casadi_python.'
    await wrapper.vm.onConfigureStep('calibration-2')
    api.startCalibration.mockResolvedValueOnce({ configured: ['calibration-2'], notices: [notice] })
    const said = await wrapper.vm.saveConfigured(
      { form: 'calibration', settings: { param_id_method: 'CMA-ES', num_calls_to_function: 5 }, run })
    await flushPromises()
    expect(said).toBe('')
    expect(writes(api).at(-1)[1].workflow_target).toMatchObject({ mode: 'edit', step: 'calibration-2' })
    expect(api.runWorkflow).toHaveBeenCalledTimes(run ? 1 : 0)
    // in the Workflow view, and in the step's own tab when it is open
    expect(wrapper.vm.wf.jobNotices.value).toEqual([notice])
    await wrapper.vm.onSelectWorkflowStep('calibration-2')
    await flushPromises()
    expect(wrapper.vm.stepJobNotices).toEqual([notice])
  })

  it("the panel's split Run with its Cores cleared names no cores", async () => {
    const { wrapper, api } = await openStep()
    wrapper.vm.onRunCalibration({ param_id_method: 'CMA-ES', num_cores: null },
      { only: 'calibration-1', writeCalibrated: false })
    await flushPromises()
    // the store's default: 1, or null (the top bar's Cores) once #634 is in; never a blank
    expect([1, null]).toContain(api.runWorkflow.mock.calls[0][0].numCores)
  })

  it("the Workflow view's Run writes the open step's changed settings first", async () => {
    const { wrapper, api } = await openStep()
    panelNow.num_calls_to_function = 5
    await wrapper.vm.onRunWorkflow({ only: 'calibration-1' })
    await flushPromises()
    expect(writes(api)).toHaveLength(1)
    expect(writes(api)[0][1].num_calls_to_function).toBe(5)
    expect(writes(api)[0][1].workflow_target).toMatchObject(
      { edited: ['num_calls_to_function'] })
    expect(api.runWorkflow).toHaveBeenCalledWith(expect.objectContaining({ only: 'calibration-1' }))
    // written once: a second run with nothing changed since writes nothing
    api.startCalibration.mockClear()
    await wrapper.vm.onRunWorkflow({})
    await flushPromises()
    expect(writes(api)).toHaveLength(0)
  })

  it('writes nothing when the panel is as the step left it', async () => {
    const { wrapper, api } = await openStep()
    await wrapper.vm.onRunWorkflow({})
    await flushPromises()
    expect(api.startCalibration).not.toHaveBeenCalled()
    expect(api.runWorkflow).toHaveBeenCalledTimes(1)
  })

  it('runs nothing when the write is refused, and says which step and tab', async () => {
    const { wrapper, api } = await openStep()
    panelNow.num_calls_to_function = 5
    api.startCalibration.mockRejectedValueOnce(new Error('bad option'))
    await wrapper.vm.onRunWorkflow({})
    await flushPromises()
    expect(api.runWorkflow).not.toHaveBeenCalled()
    expect(wrapper.vm.wf.jobState.value).toBe('error')
    expect(wrapper.vm.wf.jobError.value).toBe('Not run: the settings changed in the calibration '
      + 'tab were not written to calibration-1: bad option')
  })

  it("shows a refused Run only in the step view, where it was pressed (#734)", async () => {
    // Message rendered for real: a stub drops the slot that holds the message
    const { wrapper, api } = await openStep({ Message: false })
    wrapper.vm.workflowLevel = 'step'
    await flushPromises()
    const shown = () => wrapper.find('[data-testid="step-view-job-error"]')
    expect(shown().exists()).toBe(false)
    api.startCalibration.mockRejectedValueOnce(new Error('cannot be set up as a workflow step'))
    wrapper.vm.onRunCalibration({ param_id_method: 'gradient_descent', num_cores: null },
      { only: 'calibration-1', writeCalibrated: false })
    await flushPromises()
    expect(api.runWorkflow).not.toHaveBeenCalled()
    expect(shown().text()).toBe('Not run: the settings changed in the calibration tab were not '
      + 'written to calibration-1: cannot be set up as a workflow step')
    // the chart has its own (the Workflow view's)
    wrapper.vm.workflowLevel = 'chart'
    await flushPromises()
    expect(shown().exists()).toBe(false)
  })
})
