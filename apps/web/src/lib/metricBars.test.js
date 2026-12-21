import { describe, it, expect } from 'vitest'
import { metricItems, metricCells } from './metricBars'
import { buildFeatureChartData } from './plot'

// #8: SN_simple's spike frequencies (plot_type "None") were drawn nowhere; they get figures like the pooled ones, per
// experiment: the target a point with its ± std bar beside the model. Items drawn on a trace or a pooled figure stay there.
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

describe('metricCells', () => {
  it('draws the items as a pooled figure against the params_to_change entry that varies', () => {
    const items = [freq(0, 0, 0, 0.1, { model_value: 0.2 }), freq(0, 1, 4, -0.4, { model_value: 3.5 }), PEAK]
    const [cell, ...rest] = metricCells(items, 0, { protocol_info: PI })
    expect(rest).toEqual([])
    expect(cell).toMatchObject({ key: '0:metric:pooled:calc_spike_frequency_windowed(V)', xLabel: 'soma_SN/I_in', yUnit: 'per_s' })
    expect(cell.featureLayout.xs).toEqual([0, -0.15])
    const { datasets } = buildFeatureChartData(cell.featureItems, cell.featureLayout)
    const obs = datasets.find((d) => d.kind === 'obs-points')
    const calc = datasets.find((d) => d.kind === 'calc-points')
    expect(obs.data.map((p) => [p.y, p.std])).toEqual([[0, 0.1], [4, 0.4]])
    expect(calc.data.map((p) => p.y)).toEqual([0.2, 3.5])
    expect(datasets.some((d) => d.kind === 'obs-error-bars')).toBe(true)
  })

  it('puts a lone item on one tick, its experiment', () => {
    const [cell] = metricCells([freq(1, 1, 0.5, 0.05)], 1, { protocol_info: { ...PI, experiment_labels: ['a', 'stim'] } })
    expect(cell.xLabel).toBe('experiment')
    expect(cell.featureLayout.ticks).toEqual([{ value: 0, label: 'stim' }])
  })

  it('says when an item has no target (a placeholder std), and draws only its model value', () => {
    const [cell] = metricCells([freq(0, 0, 1, 1e15, { model_value: 2 })], 0, { protocol_info: { sim_times: [[1]] } })
    expect(cell.featureLayout.note).toMatch(/placeholder std/)
    const { datasets } = buildFeatureChartData(cell.featureItems, cell.featureLayout)
    expect(datasets.map((d) => d.kind)).toEqual(['calc-points'])
  })

  it('gives no figure to an experiment with no such items', () => {
    expect(metricCells([PEAK], 0, { protocol_info: PI })).toEqual([])
  })
})
