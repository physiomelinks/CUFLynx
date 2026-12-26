import { describe, it, expect } from 'vitest'
import { keepsTimeCourse, nullInputs, pooledCells, pooledGroups, pooledLayout } from './dataItemPlots'
import { buildFeatureChartData } from './plot'

const P = (exp, sub = 0) => ({ exp, sub })
const noModel = () => null
const layoutOf = (points, inputs, options, modelValue = noModel) => pooledLayout('pooled', points, inputs, modelValue, options)

// Peak current at three holding potentials, one experiment each, plus a lone item.
const peak = (e, value, change = {}) => ({
  data_item_name: `peak_${e}`, data_type: 'constant', operands: ['membrane/i_Na'], operation: 'min',
  item_name_for_plotting: 'peak I_Na', unit: 'nA', value, std: 0.1, experiment_idx: e, subexperiment_idx: 1,
  plot_type: ['horizontal', 'pooled'], ...change,
})
const ivStudy = (inputs = {}) => ({
  protocol_info: {
    sim_times: [[1, 1], [1, 1], [1, 1]],
    params_to_change: { 'membrane/g_scale': [[1, 1], [1, 1], [1, 1]], 'membrane/V_hold': [[-80, -40], [-80, -20], [-80, 0]], ...inputs },
  },
  data_items: [
    peak(0, -1), peak(1, -3), peak(2, -2),
    { data_item_name: 'rest', data_type: 'constant', operands: ['membrane/V'], operation: 'mean', value: -80, plot_type: ['horizontal'] },
  ],
})

describe('pooledGroups', () => {
  it('groups the constants of one label and pooled type, whatever their experiment', () => {
    const items = [
      peak(0, 1), peak(1, 1, { plot_type: 'horizontal' }), peak(2, 1, { plot_type: ['pooled', 'pooled_vs_exp_name'] }),
      { ...peak(0, 1), item_name_for_plotting: undefined, plot_type: 'pooled' }, { ...peak(0, 1), data_type: 'series' },
    ]
    expect(pooledGroups(items).map((g) => [g.label, g.kind, g.items.map((it) => items.indexOf(it))])).toEqual([
      ['peak I_Na', 'pooled', [0, 2]], ['peak I_Na', 'pooled_vs_exp_name', [2]], ['membrane/i_Na (min)', 'pooled', [3]],
    ])
  })
})

// The cases of libcuflynx's pooled_layout.
describe('pooledLayout', () => {
  it('takes the first input that differs across the points as x, skipping a constant one and a trace', () => {
    const inputs = { 'm/same': [[1, 1], [1, 1]], 'm/wave': [['a', 2], [3, 4]], 'm/V': [[-80, -40], [-80, 0]] }
    expect(layoutOf([P(0, 0), P(0, 1), P(1, 1)], inputs)).toMatchObject({ xs: [-80, -40, 0], xLabel: 'm/V', ticks: null, series: null, step: 40, note: '' })
  })

  it('draws against plot_vs when given, and says so when it cannot', () => {
    const inputs = { 'm/a': [[1], [2]], 'm/b': [[5], [7]], 'm/wave': [['ramp'], [3]] }
    expect(layoutOf([P(0), P(1)], inputs, { plotVs: 'm/b' })).toMatchObject({ xs: [5, 7], xLabel: 'm/b' })
    const fallback = layoutOf([P(0), P(1)], inputs, { plotVs: 'm/wave' })
    expect(fallback.xLabel).toBe('m/a')
    expect(fallback.note).toMatch(/^m\/wave \(plot_vs\) is a trace/)
  })

  it('makes a series per value of another input that varies, in order of value, unless x fixes it', () => {
    const inputs = { 'm/V': [[-40], [0], [-40], [0]], 'm/fixed': [[1], [2], [1], [2]], 'm/ATP': [[10], [10], [2], [2]] }
    expect(layoutOf([0, 1, 2, 3].map((e) => P(e)), inputs)).toMatchObject({
      xs: [-40, 0, -40, 0], series: ['m/ATP = 10', 'm/ATP = 10', 'm/ATP = 2', 'm/ATP = 2'], seriesOrder: ['m/ATP = 2', 'm/ATP = 10'],
    })
  })

  it("reads a null or absent input as the model's value, and marks it", () => {
    const inputs = { 'm/ATP': [[null], [5]] }
    const layout = layoutOf([P(0), P(1), P(2)], inputs, {}, (key) => (key === 'm/ATP' ? 2 : null))
    expect(layout).toMatchObject({ xs: [2, 5, 2], fromModel: [true, false, true] })
  })

  it('leaves out a point whose model value is not known, and says so', () => {
    const layout = layoutOf([P(0), P(1), P(2)], { 'm/ATP': [[null], [5], [6]] })
    expect(layout.xs).toEqual([null, 5, 6])
    expect(layout.note).toBe("1 point(s) left out: the model's value of m/ATP is not known.")
  })

  it('draws against the experiment when asked, or when no input varies', () => {
    const points = [P(1), P(0, 1), P(0, 0)]
    const expected = { xs: [2, 1, 0], xLabel: 'experiment', series: null, ticks: [
      { value: 0, label: 'WT / sub 0' }, { value: 1, label: 'WT / sub 1' }, { value: 2, label: 'experiment 1' },
    ] }
    expect(pooledLayout('pooled_vs_exp_name', points, { 'm/V': [[1, 2], [3]] }, noModel, { experimentLabels: ['WT'] })).toMatchObject(expected)
    expect(layoutOf(points, {}, { experimentLabels: ['WT'] })).toMatchObject(expected)
    expect(layoutOf(points, undefined, { experimentLabels: ['WT'] })).toMatchObject(expected)
  })
})

