import { describe, it, expect, vi, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

vi.mock('../lib/api', () => ({
  getObsDataOptions: vi.fn(),
  scanDatasets: vi.fn(),
  startObsExtract: vi.fn(),
  getObsExtractStatus: vi.fn(),
  cancelObsExtract: vi.fn(),
  saveObsExtractConfig: vi.fn(),
  loadObsExtractConfig: vi.fn(),
  previewObsExtract: vi.fn(),
  listDir: vi.fn(async () => ({ path: '/', parent: null, entries: [] })),
  makeDir: vi.fn(),
}))

import {
  loadObsExtractConfig,
  getObsDataOptions,
  scanDatasets,
  startObsExtract,
  getObsExtractStatus,
  saveObsExtractConfig,
  previewObsExtract,
} from '../lib/api'
import AddFromDatasetDialog from './AddFromDatasetDialog.vue'

const DialogStub = {
  props: ['visible'],
  template: '<div v-if="visible"><slot/><slot name="footer"/></div>',
}
const ButtonStub = {
  props: ['label', 'disabled'],
  emits: ['click'],
  template: '<button :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>',
}
const MessageStub = { template: '<div><slot/></div>' }
const SelectStub = {
  props: ['modelValue', 'options'],
  emits: ['update:modelValue'],
  template:
    '<select :value="modelValue" @change="$emit(\'update:modelValue\', $event.target.value)">' +
    '<option v-for="o in options" :key="o" :value="o">{{ o }}</option></select>',
}
const stubs = {
  Dialog: DialogStub,
  Button: ButtonStub,
  Message: MessageStub,
  SearchableSelect: SelectStub,
  FileBrowserDialog: true,
}

const SCAN = {
  root: '/data/Wistar',
  datasets: [
    {
      path: '/data/Wistar/4AP/a.1.Kv-90.1.wcp', case_name: '4AP_a.1.Kv-90.1.wcp',
      protocol: '4AP', subprotocol: 'Kv-90', format: 'wcp', readable: true,
      sweep_count: 4, channels: [], needs: [],
    },
    {
      path: '/data/Wistar/4AP/b.1.Kv-90.1.wcp', case_name: '4AP_b.1.Kv-90.1.wcp',
      protocol: '4AP', subprotocol: 'Kv-90', format: 'wcp', readable: false,
      error: 'neither reader could open it', needs: [],
    },
  ],
  groups: [{ group: '4AP|Kv-90', protocol: '4AP', subprotocol: 'Kv-90', n_datasets: 2 }],
  warnings: ['1 of 2 file(s) could not be read; see each row for the reason.'],
  suggested_binding: { current_command_param: 'soma_SN/I_in' },
}

const OPTIONS = {
  operations: ['max_in_range', 'calc_spike_count_windowed', 'first_peak_time'],
  operation_kwargs_schema: {
    // No `_in_range` suffix, but it takes the fractions -- the case a name rule misses.
    calc_spike_count_windowed: [
      { name: 'start_frac' }, { name: 'end_frac' }, { name: 'spike_min_thresh' },
    ],
    max_in_range: [{ name: 'start_frac' }, { name: 'end_frac' }],
    first_peak_time: [{ name: 'spike_min_thresh' }],
  },
}

beforeEach(() => {
  vi.clearAllMocks()
  getObsDataOptions.mockResolvedValue(OPTIONS)
  scanDatasets.mockResolvedValue(SCAN)
})

async function mounted(props = {}) {
  const wrapper = mount(AddFromDatasetDialog, {
    props: {
      visible: true, modelId: 'm1', workingDir: '/out',
      modelVariables: {
        all_names: ['soma_SN/I_in', 'soma_SN/V_sensed'],
        params: ['soma_SN/I_in'],
      },
      ...props,
    },
    global: { stubs },
  })
  await flushPromises()
  return wrapper
}

async function scanned() {
  const wrapper = await mounted()
  await wrapper.find('[data-testid="obsx-root"]').setValue('/data/Wistar')
  await wrapper.find('[data-testid="obsx-scan"]').trigger('click')
  await flushPromises()
  return wrapper
}

describe('AddFromDatasetDialog', () => {
  it('scans a folder and groups what it finds', async () => {
    const wrapper = await scanned()
    expect(scanDatasets).toHaveBeenCalledWith(
      expect.objectContaining({ root: '/data/Wistar', model_id: 'm1' }),
    )
    expect(wrapper.findAll('[data-testid="obsx-group"]').length).toBe(1)
    expect(wrapper.text()).toContain('4AP|Kv-90')
  })

  it('surfaces a scan warning rather than hiding it', async () => {
    const wrapper = await scanned()
    expect(wrapper.find('[data-testid="obsx-scan-warning"]').text()).toContain(
      'could not be read',
    )
  })

  it('marks a file neither reader could open', async () => {
    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-group-used"]').setValue(true)
    await wrapper.find('.obsx-group-name').trigger('click')
    const bad = wrapper.find('[data-testid="obsx-dataset-error"]')
    expect(bad.text()).toBe('unreadable')
    expect(bad.attributes('title')).toContain('neither reader')
  })

  it('ticking a group selects its recordings', async () => {
    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-group-used"]').setValue(true)
    await wrapper.find('.obsx-group-name').trigger('click')
    const boxes = wrapper.findAll('[data-testid="obsx-dataset-used"]')
    expect(boxes.length).toBe(2)
    expect(boxes.every((b) => b.element.checked)).toBe(true)
  })

  it('offers a range only when the operation actually takes one', async () => {
    // The regression: `calc_spike_count_windowed` has no `_in_range` suffix but
    // does take start_frac/end_frac, so a name rule would deny it a range and
    // silently apply the defaults.
    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-group-used"]').setValue(true)
    await wrapper.find('.obsx-group-name').trigger('click')
    await wrapper.find('[data-testid="obsx-feature-add"]').trigger('click')
    expect(wrapper.find('[data-testid="obsx-range-start"]').exists()).toBe(true)

    await wrapper.find('[data-testid="obsx-feature-op"]').setValue('calc_spike_count_windowed')
    expect(wrapper.find('[data-testid="obsx-range-start"]').exists()).toBe(true)

    await wrapper.find('[data-testid="obsx-feature-op"]').setValue('first_peak_time')
    expect(wrapper.find('[data-testid="obsx-range-start"]').exists()).toBe(false)
  })

  it('renders a kwarg input per schema entry, minus the range ones', async () => {
    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-group-used"]').setValue(true)
    await wrapper.find('.obsx-group-name').trigger('click')
    await wrapper.find('[data-testid="obsx-feature-add"]').trigger('click')
    await wrapper.find('[data-testid="obsx-feature-op"]').setValue('calc_spike_count_windowed')
    expect(wrapper.find('[data-testid="obsx-kwarg-spike_min_thresh"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="obsx-kwarg-start_frac"]').exists()).toBe(false)
  })

  it('will not extract until every unit is confirmed', async () => {
    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-group-used"]').setValue(true)
    await wrapper.find('.obsx-group-name').trigger('click')
    await wrapper.find('[data-testid="obsx-feature-add"]').trigger('click')

    expect(wrapper.find('[data-testid="obsx-extract"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="obsx-unit-block"]').text()).toContain('max_in_range')

    await wrapper.find('[data-testid="obsx-feature-unit-confirm"]').setValue(true)
    expect(wrapper.find('[data-testid="obsx-extract"]').attributes('disabled')).toBeUndefined()
  })

  it('cannot extract with nothing selected', async () => {
    const wrapper = await scanned()
    expect(wrapper.find('[data-testid="obsx-extract"]').attributes('disabled')).toBeDefined()
  })

  it('runs the job, polls it, and emits what it produced', async () => {
    startObsExtract.mockResolvedValue({ job_id: 'j1' })
    getObsExtractStatus
      .mockResolvedValueOnce({
        state: 'running', lines: ['[info] extracting'], next_offset: 1, result: null,
        error: '', warning: '',
      })
      .mockResolvedValueOnce({
        state: 'done', lines: ['[info] 4 data item(s)'], next_offset: 2, error: '',
        warning: '',
        result: {
          obs_data: { protocol_info: {}, data_items: [{ data_item_name: 'a' }] },
          n_data_items: 1, n_prediction_items: 2, n_experiments: 1,
          config_path: '/out/c.json', tex_path: '/out/r.tex', pdf_path: null, warnings: [],
        },
      })

    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-group-used"]').setValue(true)
    await wrapper.find('.obsx-group-name').trigger('click')
    await wrapper.find('[data-testid="obsx-feature-add"]').trigger('click')
    await wrapper.find('[data-testid="obsx-feature-unit-confirm"]').setValue(true)
    await wrapper.find('[data-testid="obsx-extract"]').trigger('click')
    // The store polls on a 1 s timer, so allow more than waitFor's default.
    await vi.waitFor(() => expect(wrapper.emitted('extracted')).toBeTruthy(), {
      timeout: 5000,
    })

    const payload = wrapper.emitted('extracted')[0][0]
    expect(payload.obsData.data_items).toHaveLength(1)
    expect(payload.texPath).toBe('/out/r.tex')
    // Validation recordings are held out, and the summary says how many.
    await flushPromises()
    const summary = wrapper.find('[data-testid="obsx-result"]').text()
    expect(summary).toContain('1 data item(s)')
    expect(summary).toContain('2 held-out prediction')
  })

  it('saves the config to the working dir', async () => {
    saveObsExtractConfig.mockResolvedValue({ path: '/out/obs_extraction_config.json' })
    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-save-config"]').trigger('click')
    await flushPromises()
    expect(saveObsExtractConfig).toHaveBeenCalledWith(
      expect.objectContaining({ source: expect.objectContaining({ root: '/data/Wistar' }) }),
      { workingDir: '/out' },
    )
    expect(wrapper.find('[data-testid="obsx-saved"]').text()).toContain('/out/')
  })

  it('opens a saved config picked in Browse, and a folder picked there', async () => {
    const wrapper = await scanned()
    const saved = {
      source: { root: '/data/Wistar' },
      model_binding: { current_command_scale: 0.001 },
      subprotocols: { 'Other|Currentsteps': { used: false, input: 'current', features: [] } },
      datasets: [],
    }
    loadObsExtractConfig.mockResolvedValue({ config: saved, path: '/w/rat.json' })
    const browser = wrapper.findComponent({ name: 'FileBrowserDialog' })
    expect(browser.props('mode')).toBe('any')
    browser.vm.$emit('select', '/w/rat.json')
    await flushPromises()
    expect(loadObsExtractConfig).toHaveBeenCalledWith('/w/rat.json')
    expect(wrapper.find('[data-testid="obsx-current-scale"]').element.value).toBe('0.001')
    browser.vm.$emit('select-dir', '/data/other')
    await flushPromises()
    expect(wrapper.find('[data-testid="obsx-root"]').element.value).toBe('/data/other')
  })

  it('names the sweeps a recording lacks once a saved config is open, keeping the config', async () => {
    const wrapper = await scanned()
    const saved = (sweeps) => ({
      source: { root: '/data/Wistar' }, model_binding: {},
      subprotocols: { '4AP|Kv-90': { used: true, input: 'current', features: [] } },
      datasets: [{ case_name: '4AP_a.1.Kv-90.1.wcp', protocol: '4AP', subprotocol: 'Kv-90',
        used: true, sweep_indices: sweeps }],
    })
    loadObsExtractConfig.mockResolvedValue({ config: saved([1, 40]), path: '/w/rat.json' })
    let finish
    scanDatasets.mockReturnValueOnce(new Promise((resolve) => { finish = resolve }))
    wrapper.findComponent({ name: 'FileBrowserDialog' }).vm.$emit('select', '/w/rat.json')
    await flushPromises()
    // a run started now would be marked idle by the end of the scan
    expect(wrapper.find('[data-testid="obsx-extract"]').attributes('disabled')).toBeDefined()
    finish(SCAN)
    await flushPromises()
    expect(wrapper.find('[data-testid="obsx-extract"]').attributes('disabled')).toBeUndefined()
    await wrapper.find('.obsx-group-name').trigger('click')
    expect(wrapper.find('[data-testid="obsx-dataset-sweeps-missing"]').text())
      .toContain('no sweep 40')
    saveObsExtractConfig.mockResolvedValue({ path: '/out/c.json' })
    await wrapper.find('[data-testid="obsx-save-config"]').trigger('click')
    await flushPromises()
    expect(saveObsExtractConfig.mock.lastCall[0].datasets).toHaveLength(1)
  })

  it('shows the current scale the extraction uses, and saves a changed one', async () => {
    saveObsExtractConfig.mockResolvedValue({ path: '/out/c.json' })
    const wrapper = await scanned()
    const scale = wrapper.find('[data-testid="obsx-current-scale"]')
    expect(scale.element.value).toBe('-0.001')
    await scale.setValue('0.001')
    await scale.trigger('change')
    await wrapper.find('[data-testid="obsx-save-config"]').trigger('click')
    await flushPromises()
    expect(saveObsExtractConfig.mock.lastCall[0].model_binding.current_command_scale).toBe(0.001)
    scale.element.value = '' // what a number field reads while only "-" is typed
    await scale.trigger('input')
    expect(scale.element.value).toBe('')
    await scale.trigger('change')
    expect(scale.element.value).toBe('-0.001')
  })

  it("sets one recording's role and sweeps apart from its group's", async () => {
    saveObsExtractConfig.mockResolvedValue({ path: '/out/c.json' })
    const wrapper = await openGroup()
    const row = wrapper.find('[data-testid="obsx-dataset-row"]')
    await row.find('[data-testid="obsx-dataset-role"]').setValue('validation')
    await row.find('[data-testid="obsx-dataset-sweeps"]').setValue('1, 5, 13')
    await wrapper.find('[data-testid="obsx-save-config"]').trigger('click')
    await flushPromises()
    const [first, second] = saveObsExtractConfig.mock.lastCall[0].datasets
    expect([first.study_role, first.sweep_indices]).toEqual(['validation', [1, 5, 13]])
    expect([second.study_role, second.sweep_indices]).toEqual([null, null])
    await row.find('[data-testid="obsx-dataset-role"]').setValue('')
    await row.find('[data-testid="obsx-dataset-sweeps"]').setValue('')
    expect([first.study_role, first.sweep_indices]).toEqual([null, null])
  })

  it('reads a range of sweeps, takes each once, and names those the recording lacks', async () => {
    const wrapper = await openGroup()
    const row = wrapper.find('[data-testid="obsx-dataset-row"]')
    const sweeps = row.find('[data-testid="obsx-dataset-sweeps"]')
    await sweeps.setValue('1-3, 2, 2, 0')
    expect(sweeps.element.value).toBe('0, 1, 2, 3')
    expect(row.find('[data-testid="obsx-dataset-sweeps-missing"]').exists()).toBe(false)
    await sweeps.setValue('3 - 5')
    expect(sweeps.element.value).toBe('3, 4, 5')
    expect(row.find('[data-testid="obsx-dataset-sweeps-missing"]').text())
      .toContain('no sweep 4, 5')
  })

  it('shows the reason a save was refused', async () => {
    saveObsExtractConfig.mockRejectedValue({ response: { data: { detail: "unknown key 'uzed'" } } })
    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-save-config"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="obsx-error"]').text()).toContain('uzed')
  })

  it('a rescan keeps the selections already made', async () => {
    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-group-used"]').setValue(true)
    await wrapper.find('[data-testid="obsx-scan"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="obsx-group-used"]').element.checked).toBe(true)
  })

  it('reports a failed scan', async () => {
    scanDatasets.mockRejectedValue({ response: { data: { detail: 'not a directory' } } })
    const wrapper = await mounted()
    await wrapper.find('[data-testid="obsx-root"]').setValue('/nope')
    await wrapper.find('[data-testid="obsx-scan"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="obsx-error"]').text()).toContain('not a directory')
  })

  async function savedConfig(wrapper) {
    saveObsExtractConfig.mockResolvedValue({ path: '/out/c.json' })
    await wrapper.find('[data-testid="obsx-save-config"]').trigger('click')
    await flushPromises()
    return saveObsExtractConfig.mock.calls.at(-1)[0]
  }

  async function openGroup() {
    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-group-used"]').setValue(true)
    await wrapper.find('.obsx-group-name').trigger('click')
    return wrapper
  }

  it('writes a data modifier into the config, and removes it again', async () => {
    const wrapper = await scanned()
    await wrapper.find('[data-testid="obsx-modifier-add"]').trigger('click')
    await wrapper.find('[data-testid="obsx-modifier-name"]').setValue('liquid_junction_potential')
    await wrapper.find('[data-testid="obsx-modifier-expr"]').setValue('X - 16.9')
    expect((await savedConfig(wrapper)).data_modifiers).toEqual([
      { name: 'liquid_junction_potential', target: 'voltage', modifier: 'X - 16.9' },
    ])
    await wrapper.find('[data-testid="obsx-modifier"] button').trigger('click')
    expect((await savedConfig(wrapper)).data_modifiers).toEqual([])
  })

  it('writes a group\'s plot window, empty meaning the whole trace', async () => {
    const wrapper = await openGroup()
    await wrapper.find('[data-testid="obsx-time-start"]').setValue('0.005')
    await wrapper.find('[data-testid="obsx-time-end"]').setValue('0.04')
    let group = (await savedConfig(wrapper)).subprotocols['4AP|Kv-90']
    expect(group.plot_time_window).toEqual({ time_start: 0.005, time_end: 0.04 })
    await wrapper.find('[data-testid="obsx-time-end"]').setValue('')
    group = (await savedConfig(wrapper)).subprotocols['4AP|Kv-90']
    expect(group.plot_time_window).toEqual({ time_start: 0.005, time_end: null })
  })

  it('previews a recording with the unsaved config, and a second click hides it', async () => {
    previewObsExtract.mockResolvedValue({
      png: 'AAAA', window: { detected: true, t_start: 0.01, t_stop: 0.5 },
      ranges: [], notes: ['applied liquid_junction_potential'],
    })
    const wrapper = await openGroup()
    const preview = () => wrapper.find('[data-testid="obsx-dataset-row"] [data-testid="obsx-preview"]')
    await preview().trigger('click')
    await flushPromises()
    expect(previewObsExtract).toHaveBeenCalledWith(
      expect.objectContaining({ source: expect.objectContaining({ root: '/data/Wistar' }) }),
      '4AP_a.1.Kv-90.1.wcp',
    )
    expect(wrapper.find('[data-testid="obsx-preview-img"]').attributes('src'))
      .toBe('data:image/png;base64,AAAA')
    expect(wrapper.find('[data-testid="obsx-preview-panel"]').text())
      .toContain('applied liquid_junction_potential')
    await preview().trigger('click')
    expect(wrapper.find('[data-testid="obsx-preview-panel"]').exists()).toBe(false)
  })

  it('shows why a preview failed', async () => {
    previewObsExtract.mockRejectedValue({ response: { data: { detail: 'no such recording' } } })
    const wrapper = await openGroup()
    await wrapper.find('[data-testid="obsx-preview"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="obsx-preview-panel"]').text()).toContain('no such recording')
  })

  it('offers the recorded sweep as a series feature, weighted 0', async () => {
    const wrapper = await openGroup()
    await wrapper.find('[data-testid="obsx-feature-add"]').trigger('click')
    const op = wrapper.find('[data-testid="obsx-feature-op"]')
    expect(op.findAll('option').map((o) => o.text())[0]).toBe('series')
    await op.setValue('series')
    let [feature] = (await savedConfig(wrapper)).subprotocols['4AP|Kv-90'].features
    expect(feature).toMatchObject({ operation: 'series', weight: 0 })
    await op.setValue('max_in_range')
    ;[feature] = (await savedConfig(wrapper)).subprotocols['4AP|Kv-90'].features
    expect(feature).toMatchObject({ operation: 'max_in_range', weight: 1 })
  })

  it('offers the names a variable is connected under for binding', async () => {
    const wrapper = await mounted({
      modelVariables: {
        all_names: ['parameters/set_V_soma', 'soma_module/V_sensed'],
        params: ['parameters/set_V_soma'],
        aliases: { 'soma/set_V': 'parameters/set_V_soma', 'soma/V_sensed': 'soma_module/V_sensed' },
      },
    })
    await wrapper.find('[data-testid="obsx-root"]').setValue('/data/Wistar')
    await wrapper.find('[data-testid="obsx-scan"]').trigger('click')
    await flushPromises()
    const options = (role) => wrapper.find(`[data-testid="obsx-binding-${role}"]`)
      .findAll('option').map((o) => o.text())
    expect(options('clamp_mode_param')).toEqual(['parameters/set_V_soma', 'soma/set_V'])
    expect(options('measured_voltage_variable')).toContain('soma/V_sensed')
  })

  // A feature's spread and weight, the parameter a group's recordings were made
  // with, the stimulus threshold, and where the data came from.

  async function withFeature(props = {}) {
    saveObsExtractConfig.mockResolvedValue({ path: '/out/c.json' })
    const wrapper = await mounted(props)
    await wrapper.find('[data-testid="obsx-root"]').setValue('/data/Wistar')
    await wrapper.find('[data-testid="obsx-scan"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="obsx-group-used"]').setValue(true)
    await wrapper.find('.obsx-group-name').trigger('click')
    await wrapper.find('[data-testid="obsx-feature-add"]').trigger('click')
    return wrapper
  }

  async function savedConfig(wrapper) {
    await wrapper.find('[data-testid="obsx-save-config"]').trigger('click')
    await flushPromises()
    return saveObsExtractConfig.mock.lastCall[0]
  }

  it("keeps a feature's spread in its own unit, and its weight", async () => {
    const wrapper = await withFeature()
    const mode = wrapper.find('[data-testid="obsx-feature-std-mode"]')
    expect(mode.element.value).toBe('fraction')
    await mode.setValue('absolute')
    const std = wrapper.find('[data-testid="obsx-feature-std"]')
    std.element.value = '5'
    await std.trigger('change')
    const weight = wrapper.find('[data-testid="obsx-feature-weight"]')
    weight.element.value = '0'
    await weight.trigger('change')

    const [feature] = (await savedConfig(wrapper)).subprotocols['4AP|Kv-90'].features
    expect(feature.std).toEqual({ mode: 'absolute', value: 5 })
    expect(feature.weight).toBe(0)
  })

  it('does not take a negative weight, which would reward a bad fit', async () => {
    const wrapper = await withFeature()
    const weight = wrapper.find('[data-testid="obsx-feature-weight"]')
    weight.element.value = '-2'
    await weight.trigger('change')
    expect(weight.element.value).toBe('1')
    const [feature] = (await savedConfig(wrapper)).subprotocols['4AP|Kv-90'].features
    expect(feature.weight).toBe(1)
  })

  it('a spread left empty goes back to the default for its mode', async () => {
    const wrapper = await withFeature()
    const std = wrapper.find('[data-testid="obsx-feature-std"]')
    expect(std.element.value).toBe('0.1')
    await wrapper.find('[data-testid="obsx-feature-std-mode"]').setValue('absolute')
    std.element.value = ''
    await std.trigger('change')
    expect(std.element.value).toBe('1')
  })

  it("does not carry a spread's value into the other mode, nor accept zero", async () => {
    const wrapper = await withFeature()
    const mode = wrapper.find('[data-testid="obsx-feature-std-mode"]')
    const std = wrapper.find('[data-testid="obsx-feature-std"]')
    await mode.setValue('absolute')
    std.element.value = '5'
    await std.trigger('change')
    await mode.setValue('fraction')
    expect(std.element.value).toBe('0.1')
    std.element.value = '0'
    await std.trigger('change')
    const [feature] = (await savedConfig(wrapper)).subprotocols['4AP|Kv-90'].features
    expect(feature.std).toEqual({ mode: 'fraction', value: 0.1 })
  })

  it("sets the parameter a group's recordings were all made with", async () => {
    const wrapper = await withFeature({
      modelVariables: {
        all_names: ['soma_SN/I_in', 'soma_SN/alpha_PTX3'],
        params: ['soma_SN/I_in', 'soma_SN/alpha_PTX3'],
      },
    })
    expect(wrapper.find('[data-testid="obsx-group-param-pre"]').exists()).toBe(false)
    await wrapper.find('[data-testid="obsx-group-modulated"]').setValue('soma_SN/alpha_PTX3')
    // Held at the drug's value throughout, which is what a recording made in a
    // drug is: the same before the step and during it.
    const pre = wrapper.find('[data-testid="obsx-group-param-pre"]')
    pre.element.value = '0.3'
    await pre.trigger('change')
    const stim = wrapper.find('[data-testid="obsx-group-param-stim"]')
    stim.element.value = '0.3'
    await stim.trigger('change')

    const group = (await savedConfig(wrapper)).subprotocols['4AP|Kv-90']
    expect(group.modulated_parameter).toBe('soma_SN/alpha_PTX3')
    expect([group.param_pre_value, group.param_stim_value]).toEqual([0.3, 0.3])
  })

  it("does not give another parameter the last one's values", async () => {
    const wrapper = await withFeature({
      modelVariables: { all_names: ['soma_SN/g_Kv1_5', 'soma_SN/g_Na'],
        params: ['soma_SN/g_Kv1_5', 'soma_SN/g_Na'] },
    })
    const picker = wrapper.find('[data-testid="obsx-group-modulated"]')
    await picker.setValue('soma_SN/g_Kv1_5')
    const pre = wrapper.find('[data-testid="obsx-group-param-pre"]')
    pre.element.value = '0.02'
    await pre.trigger('change')
    await picker.setValue('soma_SN/g_Kv1_5')
    expect(pre.element.value).toBe('0.02')
    await picker.setValue('soma_SN/g_Na')
    expect(wrapper.find('[data-testid="obsx-group-param-pre"]').element.value).toBe('')
    const group = (await savedConfig(wrapper)).subprotocols['4AP|Kv-90']
    expect([group.param_pre_value, group.param_stim_value]).toEqual(['auto', 'auto'])
  })

  it('shows the stimulus thresholds at their defaults and keeps a lower one', async () => {
    const wrapper = await withFeature()
    const current = wrapper.find('[data-testid="obsx-stim-current"]')
    expect(current.element.value).toBe('10')
    expect(wrapper.find('[data-testid="obsx-stim-voltage"]').element.value).toBe('5')
    // Below the smallest step, or that step is never found.
    current.element.value = '7'
    await current.trigger('change')
    expect((await savedConfig(wrapper)).preprocess.stim_detect)
      .toEqual({ current_threshold: 7, voltage_threshold: 5 })
  })

  it('says when nothing records where the data came from, and keeps what is typed', async () => {
    const wrapper = await withFeature()
    expect(wrapper.find('[data-testid="obsx-provenance-missing"]').exists()).toBe(true)
    await wrapper.find('[data-testid="obsx-provenance-source"]')
      .setValue('Smith (2020), Wistar patch-clamp recordings')
    await wrapper.find('[data-testid="obsx-provenance-species"]').setValue('rat (Wistar)')
    expect(wrapper.find('[data-testid="obsx-provenance-missing"]').exists()).toBe(false)
    // Not a bar to extracting: unpublished recordings are a user's own.
    expect(wrapper.find('[data-testid="obsx-extract"]').attributes('disabled')).toBeDefined()
    await wrapper.find('[data-testid="obsx-feature-unit-confirm"]').setValue(true)
    expect(wrapper.find('[data-testid="obsx-extract"]').attributes('disabled')).toBeUndefined()

    const provenance = (await savedConfig(wrapper)).provenance
    expect(provenance.source_text).toBe('Smith (2020), Wistar patch-clamp recordings')
    expect(provenance.species).toBe('rat (Wistar)')
  })
})

