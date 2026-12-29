import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import fs from 'node:fs'
import PrimeVue from 'primevue/config'

vi.mock('../lib/api', () => ({
  workflowExportUrl: (dir) => `/api/workflow/export.omex?output_dir=${encodeURIComponent(dir)}`,
  errorMessage: (e) => String(e?.message || e),
}))

import WorkflowPanel from './WorkflowPanel.vue'

// these tests read the explanatory text, which is hidden until Details is on
beforeEach(() => localStorage.setItem('cuflynx-workflow-details', '1'))
afterEach(() => localStorage.clear())

const stubs = {
  Message: { template: '<div class="msg" v-bind="$attrs"><slot /></div>' },
  Button: {
    props: ['label', 'disabled', 'as'],
    emits: ['click'],
    template: '<a v-if="as === \'a\'" v-bind="$attrs">{{ label }}</a>'
      + '<button v-else v-bind="$attrs" :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>',
  },
  InputText: {
    props: ['modelValue', 'size'],
    emits: ['update:modelValue', 'keyup'],
    template: '<input v-bind="$attrs" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
  },
  InputNumber: true,
  FileBrowserDialog: true,
}

const tabs = [
  { id: 'fit_a', kind: 'step', label: 'fit_a', detail: 'lin_a · fit_a', place: 'A',
    calibrates: [{ target_parameterisation_name: 'p_A' }], fixedFrom: [], priorsFrom: [] },
  { id: 'rest', kind: 'step', label: 'rest', detail: 'chain · rest', place: '',
    calibrates: [{ target_parameterisation_name: 'q_C' }], fixedFrom: [{ from_step: 'fit_a' }],
    priorsFrom: [] },
  { id: 'target', kind: 'target', label: 'chain', detail: '' },
]
const described = {
  loaded: true, path: '/w/calibration_workflow.json', output_dir: '/out',
  workflow: { workflow_name: 'chain_rest', description: 'A, then C' },
  plan: {},
}

const mountPanel = (props) => mount(WorkflowPanel, { props, global: { stubs } })
// the Run workflow split button's menu: write calibrated values and the partial runs
const runMenu = (panel) => panel.find('[data-testid="workflow-run-more"]').trigger('click')
/** Open the run menu and click one of its runs (which closes it). */
async function runVia(panel, id) {
  await runMenu(panel)
  await panel.find(`[data-testid="${id}"]`).trigger('click')
}