describe('pooledCells', () => {
  const experiments = [0, 1, 2].map((e) => ({
    time: [0, 0.5, 1, 1.5, 2],
    // Sub-experiment 1 is t in [1, 2]; its minimum is the model's peak.
    outputs: { 'membrane/i_Na': [0, -9, -1 - e, -2 - e, 0] },
  }))

  it('makes one cell per figure, against the varying input, its model values computed where the backend gave none', () => {
    const study = ivStudy()
    const items = study.data_items.map((it, i) => (i === 0 ? { ...it, model_value: 7 } : it))
    const cells = pooledCells(study, items, experiments, { units: { 'membrane/V_hold': 'mV' } })
    expect(cells).toHaveLength(1)
    expect(cells[0]).toMatchObject({ title: 'peak I_Na', yUnit: 'nA', xLabel: 'membrane/V_hold', xUnit: 'mV' })
    expect(cells[0].featureLayout.xs).toEqual([-40, -20, 0])
    // The backend's value is kept; the others are over their own sub-experiment, not the -9 in the first.
    expect(cells[0].featureItems.map((it) => it.model_value)).toEqual([7, -3, -4])
  })

  it("takes any item's plot_vs for its figure, and the model's value of a null input", () => {
    const study = ivStudy({ 'membrane/ATP': [[1, null], [1, 5], [1, 9]] })
    const items = study.data_items.map((it, i) => (i === 1 ? { ...it, plot_vs: 'membrane/ATP' } : it))
    const [cell] = pooledCells(study, items, experiments, { modelValue: () => 3 })
    expect(cell).toMatchObject({ xLabel: 'membrane/ATP', featureLayout: { xs: [3, 5, 9], fromModel: [true, false, false] } })
  })

  // One experiment of two sub-experiments, a peak in each, and an input null in one or both.
  const twoStep = (input, trace) => {
    const study = { protocol_info: { sim_times: [[1, 1]], params_to_change: input } }
    const items = [peak(0, 1, { subexperiment_idx: 0 }), peak(0, 2)]
    const run = { time: [0, 0.5, 1, 1.5, 2], outputs: { ...trace, 'membrane/i_Na': [0, 0, 0, 0, 0] } }
    return pooledCells(study, items, [run], { modelValue: (key) => (key === 'global/G' ? null : 1) })[0]
  }

  it('draws a null input at the value the run had in its own sub-experiment', () => {
    // A derivation's output, set anew in each; the sample at t = 1 is the end of the first.
    const derived = twoStep({ 'parameters/q_C': [[null, null]] }, { 'parameters/q_C': [0.5, 0.5, 0.5, 2, 2] })
    expect(derived).toMatchObject({ xLabel: 'parameters/q_C', featureLayout: { xs: [0.5, 2], fromModel: [true, true] } })
    // A name the model's own list spells another way: only the run knows its value.
    const global = twoStep({ 'global/G': [[12, null]] }, { 'global/G': [12, 12, 12, 3, 3] })
    expect(global).toMatchObject({ xLabel: 'global/G', featureLayout: { xs: [12, 3], note: '' } })
  })

  it("keeps the model's value of a null input that moves in the run, or that the run did not return", () => {
    const state = twoStep({ 'cell/V': [[5, null]] }, { 'cell/V': [5, 4, 3, 2.5, 2] })
    expect(state.featureLayout.xs).toEqual([5, 1])
    expect(twoStep({ 'cell/V': [[5, null]] }, {}).featureLayout.xs).toEqual([5, 1])
  })
})