const FLOW_SCAN = {
  root: '/data/flow',
  datasets: [{
    path: '/data/flow/flow/a.1.Steps.1.csv', case_name: 'flow_a.1.Steps.1.csv',
    protocol: 'flow', subprotocol: 'Steps', format: 'csv', readable: true, sweep_count: 3,
    needs: [],
    channels: [
      { index: 0, name: 'inflow_mL_per_s', unit: 'mL/s', role: null, role_source: '' },
      { index: 1, name: 'pressure_mmHg', unit: 'mmHg', role: null, role_source: '' },
    ],
  }],
  groups: [{ group: 'flow|Steps', protocol: 'flow', subprotocol: 'Steps', n_datasets: 1 }],
  warnings: [],
  suggested_channels: {
    commands: { inflow_mL_per_s: 'vessel/inflow' }, measured: { pressure_mmHg: 'vessel/pressure' },
  },
}
const FLOW_VARIABLES = {
  all_names: ['vessel/inflow', 'vessel/R', 'vessel/pressure'],
  params: ['vessel/inflow', 'vessel/R'],
}

async function flowScanned(scan = FLOW_SCAN) {
  scanDatasets.mockResolvedValue(scan)
  const wrapper = await mounted({ modelVariables: FLOW_VARIABLES })
  await wrapper.find('[data-testid="obsx-root"]').setValue('/data/flow')
  await wrapper.find('[data-testid="obsx-scan"]').trigger('click')
  await flushPromises()
  return wrapper
}