describe('WorkflowPanel', () => {
  it('shows each step\'s kind and sources, and opens no tab for a reduction', async () => {
    const analysed = [
      { id: 'screen', kind: 'step', stepKind: 'sensitivity', viewable: true, label: 'screen',
        detail: 'chain · screened', calibrates: [], fixedFrom: [], priorsFrom: [], sources: [] },
      { id: 'reduce', kind: 'step', stepKind: 'reduction', viewable: false, label: 'reduce',
        detail: 'keeps the top 1 by Sobol ST', calibrates: [], fixedFrom: [], priorsFrom: [],
        sources: [{ key: 'sensitivity_from', step: 'screen' }] },
      { id: 'target', kind: 'target', label: 'chain', detail: '' },
    ]
    const panel = mountPanel({ described, tabs: analysed })
    expect(panel.find('[data-testid="workflow-kind-screen"]').text()).toBe('sensitivity analysis')
    const reduce = panel.find('[data-testid="workflow-step-reduce"]')
    expect(reduce.text()).toContain('ranks the parameters of screen')
    await reduce.trigger('click')
    expect(panel.emitted('select')).toBeUndefined()
    await panel.find('[data-testid="workflow-step-screen"]').trigger('click')
    expect(panel.emitted('select')).toEqual([['screen']])
  })

  it('asks before building the rest of a slow workflow\'s tabs', async () => {
    const warmUp = { state: 'paused', left: ['rest', 'target'], seconds_per_box: 35,
                     predicted_s: 70, budget_s: 30 }
    const wrapper = mountPanel({ described, tabs, warmUp })
    const note = wrapper.find('[data-testid="workflow-warm-up"]')
    expect(note.text()).toContain('about 35 s')
    expect(note.text()).toContain('2 not built yet would take about 70 s')
    await wrapper.find('[data-testid="workflow-warm-up-all"]').trigger('click')
    await wrapper.find('[data-testid="workflow-warm-up-none"]').trigger('click')
    expect(wrapper.emitted('build-tabs')).toEqual([[true], [false]])

    await wrapper.setProps({ warmUp: { ...warmUp, predicted_s: 400 } })
    expect(wrapper.find('[data-testid="workflow-warm-up"]').text()).toContain('about 7 min')
    await wrapper.setProps({ warmUp: { ...warmUp, state: 'declined' } })
    expect(wrapper.find('[data-testid="workflow-warm-up"]').exists()).toBe(false)
  })

  it("shows what setting a run's step up left out (T-2224)", () => {
    const panel = mountPanel({ described, tabs, jobNotices: ['Step a runs with solver X.'] })
    const shown = panel.findAll('[data-testid="workflow-job-notice"]')
    expect(shown.map((m) => m.text())).toEqual(['Step a runs with solver X.'])
    expect(mountPanel({ described, tabs }).find('[data-testid="workflow-job-notice"]').exists())
      .toBe(false)
  })

  it('Export .omex is one plain download link, carrying the working dir', () => {
    const panel = mountPanel({ described, tabs, workingDir: '/out dir' })
    const link = panel.find('[data-testid="workflow-export"]')
    expect(link.element.tagName).toBe('A')
    expect(link.attributes('href')).toBe('/api/workflow/export.omex?output_dir=%2Fout%20dir')
    expect(link.attributes('download')).toBe('')
  })

  it.each([
    ['a run is going', { jobState: 'running', currentStep: 'rest' }, 'Wait for the run to finish'],
    ['the plan has an error', { described: { ...described, plan_error: 'no lin_a' } }, 'fix it first'],
    ['the target is external Python',
      { described: { ...described, plan: { target: { external_model_path: '/w/heat1d_model.py' } } } },
      'external Python model'],
  ])('Export .omex is a disabled button with the reason when %s', (_, extra, reason) => {
    const panel = mountPanel({ described, tabs, ...extra })
    const button = panel.find('[data-testid="workflow-export"]')
    expect(button.element.tagName).toBe('BUTTON')
    expect(button.attributes('disabled')).toBeDefined()
    expect(button.attributes('href')).toBeUndefined()
    expect(button.attributes('title')).toContain(reason)
  })

  it("Open file… opens the file browser in the working dir, and opens what it selects", async () => {
    const panel = mount(WorkflowPanel, {
      props: { described: { loaded: false }, moduleLibraryDirs: [], workingDir: '/wd' },
      global: { stubs },
      // the host's picker, whose "Open file…" opens the browser
      slots: { header: '<template #header="file"><button data-testid="reveal" @click="file.openFile()" /></template>' },
    })
    expect(panel.find('[data-testid="workflow-open-settings"]').exists()).toBe(true)
    const browser = () => panel.findAllComponents({ name: 'FileBrowserDialog' })
      .find((d) => d.props('mode') === 'file')
    expect(browser().props('visible')).toBe(false)
    await panel.find('[data-testid="reveal"]').trigger('click')
    expect(browser().props()).toMatchObject({ visible: true, startDir: '/wd', pathBox: true })
    browser().vm.$emit('select', ' /w/calibration_workflow.json ')
    expect(panel.emitted('open')).toEqual([[{ path: '/w/calibration_workflow.json' }]])
  })

  it.each([
    ['no library at all', [], null, true],
    ['a folder set in Settings', ['/lib'], null, false],
    ['only the release libcuflynx pins', [], { tag: 'v2026.12.2', downloaded: false, path: null }, false],
  ])('says no module library is set only with %s', (_, moduleLibraryDirs, pinnedModuleLibrary, shown) => {
    const panel = mount(WorkflowPanel, {
      props: { described: { loaded: false }, moduleLibraryDirs, pinnedModuleLibrary },
      global: { stubs },
    })
    expect(panel.find('[data-testid="workflow-open-settings"]').exists()).toBe(shown)
  })

  it('offers the workflow an imported archive carried', async () => {
    const panel = mountPanel({
      described: { loaded: false }, moduleLibraryDirs: ['/lib'],
      offered: { filename: 'calibration_workflow.json', path: '/up/calibration_workflow.json' },
    })
    await panel.find('[data-testid="workflow-open-offered"]').trigger('click')
    expect(panel.emitted('open')).toEqual([[{ path: '/up/calibration_workflow.json' }]])
  })

  it('offers an archive\'s workflow while another is open, until it is the open one (#636)', async () => {
    const offered = { filename: 'calibration_workflow.json', path: '/up/calibration_workflow.json' }
    const panel = mountPanel({ described, tabs, offered })
    const offer = panel.find('[data-testid="workflow-offered"]')
    expect(offer.text()).toContain('Opening it replaces the open workflow.')
    await panel.find('[data-testid="workflow-open-offered"]').trigger('click')
    expect(panel.emitted('open')).toEqual([[{ path: '/up/calibration_workflow.json' }]])
    await panel.setProps({ described: { ...described, path: offered.path } })
    expect(panel.find('[data-testid="workflow-offered"]').exists()).toBe(false)
  })

  it('offers to update the workflow an archive was sent from, or to open it as a copy (#640)', async () => {
    const offered = { filename: 'calibration_workflow.json', path: '/up/calibration_workflow.json',
      origin: { path: '/w/sys/wf.json', name: 'wf.json', changed: true } }
    const panel = mountPanel({ described, tabs, offered })
    expect(panel.find('[data-testid="workflow-offered"]').text()).toContain('changed in PhLynx')
    await panel.find('[data-testid="workflow-update-offered"]').trigger('click')
    expect(panel.emitted('update-offered')).toHaveLength(1)
    await panel.find('[data-testid="workflow-open-offered"]').trigger('click')
    expect(panel.emitted('open')).toEqual([[{ path: '/up/calibration_workflow.json' }]])
  })

  it('offers no update when the archive brings its workflow back unchanged (#665)', () => {
    const offered = { filename: 'calibration_workflow.json', path: '/up/calibration_workflow.json',
      origin: { path: '/w/sys/wf.json', name: 'wf.json', changed: false } }
    const panel = mountPanel({ described, tabs, offered })
    const text = panel.find('[data-testid="workflow-offered"]').text()
    expect(text).toContain('with nothing changed since it was sent')
    expect(text).not.toContain('changed in PhLynx')
    expect(panel.find('[data-testid="workflow-update-offered"]').exists()).toBe(false)
    expect(panel.find('[data-testid="workflow-open-offered"]').exists()).toBe(true)
  })

  it('says when the imported study and its workflow have different models, also once it is open', async () => {
    const value = { name: 'parameters/R', study: 220, other: 110, units: 'Js_per_m6' }
    const offered = { filename: 'calibration_workflow.json', path: '/up/calibration_workflow.json',
      model_differs: { file: 'heart.cellml', equations: false, values: [value] } }
    const panel = mountPanel({ described, tabs, offered })
    const text = () => panel.find('[data-testid="workflow-model-differs"]').text().replace(/\s+/g, ' ')
    expect(text()).toContain('parameters/R is 220 Js_per_m6 in the study and 110 Js_per_m6 in the workflow.')
    expect(text()).toContain('uses its own model (heart.cellml), not the study\'s')
    await panel.setProps({ described: { ...described, path: offered.path } })
    expect(panel.find('[data-testid="workflow-offered"]').exists()).toBe(false)
    expect(text()).toContain('parameters/R')
    // a long list is cut, and an edited equation is said
    await panel.setProps({ offered: { ...offered, model_differs: {
      file: 'heart.cellml', equations: true, values: Array(7).fill(value) } } })
    expect(text()).toContain('2 more values differ; the equations differ.')
    await panel.setProps({ offered: { ...offered, model_differs: undefined } })
    expect(panel.find('[data-testid="workflow-model-differs"]').exists()).toBe(false)
  })

  it('shows the different-model notice again for a later import at the same path', async () => {
    const offered = (study) => ({ filename: 'calibration_workflow.json', path: '/up/calibration_workflow.json',
      model_differs: { file: 'heart.cellml', equations: false,
        values: [{ name: 'parameters/R', study, other: 110, units: 'Js_per_m6' }] } })
    const panel = mount(WorkflowPanel, { props: { described, tabs, offered: offered(220) },
      global: { plugins: [PrimeVue], stubs: { ...stubs, Message: false } } })
    const notice = () => panel.find('[data-testid="workflow-model-differs"]')
    await notice().find('button').trigger('click')
    await panel.setProps({ described: { ...described } })
    expect(notice().text()).toBe('')
    await panel.setProps({ offered: offered(330) })
    expect(notice().text()).toContain('parameters/R is 330')
  })

  it('says what the update did, where the replaced files are, and what was changed here too', () => {
    const updated = { written: ['/w/a.json', '/w/b.json'], added: ['/w/k.cellml'],
      conflicts: ['/w/b.json'], backup: '/w/inputs/workflows/wf_before_update/x' }
    const text = mountPanel({ described, tabs, updated }).find('[data-testid="workflow-updated"]').text()
    expect(text).toContain('2 files replaced, 1 file added.')
    expect(text).toContain('/w/inputs/workflows/wf_before_update/x')
    expect(text).toContain('Also changed here since it was sent, and updated: b.json')
  })

  it('names the values changed in PhLynx that a step gives, which are not written (#708)', () => {
    const held = [{ name: 'C/k', value: '6', units: 'per_s', steps: ['scale-k'] },
      { name: 'C/q', value: '2', units: '', steps: ['fit', 'set-q'] }]
    const offered = { filename: 'calibration_workflow.json', path: '/up/calibration_workflow.json',
      origin: { path: '/w/sys/wf.json', name: 'wf.json', changed: false, held } }
    const panel = mountPanel({ described, tabs, offered,
      updated: { written: ['/w/a.json'], added: [], conflicts: [], held, backup: null } })
    const text = panel.find('[data-testid="workflow-offered"]').text()
    expect(text).not.toContain('nothing changed')
    expect(panel.find('[data-testid="workflow-update-offered"]').exists()).toBe(false)
    const named = 'C/k = 6 per_s (scale-k); C/q = 2 (fit, set-q). Change it in that step.'
    expect(text).toContain(named)
    expect(panel.find('[data-testid="workflow-updated-held"]').text()).toContain(named)
  })

  it('has no header of its own: the Workflow bar names the workflow and is the way out', () => {
    const panel = mountPanel({ described, tabs })
    expect(panel.find('[data-testid="workflow-name"]').exists()).toBe(false)
    expect(panel.find('[data-testid="workflow-close"]').exists()).toBe(false)
  })

  it('keeps its bar to one row whose buttons still name themselves when they show only icons', () => {
    const panel = mountPanel({ described, tabs })
    const row = panel.find('[data-testid="workflow-open-bar"] > .wf-bar-row')
    for (const id of ['workflow-details-toggle', 'workflow-toolbar', 'workflow-run', 'workflow-export']) {
      expect(row.find(`[data-testid="${id}"]`).exists()).toBe(true)
    }
    for (const [id, name] of [['workflow-run', 'Run workflow'], ['workflow-export', 'Export .omex']]) {
      const b = panel.find(`[data-testid="${id}"]`)
      expect(b.attributes('aria-label')).toBe(name)
      expect(b.attributes('title')).toContain(name)
    }
    expect(panel.find('[data-testid="workflow-details-toggle"]').attributes('aria-label')).toBeTruthy()
    // the labels drop by a container query on the bar (jsdom cannot evaluate it)
    const src = fs.readFileSync('src/components/WorkflowPanel.vue', 'utf8')
    expect(src).toContain('container: wf-bar / inline-size')
    expect(src).toMatch(/@container wf-bar \(max-width: [\d.]+rem\) \{\s*\.wf-split-main :deep\(\.p-button-label\)/)
  })

  it("the selected step's runs say what they run without naming it again", async () => {
    const panel = mountPanel({ described, tabs, selected: 'rest' })
    expect(panel.find('[data-testid="workflow-run-from"]').exists()).toBe(false)
    await runMenu(panel)
    expect(panel.find('[data-testid="workflow-run-from"]').text()).toBe('Run from here')
    expect(panel.find('[data-testid="workflow-run-to"]').text()).toBe('Run up to here')
    expect(panel.find('[data-testid="workflow-run-only"]').text()).toBe('Run only this')
    expect(panel.find('[data-testid="workflow-run-only"]').attributes('title')).toContain('rest')
  })

  it('lists the steps with what each calibrates and is given', () => {
    const panel = mountPanel({ described, tabs, states: { fit_a: 'done', rest: 'stale' } })
    const rest = panel.find('[data-testid="workflow-step-rest"]')
    expect(rest.text()).toContain('calibrates q_C')
    expect(rest.text()).toContain('fixed from fit_a')
    expect(rest.text()).toContain('stale')
    expect(panel.find('[data-testid="workflow-step-fit_a"]').text()).toContain('→ A in the target')
  })

  it('runs all, from the selected step, up to it, or only it', async () => {
    const panel = mountPanel({ described, tabs, selected: 'rest' })
    await panel.find('[data-testid="workflow-run"]').trigger('click')
    await runVia(panel, 'workflow-run-from')
    expect(panel.find('[data-testid="workflow-run-menu"]').exists()).toBe(false)
    await runVia(panel, 'workflow-run-to')
    await runVia(panel, 'workflow-run-only')
    expect(panel.emitted('run').map(([w]) => w)).toEqual([
      { writeCalibrated: false },
      { fromStep: 'rest', writeCalibrated: false },
      { toStep: 'rest', writeCalibrated: false },
      { only: 'rest', writeCalibrated: false },
    ])
  })

  it("runs on the top bar's cores: more than one without an MPI launcher blocks the run", () => {
    const ok = mountPanel({ described, tabs, globalCores: 4 })
    expect(ok.find('[data-testid="workflow-run"]').attributes('disabled')).toBeUndefined()
    const blocked = mountPanel({ described, tabs, globalCores: 4, mpiexecAvailable: false })
    expect(blocked.find('[data-testid="workflow-run"]').attributes('disabled')).toBeDefined()
  })

  it('is a split button: Run workflow, and a menu that closes on a click outside it', async () => {
    const panel = mount(WorkflowPanel, { props: { described, tabs }, global: { stubs }, attachTo: document.body })
    expect(panel.find('[data-testid="workflow-run-menu"]').exists()).toBe(false)
    await runMenu(panel)
    const menu = panel.find('[data-testid="workflow-run-menu"]')
    // Cores are the top bar's, not the menu's
    expect(menu.text()).not.toContain('Cores')
    expect(menu.text()).toContain('Write calibrated values')
    expect(menu.find('[data-testid="workflow-run-left"]').exists()).toBe(true)
    // with no step selected, no runs of a step
    expect(menu.find('[data-testid="workflow-run-from"]').exists()).toBe(false)
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await panel.vm.$nextTick()
    expect(panel.find('[data-testid="workflow-run-menu"]').exists()).toBe(false)
    panel.unmount()
  })

  it('offers the runs of the step picked on the chart, before the selected one', async () => {
    const panel = mountPanel({ described, tabs, selected: 'rest', picked: 'fit_a' })
    await runVia(panel, 'workflow-run-only')
    expect(panel.emitted('run')).toEqual([[{ only: 'fit_a', writeCalibrated: false }]])
  })

  it("runs what's left: the steps not run, or whose inputs changed", async () => {
    const panel = mountPanel({ described, tabs })
    await runVia(panel, 'workflow-run-left')
    expect(panel.emitted('run')).toEqual([[{ staleOnly: true, writeCalibrated: false }]])
  })

  it('names the boxes not set up before a whole run skips them', async () => {
    const withBoxes = { ...described, layout: { drafts: [{ id: 'new-3' }, { id: 'new-4' }] } }
    const panel = mountPanel({ described: withBoxes, tabs, selected: 'rest' })
    await panel.find('[data-testid="workflow-run"]').trigger('click')
    expect(panel.emitted('run')).toBeUndefined()
    expect(panel.find('[data-testid="workflow-unset-boxes"]').text())
      .toContain('new-3, new-4 are not set up yet')
    await panel.find('[data-testid="workflow-run-anyway"]').trigger('click')
    expect(panel.emitted('run')).toEqual([[{ writeCalibrated: false }]])
    expect(panel.find('[data-testid="workflow-unset-boxes"]').exists()).toBe(false)
    // a run of one step and what it takes from says nothing of the other boxes
    await runVia(panel, 'workflow-run-only')
    expect(panel.emitted('run')[1]).toEqual([{ only: 'rest', writeCalibrated: false }])
  })

  it('runs nothing of the open workflow while a new one is blank (#479)', async () => {
    const panel = mountPanel({ described, tabs, selected: 'rest', runBlocked: true })
    await runMenu(panel)
    for (const id of ['workflow-run', 'workflow-run-from', 'workflow-run-only']) {
      expect(panel.find(`[data-testid="${id}"]`).attributes('disabled')).toBeDefined()
    }
    await panel.setProps({ runBlocked: false })
    expect(panel.find('[data-testid="workflow-run"]').attributes('disabled')).toBeUndefined()
  })

  it('writes the calibrated values beside an external target unless told not to', async () => {
    const external = { ...described, plan: { target: { external_model_path: '/w/heat1d_model.py' } } }
    const panel = mountPanel({ described: external, tabs })
    await runMenu(panel)
    const box = panel.find('[data-testid="workflow-write-calibrated"]')
    expect(box.element.checked).toBe(true)
    await panel.find('[data-testid="workflow-run"]').trigger('click')
    await box.setValue(false)
    await panel.find('[data-testid="workflow-run"]').trigger('click')
    expect(panel.emitted('run').map(([w]) => w.writeCalibrated)).toEqual([true, false])
  })

  it('writes the calibrated values beside a CellML target, not a library or array one', async () => {
    const box = async (target) => {
      const panel = mountPanel({ described: { ...described, plan: { target } }, tabs })
      await runMenu(panel)
      return panel.find('[data-testid="workflow-write-calibrated"]').element.checked
    }
    expect(await box({ cellml_model_path: '/w/inputs/model/s/lv.cellml' })).toBe(true)
    expect(await box({ module_array_path: '/w/chain_module_config.json' })).toBe(false)
    expect(await box({ module_type: 'heart', parameterisation: 'default' })).toBe(false)
  })

  it("links the run's provenance diagram and its graph, without drawing the diagram", () => {
    const provenance = { svg: '/api/workflow/provenance/provenance.svg?v=1',
                         graph: '/api/workflow/provenance/provenance_graph.json?v=1' }
    expect(mountPanel({ described, tabs }).find('[data-testid="workflow-provenance"]').exists())
      .toBe(false)
    const panel = mountPanel({ described, tabs, provenance })
    expect(panel.find('img').exists()).toBe(false)
    for (const id of ['workflow-provenance-svg-link', 'workflow-provenance-graph']) {
      const link = panel.find(`[data-testid="${id}"]`)
      // a real link the user clicks: never a scripted open or a blob: URL
      expect(link.attributes('target')).toBe('_blank')
      expect(link.attributes('rel')).toBe('noopener')
      expect(link.attributes('href').startsWith('/api/workflow/provenance/')).toBe(true)
    }
    expect(panel.find('[data-testid="workflow-provenance-graph"]').attributes('href'))
      .toBe(provenance.graph)
  })

  it('cannot run a workflow CA could not resolve, and shows why', () => {
    const panel = mountPanel({ described: { ...described, plan_error: 'no lin_a' }, tabs })
    const error = panel.find('[data-testid="workflow-plan-error"]')
    expect(error.text()).toContain('no lin_a')
    expect(panel.find('[data-testid="workflow-run"]').attributes('disabled')).toBeDefined()
    // an error, not a warning, first under the workflow's name, saying what it stops and
    // where to look: a libcuflynx older than the workflow leaves the value boxes out
    expect(error.attributes('severity')).toBe('error')
    expect(error.text()).toContain('no boxes of where the values come from')
    expect(error.text()).toContain('Settings')
    const html = panel.html()
    expect(html.indexOf('workflow-plan-error')).toBeLessThan(html.indexOf(described.path))
  })

  it('lets the plan error be closed like a warning, still refusing the run', async () => {
    const props = { described: { ...described, path: '/w/a.json', plan_error: 'no lin_a' }, tabs }
    const panel = mountPanel(props)
    await panel.findComponent('[data-testid="workflow-plan-error"]').vm.$emit('close')
    expect(panel.find('[data-testid="workflow-plan-error"]').exists()).toBe(false)
    expect(panel.find('[data-testid="workflow-run"]').attributes('disabled')).toBeDefined()
    expect(mountPanel(props).find('[data-testid="workflow-plan-error"]').exists()).toBe(false)
    const changed = { described: { ...props.described, plan_error: 'no lin_b' }, tabs }
    expect(mountPanel(changed).find('[data-testid="workflow-plan-error"]').exists()).toBe(true)
  })

  it('says to open an uploaded workflow with Browse when its relative files are missing', () => {
    const hint = 'This workflow names its files relative to its own folder, which an upload ' +
      'does not carry, so these are not found: fit_a_obs_data.json. Open it with Browse (the ' +
      'folder icon next to Open), or upload an OMEX that packs its files.'
    expect(mountPanel({ described, tabs }).find('[data-testid="workflow-upload-hint"]').exists())
      .toBe(false)
    const panel = mountPanel({
      described: { ...described, upload_hint: hint, plan_error: 'its obs_data file does not exist' },
      tabs,
    })
    const shown = panel.find('[data-testid="workflow-upload-hint"]')
    expect(shown.text()).toBe(hint)
    expect(shown.attributes('severity')).toBe('warn')
    // read before CA's own refusal, which names the upload's folder, not the user's
    const html = panel.html()
    expect(html.indexOf('workflow-upload-hint')).toBeLessThan(html.indexOf('workflow-plan-error'))
  })

  it("shows CA's warnings about the workflow, which do not stop a run (CA's refusals do)", () => {
    const problem = 'calibration workflow "study": 1 parameter(s) of m are calibrated by more ' +
      "than one step, and the later step replaces the earlier: \"m/a\" by 'c-1', then 'c-2'"
    const panel = mountPanel({ described: { ...described, problems: [problem] }, tabs })
    expect(panel.find('[data-testid="workflow-problem"]').text()).toContain("'c-1', then 'c-2'")
    expect(panel.find('[data-testid="workflow-run"]').attributes('disabled')).toBeUndefined()
  })

  it("lets a warning be closed, and keeps it closed for that workflow until its words change", async () => {
    const problem = 'calibration workflow "study": steps that take from one another use different values'
    const props = { described: { ...described, path: '/w/a.json', problems: [problem] }, tabs }
    const panel = mountPanel(props)
    await panel.findComponent('[data-testid="workflow-problem"]').vm.$emit('close')
    expect(panel.find('[data-testid="workflow-problem"]').exists()).toBe(false)
    // remembered in this browser: a fresh mount of the same workflow keeps it closed
    expect(mountPanel(props).find('[data-testid="workflow-problem"]').exists()).toBe(false)
    // another workflow, or a changed warning, is shown again
    const other = { described: { ...described, path: '/w/b.json', problems: [problem] }, tabs }
    expect(mountPanel(other).find('[data-testid="workflow-problem"]').exists()).toBe(true)
    const changed = { described: { ...props.described, problems: [`${problem} of 3 parameter(s)`] }, tabs }
    expect(mountPanel(changed).find('[data-testid="workflow-problem"]').exists()).toBe(true)
  })

  it('shows a long warning clamped, with more and less', async () => {
    const problem = `calibration workflow "study": ${'"m/a" 1 in "s1", 2 in "s2"; '.repeat(20)}`
    const panel = mountPanel({ described: { ...described, problems: [problem] }, tabs })
    expect(panel.find('.wf-problem').classes()).toContain('clamped')
    await panel.find('[data-testid="workflow-problem-more"]').trigger('click')
    expect(panel.find('.wf-problem').classes()).not.toContain('clamped')
    expect(panel.find('[data-testid="workflow-problem-more"]').text()).toBe('less')
    // a short one has no toggle
    const short = mountPanel({ described: { ...described, problems: ['short'] }, tabs })
    expect(short.find('[data-testid="workflow-problem-more"]').exists()).toBe(false)
  })

  it('shows progress and lets a run be cancelled', async () => {
    const panel = mountPanel({ described, tabs, jobState: 'running', currentStep: 'rest' })
    expect(panel.find('[data-testid="workflow-progress"]').text()).toContain('Running rest (2 of 2)')
    // above the steps, where it is seen without scrolling past the chart
    const html = panel.html()
    expect(html.indexOf('workflow-cancel')).toBeLessThan(html.indexOf('workflow-step-rest'))
    expect(panel.find('[data-testid="workflow-cancel"]').text()).toContain('Cancel workflow')
    expect(panel.find('[data-testid="workflow-run"]').attributes('disabled')).toBeDefined()
    await panel.find('[data-testid="workflow-cancel"]').trigger('click')
    expect(panel.emitted('cancel')).toHaveLength(1)
  })

  it('counts only the steps this run runs', () => {
    const panel = mountPanel({ described, tabs, jobState: 'running', currentStep: 'rest',
                               jobStates: { fit_a: 'reused', rest: 'running' } })
    expect(panel.find('[data-testid="workflow-progress"]').text()).toBe('Running rest (1 of 1)')
  })

  it('shows no Cancel when nothing runs', () => {
    expect(mountPanel({ described, tabs }).find('[data-testid="workflow-cancel"]').exists()).toBe(false)
  })

  it('shows what the open tab was given and found', () => {
    const panel = mountPanel({
      described, tabs, selected: 'rest',
      view: {
        view: 'rest', kind: 'step', model: { module_type: 'chain', version: 'v1', parameterisation: 'rest' },
        fixed: [{ model_name: 'p_mod_A', value: 2, from_step: 'fit_a' }],
        calibrated: [{ model_name: 'q_mod_C', value: 3 }],
        waiting_for: [], stale: ['fit_a'],
      },
    })
    const fixed = panel.find('[data-testid="workflow-fixed"]').text()
    expect(fixed).toContain('p_mod_A')
    expect(fixed).toContain('fit_a')
    expect(panel.find('[data-testid="workflow-calibrated"]').text()).toContain('q_mod_C')
    expect(panel.text()).toContain('Inputs changed since fit_a ran')
  })

  it("folds the open tab's values away from its header, and remembers that", async () => {
    const view = {
      view: 'target', kind: 'target', model: { module_type: 'chain', version: 'v1' },
      fixed: [], waiting_for: [], stale: [],
      calibrated: [
        { model_name: 'p_mod_A', value: 2, from_step: 'fit_a' },
        { model_name: 'q_mod_C', value: 3, from_step: 'rest' },
      ],
    }
    const panel = mountPanel({ described, tabs, view })
    const hidden = (w) => (w.find('[data-testid="workflow-view-body"]').attributes('style') ?? '').includes('display: none')
    expect(panel.find('[data-testid="workflow-view-count"]').text()).toBe('· 2 values')
    expect(hidden(panel)).toBe(false)

    await panel.find('[data-testid="workflow-view-toggle"]').trigger('click')
    expect(hidden(panel)).toBe(true)
    expect(localStorage.getItem('cuflynx-workflow-view-open')).toBe('0')

    // a new panel (a reload) keeps it folded
    const again = mountPanel({ described, tabs, view })
    expect(hidden(again)).toBe(true)
    expect(again.find('[data-testid="workflow-view-toggle"]').attributes('aria-expanded')).toBe('false')
  })
})

describe('WorkflowPanel: selection steps', () => {
  const selectionTabs = [
    { id: 'left', kind: 'step', label: 'left', detail: 'selection · C', place: '',
      selection: 'runs as lin · base at C', missing: ['params_for_id'],
      calibrates: [], fixedFrom: [], priorsFrom: [] },
    { id: 'right', kind: 'step', label: 'right', detail: 'selection · D, E', place: '',
      selection: 'runs as the module array of D, E', missing: ['obs_data'],
      calibrates: [], fixedFrom: [], priorsFrom: [] },
    { id: 'target', kind: 'target', label: 'whole', detail: '' },
  ]

  it('says what each selection runs as', () => {
    const wrapper = mountPanel({ described, tabs: selectionTabs })
    expect(wrapper.find('[data-testid="workflow-selection-left"]').text()).toBe('runs as lin · base at C')
    expect(wrapper.find('[data-testid="workflow-selection-right"]').text()).toContain('D, E')
  })

  it("asks for a step's unset parameters in its protocol", async () => {
    const wrapper = mountPanel({ described, tabs: selectionTabs,
                                 unset: { step_id: 'left', names: ['C/x', 'C/y'] } })
    expect(wrapper.find('[data-testid="workflow-unset"]').text()).toContain('C/x, C/y')
    await wrapper.find('[data-testid="workflow-unset-edit"]').trigger('click')
    expect(wrapper.emitted('edit-input')[0][0]).toEqual(
      { stepId: 'left', role: 'obs_data', preselect: ['C/x', 'C/y'] })
  })

  it('offers a step without an input to create or open one, without opening its tab', async () => {
    const wrapper = mountPanel({ described, tabs: selectionTabs })
    expect(wrapper.find('[data-testid="workflow-missing-left-params_for_id"]').exists()).toBe(true)
    // params_for_id comes from a file; obs_data can also be made in the protocol editor
    expect(wrapper.find('[data-testid="workflow-create-left-params_for_id"]').exists()).toBe(false)
    await wrapper.find('[data-testid="workflow-create-right-obs_data"]').trigger('click')
    expect(wrapper.emitted('edit-input')[0][0]).toEqual({ stepId: 'right', role: 'obs_data', preselect: [] })
    expect(wrapper.emitted('select')).toBeUndefined()

    await wrapper.find('[data-testid="workflow-pick-left-params_for_id"]').trigger('click')
    const input = wrapper.find('[data-testid="workflow-input-file"]')
    // JSON is the form CA reads; a CSV is still offered, and converted by the server
    expect(input.attributes('accept').split(',')).toEqual(
      expect.arrayContaining(['.json', '.csv']))
    const file = new File(['vessel_name,param_name\n'], 'p.csv', { type: 'text/csv' })
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    expect(wrapper.emitted('pick-input')[0][0]).toEqual({ stepId: 'left', role: 'params_for_id', file })
    expect(wrapper.emitted('select')).toBeUndefined()
  })
})

describe('WorkflowPanel intro', () => {
  // jsdom computes no layout, so the rule is checked in the source: a flex
  // paragraph makes each inline piece (the <strong>, the <code>) its own column.
  it('lays the intro out as a paragraph, not a flex row', () => {
    // vitest runs from apps/web; jsdom's import.meta.url is not a file: URL.
    const src = fs.readFileSync('src/components/WorkflowPanel.vue', 'utf8')
    const style = src.slice(src.indexOf('<style'))
    const rules = [...style.matchAll(/([^{}]+)\{([^}]*)\}/g)]
    const intro = rules.filter(([, sel]) => sel.split(',').some((s) => s.trim() === '.wf-intro'))
    expect(intro.length).toBeGreaterThan(0)
    for (const [, , body] of intro) expect(body).not.toMatch(/display:\s*flex/)
  })

  it('writes the run location as prose until a working dir is set', () => {
    const runHint = (w) => w.findAll('.wf-hint').find((h) => h.text().startsWith('Runs go to'))
    const unset = runHint(mountPanel({ described: { loaded: false }, tabs: [] }))
    expect(unset.text()).toBe('Runs go to the working dir, once one is set.')
    expect(unset.find('code').exists()).toBe(false)
    const set = runHint(mountPanel({ described: { loaded: false }, tabs: [], workingDir: '/w' }))
    expect(set.findAll('code').map((c) => c.text())).toEqual([
      '/w/workflow/<name>/output', '/w/workflow/<name>-<code>/output'])
    expect(set.text()).toContain('opened from outside the working dir')
  })
})