describe('nullInputs', () => {
  it('names the inputs with a null or absent value in some sub-experiment', () => {
    const params_to_change = { a: [[1, 2], [3]], b: [[1, null], [3]], c: [[1, 2]], d: [['trace', 2], [3]] }
    expect(nullInputs({ sim_times: [[1, 1], [1]], params_to_change })).toEqual(['b', 'c'])
    expect(nullInputs({ sim_times: [[1]] })).toEqual([])
    expect(nullInputs(undefined)).toEqual([])
  })
})

describe('buildFeatureChartData', () => {
  const item = (value, change = {}) => ({ data_item_name: 'r', data_type: 'constant', operation: 'ratio', value, std: 0.1, ...change })
  const of = (datasets, kind) => datasets.filter((d) => d.kind === kind)

  it("draws each measurement with its std beside the model's value, with no lines, a tick on each x", () => {
    const items = [item(1, { model_value: 2 }), item(3, { std: undefined })]
    const { datasets, xTicks, xRange, yRange } = buildFeatureChartData(items, layoutOf([P(0), P(1)], { 'm/V': [[10], [-10]] }))
    const [obs] = of(datasets, 'obs-points')
    const [calc] = of(datasets, 'calc-points')
    expect(obs.data).toEqual([{ x: 8, y: 1, name: 'r', at: 10, std: 0.1 }, { x: -12, y: 3, name: 'r', at: -10 }])
    expect(calc.data).toEqual([{ x: 12, y: 2, name: 'r', at: 10 }])
    expect([obs.legendStyle, calc.legendStyle]).toEqual(['point', 'ring'])
    expect([obs.showLine, calc.showLine].some(Boolean)).toBe(false)
    const [bars] = of(datasets, 'obs-error-bars')
    expect(bars.decoration).toBe(true)
    expect(bars.data.slice(0, 2)).toEqual([{ x: 8, y: 0.9 }, { x: 8, y: 1.1 }])
    expect(xTicks).toEqual([{ value: -10 }, { value: 10 }])
    expect(xRange).toEqual({ min: -20, max: 20 })
    // The bars are covered, not just the points.
    expect(yRange.min).toBeLessThan(0.9)
  })

  it('draws the points that share an x side by side, each series in its own colour in order of value', () => {
    const inputs = { 'm/V': [[0], [0], [1], [1]], 'm/ATP': [[10], [2], [10], [2]] }
    const { datasets } = buildFeatureChartData([1, 2, 3, 4].map((v) => item(v)), layoutOf([0, 1, 2, 3].map((e) => P(e)), inputs))
    const obs = of(datasets, 'obs-points')
    expect(obs.map((d) => [d.mathLabel, d.data.map((p) => p.y)])).toEqual([['m/ATP = 2', [2, 4]], ['m/ATP = 10', [1, 3]]])
    expect(obs[0].borderColor).not.toBe(obs[1].borderColor)
    expect(obs[0].data[0].x).toBeLessThan(obs[1].data[0].x)
    expect(obs.flatMap((d) => d.data.map((p) => p.at))).toEqual([0, 1, 0, 1])
  })

  it("marks a point at the model's value once, on the measurement when there is one", () => {
    const layout = layoutOf([P(0), P(1), P(2)], { 'm/ATP': [[null], [null], [5]] }, {}, () => 2)
    const { datasets } = buildFeatureChartData([item(1, { model_value: 1 }), item(null, { model_value: 3 }), item(2, { model_value: 2 })], layout)
    const marked = (kind) => of(datasets, kind)[0].data.filter((p) => p.mark).map((p) => [p.y, p.mark])
    expect(marked('obs-points')).toEqual([[1, 'model value']])
    expect(marked('calc-points')).toEqual([[3, 'model value']])
  })

  it('names the experiment a point stands for, and draws no measurement for a placeholder std', () => {
    const { datasets, xTicks } = buildFeatureChartData([item(0, { std: 1e15, model_value: 4 })], layoutOf([P(0)], {}))
    expect(datasets.map((d) => d.kind)).toEqual(['calc-points'])
    expect(datasets[0].data[0].at).toBe('experiment 0')
    expect(xTicks).toEqual([{ value: 0, label: 'experiment 0' }])
  })

  it('draws nothing, with no axis range, when no point has an x', () => {
    expect(buildFeatureChartData([item(1)], { ...layoutOf([P(0)], {}), xs: [null], ticks: null })).toMatchObject({ datasets: [], xRange: null, yRange: null })
  })
})

describe('keepsTimeCourse', () => {
  it('drops a plot only when every item of it is drawn elsewhere', () => {
    expect(keepsTimeCourse(1, 0, false)).toBe(false)
    expect(keepsTimeCourse(2, 1, false)).toBe(true)
    expect(keepsTimeCourse(0, 0, false)).toBe(true)
    expect(keepsTimeCourse(1, 0, true)).toBe(true)
  })
})