describe('AddFromDatasetDialog: general channels', () => {
  it('reads a recording without voltage and current as a command group', async () => {
    const wrapper = await flowScanned()
    const input = wrapper.find('[data-testid="obsx-group-input"]')
    expect(input.element.value).toBe('command')
    expect(input.findAll('option').map((o) => o.element.value)).toEqual(['command'])
    expect(wrapper.find('[data-testid="obsx-group-command"]').element.value).toBe('inflow_mL_per_s')
  })

  it('binds each channel, pre-filled from the suggestion, and hides the clamp roles', async () => {
    const wrapper = await flowScanned()
    expect(wrapper.find('[data-testid="obsx-binding-clamp_mode_param"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="obsx-cmd-inflow_mL_per_s"]').element.value).toBe('vessel/inflow')
    const meas = wrapper.find('[data-testid="obsx-meas-pressure_mmHg"]')
    expect(meas.element.value).toBe('vessel/pressure')
    // A command takes only parameters; a measurement any variable.
    expect(wrapper.find('[data-testid="obsx-cmd-inflow_mL_per_s"]').findAll('option')
      .map((o) => o.text())).toEqual(['vessel/inflow', 'vessel/R'])
    expect(meas.findAll('option').map((o) => o.text())).toContain('vessel/pressure')
  })

  it('moving the command to another channel unbinds it as a measurement', async () => {
    const wrapper = await flowScanned()
    await wrapper.find('[data-testid="obsx-group-command"]').setValue('pressure_mmHg')
    expect(wrapper.find('[data-testid="obsx-cmd-pressure_mmHg"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="obsx-meas-inflow_mL_per_s"]').exists()).toBe(true)
    await wrapper.find('[data-testid="obsx-save-config"]').trigger('click')
    await flushPromises()
    const binding = saveObsExtractConfig.mock.calls[0][0].model_binding
    expect(binding.measured.pressure_mmHg).toBeUndefined()
    expect(binding.commands.inflow_mL_per_s).toBeUndefined()
  })

  it('a feature names the channel it measures', async () => {
    const wrapper = await flowScanned()
    await wrapper.find('.obsx-group-name').trigger('click')
    await wrapper.find('[data-testid="obsx-feature-add"]').trigger('click')
    const select = wrapper.find('[data-testid="obsx-feature-channel"]')
    expect(select.findAll('option').map((o) => o.element.value)).toEqual(['', 'pressure_mmHg'])
    await select.setValue('pressure_mmHg')
    await wrapper.find('[data-testid="obsx-save-config"]').trigger('click')
    await flushPromises()
    const cfg = saveObsExtractConfig.mock.calls[0][0]
    expect(cfg.subprotocols['flow|Steps'].features[0].channel).toBe('pressure_mmHg')
  })

  it('a patch-clamp group keeps the clamp choices', async () => {
    const scan = JSON.parse(JSON.stringify(FLOW_SCAN))
    scan.datasets[0].channels = [
      { index: 0, name: 'Vm', unit: 'mV', role: 'voltage', role_source: 'name' },
      { index: 1, name: 'Im', unit: 'pA', role: 'current', role_source: 'name' },
    ]
    const wrapper = await flowScanned(scan)
    const input = wrapper.find('[data-testid="obsx-group-input"]')
    expect(input.element.value).toBe('current')
    expect(input.findAll('option').map((o) => o.element.value))
      .toEqual(['current', 'voltage', 'command'])
    expect(wrapper.find('[data-testid="obsx-binding-clamp_mode_param"]').exists()).toBe(true)
  })

  it('a file read by position says so, and Swap rescans it the other way round', async () => {
    const scan = JSON.parse(JSON.stringify(FLOW_SCAN))
    scan.datasets[0].channels = [
      { index: 0, name: 'Vm', unit: '', role: 'voltage', role_source: 'position' },
      { index: 1, name: 'Im', unit: '', role: 'current', role_source: 'position' },
    ]
    const wrapper = await flowScanned(scan)
    await wrapper.find('.obsx-group-name').trigger('click')
    expect(wrapper.find('[data-testid="obsx-dataset-channels"]').text())
      .toBe('Vm (voltage, by position), Im (current, by position)')
    expect(wrapper.find('[data-testid="obsx-dataset-positional"]').exists()).toBe(true)
    await wrapper.find('[data-testid="obsx-dataset-swap"]').trigger('click')
    await flushPromises()
    expect(scanDatasets).toHaveBeenCalledTimes(2)
    expect(scanDatasets.mock.calls[1][0].reader_opts).toEqual({
      'flow_a.1.Steps.1.csv': { channels: ['Im', 'Vm'] },
    })
  })
})