describe('WorkflowPanel details toggle', () => {
  it('hides the explanatory text and paths until asked, and remembers the choice', async () => {
    localStorage.clear()
    const w = mount(WorkflowPanel, { props: { described }, global: { stubs } })
    expect(w.find('[data-testid="workflow-paths"]').exists()).toBe(false)
    await w.find('[data-testid="workflow-details-toggle"]').trigger('click')
    expect(w.find('[data-testid="workflow-paths"]').exists()).toBe(true)
    expect(localStorage.getItem('cuflynx-workflow-details')).toBe('1')
    await w.find('[data-testid="workflow-details-toggle"]').trigger('click')
    expect(w.find('[data-testid="workflow-paths"]').exists()).toBe(false)
    expect(localStorage.getItem('cuflynx-workflow-details')).toBe('0')
  })

  it('with nothing open, hides the intro until asked', async () => {
    localStorage.clear()
    const w = mount(WorkflowPanel, { props: { described: { loaded: false } }, global: { stubs } })
    expect(w.find('[data-testid="workflow-intro"]').exists()).toBe(false)
    await w.find('[data-testid="workflow-details-toggle"]').trigger('click')
    expect(w.find('[data-testid="workflow-intro"]').exists()).toBe(true)
  })
})

describe('WorkflowPanel description', () => {
  const withTextarea = {
    ...stubs,
    Textarea: {
      props: ['modelValue'],
      emits: ['update:modelValue'],
      template: '<textarea v-bind="$attrs" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
    },
  }
  const mountDesc = (props) => mount(WorkflowPanel, { props: { described, ...props }, global: { stubs: withTextarea } })
  const find = (w, id) => w.find(`[data-testid="workflow-description${id}"]`)

  it('is one line, with more and less when it overflows', async () => {
    // jsdom lays nothing out: make the clamped text taller than its box
    const height = vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(60)
    const client = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(18)
    try {
      const w = mountDesc({})
      await flushPromises()
      expect(find(w, '').text()).toContain('Description')
      expect(find(w, '-text').text()).toBe('A, then C')
      expect(find(w, '-text').classes()).toContain('clamped')
      await find(w, '-more').trigger('click')
      expect(find(w, '-text').classes()).not.toContain('clamped')
      expect(find(w, '-more').text()).toBe('less')
      await find(w, '-more').trigger('click')
      expect(find(w, '-text').classes()).toContain('clamped')
    } finally {
      height.mockRestore()
      client.mockRestore()
    }
  })

  it('offers no more when it fits, and no pencil unless editable', async () => {
    const w = mountDesc({})
    await flushPromises()
    expect(find(w, '-more').exists()).toBe(false)
    expect(find(w, '-edit-button').exists()).toBe(false)
  })

  it('saves an edit, trimmed, and closes the editor', async () => {
    const save = vi.fn(async () => '')
    const w = mountDesc({ saveDescription: save })
    await find(w, '-edit-button').trigger('click')
    expect(find(w, '-input').element.value).toBe('A, then C')
    await find(w, '-input').setValue('  A, then B, then C ')
    await find(w, '-save').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith('A, then B, then C')
    expect(find(w, '-edit').exists()).toBe(false)
  })

  it('keeps the editor open with the reason when the save is refused', async () => {
    const w = mountDesc({ saveDescription: vi.fn(async () => 'a step is running') })
    await find(w, '-edit-button').trigger('click')
    await find(w, '-save').trigger('click')
    await flushPromises()
    expect(find(w, '-error').text()).toBe('a step is running')
    expect(find(w, '-input').exists()).toBe(true)
  })

  it('cancels with Cancel or Esc, saving nothing', async () => {
    const save = vi.fn(async () => '')
    const w = mountDesc({ saveDescription: save })
    await find(w, '-edit-button').trigger('click')
    await find(w, '-cancel').trigger('click')
    expect(find(w, '-edit').exists()).toBe(false)
    await find(w, '-edit-button').trigger('click')
    await find(w, '-input').trigger('keydown', { key: 'Escape' })
    expect(find(w, '-edit').exists()).toBe(false)
    expect(save).not.toHaveBeenCalled()
  })

  it('is not editable while a run is going', () => {
    const w = mountDesc({ saveDescription: vi.fn(), jobState: 'running' })
    expect(find(w, '-edit-button').attributes('disabled')).toBeDefined()
    const busy = mountDesc({ saveDescription: vi.fn(), busy: true })
    expect(find(busy, '-edit-button').attributes('disabled')).toBeDefined()
  })

  it('offers Add a description only with the details shown', async () => {
    const none = { ...described, workflow: { workflow_name: 'chain_rest' } }
    const save = vi.fn(async () => '')
    localStorage.clear()
    const w = mountDesc({ described: none, saveDescription: save })
    expect(find(w, '').exists()).toBe(false)
    expect(find(w, '-add').exists()).toBe(false)
    await w.find('[data-testid="workflow-details-toggle"]').trigger('click')
    await find(w, '-add').trigger('click')
    await find(w, '-input').setValue('New one')
    await find(w, '-save').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith('New one')
  })
})

