import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('../lib/api', () => ({
  getWorkflowEdge: vi.fn(),
  errorMessage: (e) => String(e?.message ?? e),
}))

import { getWorkflowEdge } from '../lib/api'
import WorkflowEdgeDetail from './WorkflowEdgeDetail.vue'

const DialogStub = {
  props: ['visible', 'header'],
  template: '<div v-if="visible"><h2>{{ header }}</h2><slot /></div>',
}
const mountIt = (props) => mount(WorkflowEdgeDetail, { props, global: { stubs: { Dialog: DialogStub } } })

describe('WorkflowEdgeDetail', () => {
  it('shows the values one step fixes in the next', async () => {
    getWorkflowEdge.mockResolvedValueOnce({
      what: "values fixed in the receiving step's model", recorded: true,
      rows: [{ name: 'SGLT1/K_Glc_i', value: 0.23799961, units: 'per_fmol', note: '' }],
    })
    const d = mountIt({ edge: { source: 'sglt1', target: 'whole_cell', key: 'fixed_from' } })
    await flushPromises()
    expect(getWorkflowEdge).toHaveBeenCalledWith('sglt1', 'whole_cell', 'fixed_from')
    expect(d.text()).toContain('sglt1 → whole_cell')
    expect(d.find('[data-testid="workflow-edge-rows"]').text()).toContain('SGLT1/K_Glc_i')
    expect(d.find('[data-testid="workflow-edge-rows"]').text()).toContain('0.23800')
  })

  it('shows a prior as its kind and the distribution it is fitted to', async () => {
    getWorkflowEdge.mockResolvedValueOnce({
      what: 'a distribution, used as the prior', recorded: true, rows: [],
      prior: { kind: 'mvnormal', inflate: 1, parameters: ['k_heat'] },
      distribution: { k_heat: { mean: 0.2508, sd: 0.01, q025: 0.232, q975: 0.27 } },
    })
    const d = mountIt({ edge: { source: 'fit-k', target: 'refine', key: 'priors_from' } })
    await flushPromises()
    expect(d.text()).toContain('mvnormal')
    expect(d.find('[data-testid="workflow-edge-distribution"]').text()).toContain('0.23200 – 0.27000')
  })

  it('lists the values set by hand with their reasons', () => {
    getWorkflowEdge.mockClear()
    const d = mountIt({ origin: { title: 'Values set by hand', mark: 'set_by_hand', values: [
      { name: 'Scale_met_Glc_sink', value: 0, units: 'dim', note: 'no cytosolic glucose data identify it' }] } })
    expect(d.text()).toContain('Values set by hand')
    expect(d.find('[data-testid="workflow-origin-values"]').text()).toContain('no cytosolic glucose data identify it')
    expect(getWorkflowEdge).not.toHaveBeenCalled()
  })

  it('names the step that calibrates a value, and opens it', async () => {
    const d = mountIt({ origin: { title: 'Values from literature', mark: 'measured', values: [
      { name: 'm/K', value: 1, units: 'mM', note: 'smith2001', calibrated_by: ['fit-a', 'fit-b'] },
      { name: 'm/V', value: 2, units: 'mM', note: 'smith2001', calibrated_by: [] }] } })
    const rows = d.find('[data-testid="workflow-origin-values"]')
    expect(rows.text()).toContain('used in, then replaced by')
    await d.find('[data-testid="workflow-origin-step-fit-b"]').trigger('click')
    expect(d.emitted('step')).toEqual([['fit-b']])
  })

  it('names the uq step that estimates a value, and opens it', async () => {
    const d = mountIt({ origin: { title: 'Values to be calibrated', mark: 'to_calibrate', values: [
      { name: 'm/C', value: 2, units: 'pF', note: '', calibrated_by: [], estimated_by: ['ox1', 'cpvt'] }] } })
    const link = d.find('[data-testid="workflow-origin-estimated-in-cpvt"]')
    expect(link.text()).toBe('cpvt')
    expect(d.find('[data-testid="workflow-origin-estimated-in-ox1"]').exists()).toBe(true)
    await link.trigger('click')
    expect(d.emitted('step')).toEqual([['cpvt']])
  })

  it('names the steps that use a value and those that replace it (R-0395)', async () => {
    const d = mountIt({ origin: { title: 'Values from literature', mark: 'measured', values: [
      { name: 'm/K', value: 1, units: 'mM', note: '', calibrated_by: ['fit'], estimated_by: ['uq'],
        used_by: ['fit', 'uq'], in_target: true, set_in: [],
        replaced_by: [{ step: 'fit', how: 'calibration' }, { step: 'uq', how: 'estimation' },
          { step: 'hand', how: 'reset' }],
        use: 'used in fit, uq; replaced by calibration in fit, estimation in uq, reset in hand' },
      { name: 'C/x', value: 0.5, units: '', note: '', calibrated_by: [], used_by: ['c-alone'],
        in_target: false, replaced_by: [], use: 'used in c-alone but replaced in the final model' }] } })
    const rows = d.find('[data-testid="workflow-origin-values"]')
    expect(rows.text()).toContain('used in')
    expect(rows.text()).toContain('calibrated')
    expect(rows.text()).toContain('estimated')
    expect(d.find('[data-testid="workflow-origin-not-kept-C/x"]').text()).toBe('replaced in the final model')
    expect(d.find('[data-testid="workflow-origin-not-kept-m/K"]').exists()).toBe(false)
    const cell = d.find('[data-testid="workflow-origin-used-in-c-alone"]').element.closest('td')
    expect(cell.getAttribute('title')).toBe('used in c-alone but replaced in the final model')
    await d.find('[data-testid="workflow-origin-used-in-uq"]').trigger('click')
    expect(d.emitted('step')).toEqual([['uq']])
    await d.find('[data-testid="workflow-origin-reset-in-hand"]').trigger('click')
    expect(d.emitted('edit-step')).toEqual([['hand']])
  })

  const KINDS = ['measured', 'inherited', 'set_by_hand', 'derived', 'calibrated']
  const UNRECORDED = { id: 'unrecorded', title: 'Origin not recorded', mark: 'unclassified', values: [
    { name: 'm/delta', value: 0.2, units: '', note: '', origin: null, data_reference: '', reason: '', calibrated_by: [] }] }

  it("edits a value's origin, and says which box it has moved to", async () => {
    const saveOrigin = vi.fn().mockResolvedValue('')
    const d = mountIt({ origin: UNRECORDED, boxes: [UNRECORDED], originKinds: KINDS, saveOrigin })
    await d.find('[data-testid="workflow-origin-edit-m/delta"]').trigger('click')
    const options = d.findAll('[data-testid="workflow-origin-kind"] option').map((o) => o.text())
    expect(options).toEqual(['Set by hand: a value, and why', 'Measured: a value, and where it is from',
      'A physical constant (CODATA)', 'Derived from data', 'Inherited from the model', 'Not recorded'])
    await d.find('[data-testid="workflow-origin-kind"]').setValue('set_by_hand')
    await d.find('[data-testid="workflow-origin-reason"]').setValue('no data identify it')
    await d.find('[data-testid="workflow-origin-form"]').trigger('submit')
    await flushPromises()
    expect(saveOrigin).toHaveBeenCalledWith({ name: 'm/delta', origin: 'set_by_hand',
                                              dataReference: '', reason: 'no data identify it', value: null })
    expect(d.find('[data-testid="workflow-origin-form"]').exists()).toBe(false)
    // the workflow described again: the value has left this box for the set-by-hand one
    const hand = { id: 'set_by_hand', title: 'Values set by hand', mark: 'set_by_hand',
                   values: [{ ...UNRECORDED.values[0], origin: 'set_by_hand', note: 'no data identify it' }] }
    await d.setProps({ origin: { ...UNRECORDED, values: [] }, boxes: [hand] })
    expect(d.text()).toContain('No values are left in this box.')
    const moved = d.find('[data-testid="workflow-origin-moved"]')
    expect(moved.text()).toContain('m/delta is now in Values set by hand')
    await moved.find('a').trigger('click')
    expect(d.emitted('open-origin')).toEqual([['set_by_hand']])
  })

  it('sets a value by hand, with its reason, and asks for one first (#517)', async () => {
    const saveOrigin = vi.fn().mockResolvedValue('')
    const d = mountIt({ origin: UNRECORDED, boxes: [UNRECORDED], originKinds: KINDS, saveOrigin })
    await d.find('[data-testid="workflow-origin-edit-m/delta"]').trigger('click')
    await d.find('[data-testid="workflow-origin-kind"]').setValue('set_by_hand')
    await d.find('[data-testid="workflow-origin-value"]').setValue('0.25')
    await d.find('[data-testid="workflow-origin-form"]').trigger('submit')
    expect(saveOrigin).not.toHaveBeenCalled()
    expect(d.find('[data-testid="workflow-origin-error"]').text()).toContain('needs a reason')
    await d.find('[data-testid="workflow-origin-reason"]').setValue('a round number')
    await d.find('[data-testid="workflow-origin-form"]').trigger('submit')
    await flushPromises()
    expect(saveOrigin).toHaveBeenCalledWith({ name: 'm/delta', origin: 'set_by_hand',
      dataReference: '', reason: 'a round number', value: 0.25 })
  })

  it('sends a value to be calibrated, in a step or a new one, a decade either side (#517)', async () => {
    const calibrateValue = vi.fn().mockResolvedValue('')
    const d = mountIt({ origin: UNRECORDED, boxes: [UNRECORDED], originKinds: KINDS,
      saveOrigin: vi.fn(), calibrateValue, calibrations: ['fit_a', 'fit_b'] })
    await d.find('[data-testid="workflow-origin-edit-m/delta"]').trigger('click')
    await d.find('[data-testid="workflow-origin-kind"]').setValue('calibrate')
    expect(d.find('[data-testid="workflow-origin-step"]').element.value).toBe('fit_b')
    expect(d.find('[data-testid="workflow-origin-min"]').element.value).toBe('0.02')
    expect(d.find('[data-testid="workflow-origin-max"]').element.value).toBe('2')
    await d.find('[data-testid="workflow-origin-step"]').setValue('')
    expect(d.text()).toContain("A new calibration step fits the study's obs_data")
    await d.find('[data-testid="workflow-origin-form"]').trigger('submit')
    await flushPromises()
    expect(calibrateValue).toHaveBeenCalledWith({ name: 'm/delta', min: 0.02, max: 2, step: null })
  })

  it('keeps a derived value only by setting it by hand or calibrating it (Q-0358)', async () => {
    const DERIVED = { id: 'derived', title: 'Values from data', mark: 'derived', values: [
      { name: 'heart/E_ratio', value: 0.8, units: '', note: 'from derivation lv_e', origin: 'derived',
        data_reference: '', reason: '', calibrated_by: [], derivation: 'lv_e' },
      { name: 'm/k', value: 2, units: '', note: '', origin: 'derived', data_reference: 'k.csv',
        reason: '', calibrated_by: [], derivation: '' }] }
    const saveOrigin = vi.fn().mockResolvedValue('')
    const d = mountIt({ origin: DERIVED, boxes: [DERIVED], originKinds: KINDS, saveOrigin,
      calibrateValue: vi.fn() })
    // only values no derivation sets are ticked for several at once
    expect(d.find('[data-testid="workflow-origin-tick-heart/E_ratio"]').exists()).toBe(false)
    expect(d.find('[data-testid="workflow-origin-tick-m/k"]').exists()).toBe(true)
    await d.find('[data-testid="workflow-origin-edit-heart/E_ratio"]').trigger('click')
    expect(d.find('[data-testid="workflow-origin-derived"]').text()).toContain('lv_e')
    const options = d.findAll('[data-testid="workflow-origin-kind"] option').map((o) => o.element.value)
    expect(options).toEqual(['set_by_hand', 'calibrate'])
    await d.find('[data-testid="workflow-origin-reason"]').setValue('a measured ratio')
    await d.find('[data-testid="workflow-origin-form"]').trigger('submit')
    await flushPromises()
    expect(saveOrigin).toHaveBeenCalledWith({ name: 'heart/E_ratio', origin: 'set_by_hand',
      dataReference: '', reason: 'a measured ratio', value: null })
    // a value from data that no derivation sets keeps every way of being set
    await d.find('[data-testid="workflow-origin-edit-m/k"]').trigger('click')
    expect(d.findAll('[data-testid="workflow-origin-kind"] option').length).toBeGreaterThan(2)
  })

  it("names a derivation's own parameters; an obs_data input is kept only by hand or calibrated (Q-0379)", async () => {
    const DATA = { id: 'derived', title: 'Values from data', mark: 'derived', values: [
      { name: 'derivation_e_a/MAP', value: null, units: 'mmHg', note: 'constant of derivation e_a',
        origin: 'measured', data_reference: 'obs_data input_item MAP', reason: '', calibrated_by: [],
        derivation: '', constant_of: 'e_a' },
      { name: 'derivation_e_a/frac', value: 0.02, units: '', note: 'constant of derivation e_a',
        origin: 'measured', data_reference: 'Smith 2001', reason: '', calibrated_by: [],
        derivation: '', constant_of: 'e_a' }] }
    const saveOrigin = vi.fn().mockResolvedValue('')
    const d = mountIt({ origin: DATA, boxes: [DATA], originKinds: KINDS, saveOrigin,
      calibrateValue: vi.fn() })
    // a fixed constant is ticked with the rest; an obs_data input is kept one at a time
    expect(d.find('[data-testid="workflow-origin-tick-derivation_e_a/MAP"]').exists()).toBe(false)
    expect(d.find('[data-testid="workflow-origin-tick-derivation_e_a/frac"]').exists()).toBe(true)
    await d.find('[data-testid="workflow-origin-edit-derivation_e_a/MAP"]').trigger('click')
    const hint = d.find('[data-testid="workflow-origin-constant-of"]').text()
    expect(hint).toContain('e_a')
    expect(hint).toContain("obs_data gives its value")
    const options = d.findAll('[data-testid="workflow-origin-kind"] option').map((o) => o.element.value)
    expect(options).toEqual(['set_by_hand', 'calibrate'])
    await d.find('[data-testid="workflow-origin-value"]').setValue('93')
    await d.find('[data-testid="workflow-origin-reason"]').setValue('a typical MAP')
    await d.find('[data-testid="workflow-origin-form"]').trigger('submit')
    await flushPromises()
    expect(saveOrigin).toHaveBeenCalledWith({ name: 'derivation_e_a/MAP', origin: 'set_by_hand',
      dataReference: '', reason: 'a typical MAP', value: 93 })
    // a fixed constant keeps every way of being set, and names its derivation
    await d.find('[data-testid="workflow-origin-edit-derivation_e_a/frac"]').trigger('click')
    expect(d.find('[data-testid="workflow-origin-constant-of"]').text()).not.toContain('obs_data')
    expect(d.findAll('[data-testid="workflow-origin-kind"] option').length).toBeGreaterThan(2)
  })

  it('offers a Python derivation only for a value no derivation, or its own Python one, sets (Q-0337)', async () => {
    const BOX = { id: 'derived', title: 'Values from data', mark: 'derived', values: [
      { name: 'm/free', value: 1, units: '', note: '', origin: null, data_reference: '', reason: '',
        calibrated_by: [], derivation: '' },
      { name: 'm/cellml', value: 2, units: '', note: '', origin: 'derived', data_reference: '', reason: '',
        calibrated_by: [], derivation: 'scale' },
      { name: 'm/py', value: 3, units: '', note: '', origin: 'derived', data_reference: '', reason: '',
        calibrated_by: ['fit'], derivation: 'py_d' },
      { name: 'derivation_py_d/frac', value: 0.02, units: '', note: '', origin: 'set_by_hand',
        data_reference: '', reason: 'typical', calibrated_by: [], derivation: '', constant_of: 'py_d' }] }
    const PY = { name: 'py_d', outputs: { y: 'm/py' }, inputs: { x: { parameter: 'm/free' } },
                 fixed_constants: [], source: 'def derive(inputs, units):\n    return {"y": 1}\n' }
    const pythonDerivations = {
      read: vi.fn(async (name) => (name === 'py_d' ? PY : null)),
      save: vi.fn().mockResolvedValue(''),
      remove: vi.fn().mockResolvedValue(''),
    }
    const d = mountIt({ origin: BOX, boxes: [BOX], originKinds: KINDS, saveOrigin: vi.fn(),
      calibrateValue: vi.fn(), pythonDerivations })
    const options = () => d.findAll('[data-testid="workflow-origin-kind"] option').map((o) => o.element.value)
    const edit = async (name) => {
      await d.find(`[data-testid="workflow-origin-edit-${name}"]`).trigger('click')
      await flushPromises()
    }
    // a value no derivation sets: chosen, the form opens with the target's other values as inputs
    await edit('m/free')
    expect(options()).toContain('python')
    expect(d.find('[data-testid="python-derivation-form"]').exists()).toBe(false)
    await d.find('[data-testid="workflow-origin-kind"]').setValue('python')
    expect(d.find('[data-testid="workflow-origin-save"]').exists()).toBe(false)
    const inputs = d.findAll('[data-testid="python-derivation-input-target-0"] option').map((o) => o.element.value)
    expect(inputs).toEqual(['', 'm/cellml', 'm/py'])
    // a CellML derivation's value, and a derivation's own constant, cannot take one
    await edit('m/cellml')
    expect(pythonDerivations.read).toHaveBeenCalledWith('scale')
    expect(options()).toEqual(['set_by_hand', 'calibrate'])
    await edit('derivation_py_d/frac')
    expect(options()).not.toContain('python')
    // a value its own Python derivation sets opens on it (calibrated in a step too), filled in,
    // and can remove it
    await edit('m/py')
    expect(options()).toEqual(['set_by_hand', 'python', 'calibrate'])
    expect(d.find('[data-testid="workflow-origin-kind"]').element.value).toBe('python')
    expect(d.find('[data-testid="python-derivation-name"]').element.value).toBe('py_d')
    await d.find('[data-testid="python-derivation-remove"]').trigger('click')
    await flushPromises()
    expect(pythonDerivations.remove).toHaveBeenCalledWith('py_d')
    expect(d.find('[data-testid="python-derivation-form"]').exists()).toBe(false)
  })

  it('offers no Python derivation when none can be written', async () => {
    const d = mountIt({ origin: UNRECORDED, boxes: [UNRECORDED], originKinds: KINDS, saveOrigin: vi.fn() })
    await d.find('[data-testid="workflow-origin-edit-m/delta"]').trigger('click')
    const options = d.findAll('[data-testid="workflow-origin-kind"] option').map((o) => o.element.value)
    expect(options).not.toContain('python')
  })

  it("offers Faraday's constant as one, keeping the model's value under its CODATA reference (#517, #552)", async () => {
    const saveOrigin = vi.fn().mockResolvedValue('')
    const box = { ...UNRECORDED, values: [
      { name: 'env/F', value: 96.485, units: 'C_per_mmol', note: '', origin: null, data_reference: '',
        reason: '', calibrated_by: [] },
      { name: 'env/R', value: 8314, units: 'mJ_per_mol_K', note: '', origin: null, data_reference: '',
        reason: '', calibrated_by: [] },
      ...UNRECORDED.values] }
    const d = mountIt({ origin: box, boxes: [box], originKinds: KINDS, saveOrigin })
    // every recognised constant at once, the model's own values kept
    const all = d.find('[data-testid="workflow-origin-constants"]')
    expect(all.text()).toContain("F (Faraday's constant), R (molar gas constant)")
    await all.find('button').trigger('click')
    await flushPromises()
    expect(saveOrigin).toHaveBeenCalledTimes(2)
    const cited = "CODATA 2018: Faraday's constant, 96485.33212 C/mol (exact in the 2019 SI); model uses 96.485 C_per_mmol"
    expect(saveOrigin.mock.calls[0][0]).toEqual({ name: 'env/F', origin: 'measured', reason: '',
      dataReference: cited })
    // or one, from its form, the same way: the model's value kept, the same reference
    saveOrigin.mockClear()
    await d.find('[data-testid="workflow-origin-edit-env/F"]').trigger('click')
    await d.find('[data-testid="workflow-origin-looks-like"] a').trigger('click')
    expect(d.find('[data-testid="workflow-origin-value"]').element.value).toBe('96.485')
    await d.find('[data-testid="workflow-origin-form"]').trigger('submit')
    await flushPromises()
    expect(saveOrigin).toHaveBeenCalledWith(expect.objectContaining({ name: 'env/F',
      origin: 'measured', dataReference: cited, value: null }))
  })

  it('sets several ticked values one way at once, each keeping its value, as one edit (#517, #554)', async () => {
    const editValues = vi.fn().mockResolvedValue('')
    const box = { ...UNRECORDED, values: [...UNRECORDED.values,
      { name: 'm/gamma', value: 3, units: '', note: '', origin: null, data_reference: '', reason: '', calibrated_by: [] },
      { name: 'm/T', value: 300, units: 'K', note: 'room', origin: 'set_by_hand', reason: 'room', calibrated_by: [],
        set_in: ['room'] }] }
    const d = mountIt({ origin: box, boxes: [box], originKinds: KINDS, saveOrigin: vi.fn(),
      calibrateValue: vi.fn(), editValues, calibrations: ['fit'] })
    // a value a set step sets is changed in that step's form, not here
    expect(d.find('[data-testid="workflow-origin-tick-m/T"]').exists()).toBe(false)
    expect(d.find('[data-testid="workflow-origin-edit-m/T"]').exists()).toBe(false)
    await d.find('[data-testid="workflow-origin-set-in-room"]').trigger('click')
    expect(d.emitted('edit-step')).toEqual([['room']])

    await d.find('[data-testid="workflow-origin-tick-all"]').setValue(true)
    expect(d.find('[data-testid="workflow-origin-bulk"]').text()).toContain('2 ticked')
    await d.find('[data-testid="workflow-origin-bulk-kind"]').setValue('measured')
    await d.find('[data-testid="workflow-origin-bulk-reference"]').setValue('Smith 2001, Table 2')
    await d.find('[data-testid="workflow-origin-bulk"]').trigger('submit')
    await flushPromises()
    expect(editValues.mock.calls.map((c) => c[0])).toEqual([{
      values: [{ name: 'm/delta' }, { name: 'm/gamma' }], calibrate: false, step: null,
      origin: 'measured', dataReference: 'Smith 2001, Table 2', reason: '' }])
    expect(d.find('[data-testid="workflow-origin-bulk"]').exists()).toBe(false)

    // calibrated: each a decade either side, in the step chosen
    await d.find('[data-testid="workflow-origin-tick-m/gamma"]').setValue(true)
    await d.find('[data-testid="workflow-origin-bulk-kind"]').setValue('calibrate')
    await d.find('[data-testid="workflow-origin-bulk-step"]').setValue('fit')
    await d.find('[data-testid="workflow-origin-bulk"]').trigger('submit')
    await flushPromises()
    expect(editValues).toHaveBeenLastCalledWith(expect.objectContaining({
      values: [{ name: 'm/gamma', min: 0.3, max: 30 }], calibrate: true, step: 'fit' }))
    expect(editValues).toHaveBeenCalledTimes(2)

    // refused: the reason, naming the value, and the values stay ticked
    editValues.mockResolvedValueOnce('m/delta: CA refused it')
    await d.find('[data-testid="workflow-origin-tick-all"]').setValue(true)
    await d.find('[data-testid="workflow-origin-bulk"]').trigger('submit')
    await flushPromises()
    expect(d.text()).toContain('m/delta: CA refused it')
    expect(d.find('[data-testid="workflow-origin-bulk"]').text()).toContain('2 ticked')
  })

  it('a search box shows only the values whose names match; Tick every value ticks only those', async () => {
    const box = { ...UNRECORDED, values: [...UNRECORDED.values,
      { name: 'm/gamma', value: 3, units: '', note: '', origin: null, data_reference: '', reason: '', calibrated_by: [] }] }
    const d = mountIt({ origin: box, boxes: [box], originKinds: KINDS, saveOrigin: vi.fn(),
      calibrateValue: vi.fn(), editValues: vi.fn() })
    const names = () => d.findAll('.ed-name').map((c) => c.text())
    expect(names()).toEqual(['m/delta', 'm/gamma'])
    await d.find('[data-testid="workflow-origin-search"]').setValue('GAM')
    expect(names()).toEqual(['m/gamma'])
    await d.find('[data-testid="workflow-origin-tick-all"]').setValue(true)
    expect(d.find('[data-testid="workflow-origin-bulk"]').text()).toContain('1 ticked')
    await d.find('[data-testid="workflow-origin-search"]').setValue('')
    expect(names()).toEqual(['m/delta', 'm/gamma'])
    expect(d.find('[data-testid="workflow-origin-tick-m/gamma"]').element.checked).toBe(true)
    expect(d.find('[data-testid="workflow-origin-tick-m/delta"]').element.checked).toBe(false)
  })

  it("shows why an origin was not recorded, and keeps the form", async () => {
    const saveOrigin = vi.fn().mockResolvedValue('the target names no parameters file')
    const d = mountIt({ origin: UNRECORDED, boxes: [UNRECORDED], originKinds: KINDS, saveOrigin })
    await d.find('[data-testid="workflow-origin-edit-m/delta"]').trigger('click')
    await d.find('[data-testid="workflow-origin-form"]').trigger('submit')
    await flushPromises()
    expect(d.find('[data-testid="workflow-origin-error"]').text()).toContain('no parameters file')
    expect(d.find('[data-testid="workflow-origin-form"]').exists()).toBe(true)
  })

  it('offers no edit when origins cannot be recorded', () => {
    const d = mountIt({ origin: UNRECORDED, boxes: [UNRECORDED] })
    expect(d.find('[data-testid="workflow-origin-edit-m/delta"]').exists()).toBe(false)
  })

  it('shows what a figure reads and writes without asking the server', () => {
    getWorkflowEdge.mockClear()
    const d = mountIt({ figure: { id: 'paper_plots', command: 'make paper-plots',
                                  reads: ['workflow_result.json'], writes: ['Fig9.png'] } })
    expect(d.text()).toContain('make paper-plots')
    expect(d.text()).toContain('Fig9.png')
    expect(getWorkflowEdge).not.toHaveBeenCalled()
  })
})
