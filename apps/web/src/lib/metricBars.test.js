import { describe, it, expect } from 'vitest'
import { metricItems, metricBar, metricCell } from './metricBars'

// #8: SN_simple's spike frequencies (plot_type "None") were drawn nowhere; they get bars of target ± std beside the
// model's value, per experiment. Items drawn on a trace or a pooled figure stay there.
const PI = { sim_times: [[1, 2], [1, 2]], params_to_change: { 'soma_SN/I_in': [[0, -0.15], [0, -0.15]] } }
const freq = (e, k, value, std, extra = {}) => ({
  data_type: 'constant', operation: 'calc_spike_frequency_windowed', operands: ['time', 'soma_SN/V'],
  value, std, unit: 'per_s', experiment_idx: e, subexperiment_idx: k, plot_type: 'None', ...extra,
})
const PEAK = { data_type: 'constant', operation: 'max', operands: ['soma_SN/V'], value: 20, std: 2, unit: 'milliV', experiment_idx: 0, subexperiment_idx: 1, plot_type: 'horizontal' }
const POOLED = { ...PEAK, plot_type: ['pooled'] }
const SERIES = { data_type: 'series', operands: ['soma_SN/V'], value: [1, 2], experiment_idx: 0 }
const FFT = { data_type: 'frequency', operands: ['a/u'], value: [1, 2], frequencies: [0, 1], experiment_idx: 0 }

describe('metricItems', () => {
  it("takes the experiment's scalar items no trace or pooled figure draws", () => {
    const items = [freq(0, 0, 0, 0.1), freq(1, 1, 0.5, 0.05), PEAK, POOLED, SERIES, FFT, freq(0, 1, 4, 0.4)]
    expect(metricItems(items, 0)).toEqual([items[0], items[6]])
    expect(metricItems(items, 1)).toEqual([items[1]])
    expect(metricItems([], 0)).toEqual([])
  })
})

describe('metricBar', () => {
  it("gives the target ± std beside the backend's model value, labelled by operation and sub-experiment", () => {
    expect(metricBar(freq(0, 1, 4, -0.4, { model_value: 3.5 }), PI)).toEqual({
      name: '', label: 'calc_spike_frequency_windowed(V) · I_in -0.15', unit: 'per_s', observed: 4, std: 0.4, model: 3.5,
    })
    expect(metricBar(freq(0, 0, 0, 0.1), PI).label).toBe('calc_spike_frequency_windowed(V) · rest')
  })

  it('labels by operation, not the generated data_item_name, which is kept for the hover title', () => {
    const bar = metricBar(freq(0, 1, 4, 0.4, { data_item_name: 'calc_spike_frequency_windowed soma_SN/V exp0' }), PI)
    expect(bar).toMatchObject({ name: 'calc_spike_frequency_windowed soma_SN/V exp0', label: 'calc_spike_frequency_windowed(V) · I_in -0.15' })
  })

  it('uses the plotting name, has no model value before a run and no target for a placeholder std', () => {
    const bar = metricBar(freq(0, 0, 1, 1e15, { name_for_plotting: 'f_rest' }), { sim_times: [[1]] })
    expect(bar).toEqual({ name: '', label: 'f_rest', unit: 'per_s', observed: null, std: null, model: null })
  })
})

describe('metricCell', () => {
  it('makes one cell per experiment that has such items, none otherwise', () => {
    const cell = metricCell([freq(0, 1, 4, 0.4, { model_value: 4.2 }), PEAK], 0, PI)
    expect(cell).toMatchObject({ key: '0:metrics', kind: 'metrics', bars: [{ observed: 4, model: 4.2 }] })
    expect(metricCell([PEAK], 0, PI)).toBeNull()
  })
})