describe('WorkflowPanel: the model parameter set a workflow writes', () => {
  const setDescribed = (stale, complete = true, parameterisation = 'default', extra = {}) => ({
    ...described,
    path: `/lib/cell/parameterisations/${parameterisation}/cell_calibration_workflow.json`,
    status: { complete, steps: {} },
    parameter_set: {
      parameterisation, stale,
      parameters: `/lib/cell/parameterisations/${parameterisation}/${parameterisation}_parameters.json`,
      ...extra,
    },
  })
  const find = (w, id) => w.find(`[data-testid="workflow-parameter-set${id}"]`)
  const NO_RECORD = 'the parameter set default has no default_calibration.json: it was not written by the workflow'

  it("says why the default set is not the workflow's result, and saves a complete run as it", async () => {
    const save = vi.fn(async () => '')
    const w = mountPanel({ described: setDescribed([NO_RECORD]), tabs, saveParameterSet: save })
    expect(find(w, '').text()).toContain("The model's default set (default_parameters.json)")
    expect(find(w, '').text()).toContain(`is out of date: ${NO_RECORD}.`)
    expect(find(w, '-save').text()).toBe("Save this run as the model's default set")
    await find(w, '-save').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledOnce()
    // the workflow described again: the set is now its result
    await w.setProps({ described: setDescribed([]) })
    expect(find(w, '').exists()).toBe(false)
    // the file named as the notice names it
    expect(find(w, '-saved').text()).toBe(
      "Saved this run as the model's default set: default_parameters.json, with its calibration record.")
  })

  it('asks before replacing the files of a set, saying a hand-written record is lost', async () => {
    const save = vi.fn(async () => '')
    const replaces = ['/lib/cell/parameterisations/default/default_parameters.json',
      '/lib/cell/parameterisations/default/default_calibration.json']
    const w = mountPanel({
      described: setDescribed([NO_RECORD], true, 'default', { replaces, summary_only: true }),
      tabs, saveParameterSet: save,
    })
    await find(w, '-save').trigger('click')
    expect(save).not.toHaveBeenCalled()
    expect(find(w, '-confirm').text()).toContain(
      'Saving replaces default_parameters.json and default_calibration.json')
    expect(find(w, '-confirm').text()).toContain(
      'the calibration record default_calibration.json was written by hand, not by a workflow run, and is lost')
    await find(w, '-cancel').trigger('click')
    expect(find(w, '-confirm').exists()).toBe(false)
    expect(save).not.toHaveBeenCalled()
    await find(w, '-save').trigger('click')
    await find(w, '-replace').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith(true)
  })

  it('a second click on Save, or Replace once a run starts, overwrites nothing', async () => {
    const save = vi.fn(async () => '')
    const replaces = ['/lib/cell/parameterisations/default/default_parameters.json']
    const w = mountPanel({
      described: setDescribed([NO_RECORD], true, 'default', { replaces }), tabs, saveParameterSet: save,
    })
    await find(w, '-save').trigger('click')
    await find(w, '-save').trigger('click')
    await flushPromises()
    expect(save).not.toHaveBeenCalled()
    expect(find(w, '-save').attributes('disabled')).toBeDefined()
    await w.setProps({ jobState: 'running' })
    expect(find(w, '-replace').attributes('disabled')).toBeDefined()
    await find(w, '-replace').trigger('click')
    await flushPromises()
    expect(save).not.toHaveBeenCalled()
  })

  it('saves without asking when the set has no files yet', async () => {
    const save = vi.fn(async () => '')
    const w = mountPanel({ described: setDescribed([NO_RECORD], true, 'default', { replaces: [] }), tabs, saveParameterSet: save })
    await find(w, '-save').trigger('click')
    await flushPromises()
    expect(find(w, '-confirm').exists()).toBe(false)
    expect(save).toHaveBeenCalledWith(false)
  })

  it('waits for a complete run, and for a running one to finish', async () => {
    const w = mountPanel({ described: setDescribed([NO_RECORD], false), tabs, saveParameterSet: vi.fn() })
    expect(find(w, '-save').attributes('disabled')).toBeDefined()
    expect(find(w, '-save').attributes('title')).toContain('Run every step first')
    await w.setProps({ described: setDescribed([NO_RECORD], true), jobState: 'running' })
    expect(find(w, '-save').attributes('disabled')).toBeDefined()
    await w.setProps({ jobState: 'done' })
    expect(find(w, '-save').attributes('disabled')).toBeUndefined()
  })

  it('names another set by its folder and lists at most three reasons', () => {
    const stale = ['a.json changed', 'b.json changed', 'c.json added', 'd.json removed', 'e.json added']
    const w = mountPanel({ described: setDescribed(stale, true, 'rat'), tabs, saveParameterSet: vi.fn() })
    expect(find(w, '-save').text()).toBe("Save this run as the model's rat set")
    expect(find(w, '').text()).toContain('a.json changed; b.json changed; c.json added; 2 more.')
  })

  it("shows libcuflynx's refusal and nothing for a current set or another workflow", async () => {
    const w = mountPanel({
      described: setDescribed([NO_RECORD]), tabs,
      saveParameterSet: vi.fn(async () => 'steps rest have no current result'),
    })
    await find(w, '-save').trigger('click')
    await flushPromises()
    expect(find(w, '-error').text()).toBe('steps rest have no current result')
    expect(find(w, '-saved').exists()).toBe(false)
    await w.setProps({ described: setDescribed([]) })
    expect(find(w, '').exists()).toBe(false)
    await w.setProps({ described })
    expect(find(w, '').exists()).toBe(false)
  })
})
