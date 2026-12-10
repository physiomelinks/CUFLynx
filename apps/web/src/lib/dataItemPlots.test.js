import { describe, it, expect } from 'vitest'
import {
  groupedItemFigures,
  chooseInputAxis,
  groupedItemCells,
  keepsTimeCourse,
} from './dataItemPlots'
import { buildFeatureChartData } from './plot'

// Peak current at three holding potentials, one experiment each, plus a lone item.
function ivStudy() {
  const peak = (e, value) => ({
    data_item_name: `peak_${e}`,
    data_type: 'constant',
    operands: ['membrane/i_Na'],
    operation: 'min',
    item_name_for_plotting: 'peak I_Na',
    unit: 'nA',
    value,
    std: 0.1,
    experiment_idx: e,
    subexperiment_idx: 1,
  })
  return {
    protocol_info: {
      sim_times: [[1, 1], [1, 1], [1, 1]],
      params_to_change: {
        'membrane/V_hold': [[-80, -40], [-80, -20], [-80, 0]],
        'membrane/g_scale': [[1, 1], [1, 1], [1, 1]],
      },
    },
    data_items: [
      peak(0, -1),
      peak(1, -3),
      peak(2, -2),
      {
        data_item_name: 'resting',
        data_type: 'constant',
        operands: ['membrane/V'],
        operation: 'mean',
        value: -80,
        experiment_idx: 0,
        subexperiment_idx: 0,
      },
    ],
  }
}

describe('groupedItemFigures', () => {
  it('groups items sharing item_name_for_plotting across experiments', () => {
    const figures = groupedItemFigures(ivStudy())
    expect(figures).toHaveLength(1)
    expect(figures[0]).toMatchObject({ name: 'peak I_Na', unit: 'nA', indices: [0, 1, 2] })
  })

  it('leaves out a group within one experiment that no input steps through', () => {
    const study = ivStudy()
    for (const item of study.data_items) item.experiment_idx = 0
    study.data_items.forEach((item, i) => { item.subexperiment_idx = i % 2 })
    study.protocol_info.params_to_change['membrane/V_hold'][0] = [-80, -80]
    expect(groupedItemFigures(study)).toEqual([])
  })

  it("groups one experiment's items when its sub-experiments step an input", () => {
    // a ratio at each ATP concentration, one sub-experiment each, as in a K_ATP study
    const ratio = (s, value) => ({
      data_item_name: `atp_${s}`,
      data_type: 'constant',
      operands: ['Katp/I_Katp'],
      operation: 'calculate_two_observable_division_series',
      operation_kwargs: { denominator: 'ref' },
      item_name_for_plotting: 'ATP_dependence',
      plot_type: 'horizontal',
      unit: 'dimensionless',
      value,
      std: 1,
      experiment_idx: 0,
      subexperiment_idx: s,
    })
    const study = {
      protocol_info: {
        sim_times: [[1, 1, 1, 1]],
        params_to_change: { 'ip/ATP_conc': [[0.001, 0.01, 0.1, 1]], 'ip/K_i': [[140, 140, 140, 140]] },
      },
      data_items: [ratio(1, 0.9), ratio(2, 0.7), ratio(3, 0.1)],
    }
    expect(groupedItemFigures(study)).toEqual([
      { name: 'ATP_dependence', unit: 'dimensionless', indices: [0, 1, 2] }])
    const items = study.data_items.map((item, i) => ({ ...item, model_value: [0.8, 0.5, 0.2][i] }))
    const { cells } = groupedItemCells(study, items, [])
    expect(cells[0].xLabel).toBe('ip/ATP_conc')
    expect(cells[0].featureItems.map((item) => [item.input_x, item.model_value]))
      .toEqual([[0.01, 0.8], [0.1, 0.5], [1, 0.2]])
  })

  it('leaves out a group drawn with no marker', () => {
    const study = ivStudy()
    for (const item of study.data_items) item.plot_type = 'none'
    expect(groupedItemFigures(study)).toEqual([])
  })
})

describe('chooseInputAxis', () => {
  it('picks the input that differs between the items, skipping a constant one', () => {
    const study = ivStudy()
    const axis = chooseInputAxis(study, study.data_items.slice(0, 3))
    expect(axis).toEqual({ key: 'membrane/V_hold', xs: [-40, -20, 0] })
  })

  it('reads each item at its own sub-experiment', () => {
    const study = ivStudy()
    const items = study.data_items.slice(0, 3).map((it) => ({ ...it, subexperiment_idx: 0 }))
    // Every item's sub-experiment 0 holds at -80: nothing varies.
    expect(chooseInputAxis(study, items)).toBeNull()
  })

  it('returns null with no protocol inputs', () => {
    const study = ivStudy()
    delete study.protocol_info.params_to_change
    expect(chooseInputAxis(study, study.data_items.slice(0, 3))).toBeNull()
  })
})

describe('groupedItemCells', () => {
  const experiments = [0, 1, 2].map((e) => ({
    time: [0, 0.5, 1, 1.5, 2],
    // Sub-experiment 1 is t in [1, 2]; its minimum is the model's peak.
    outputs: { 'membrane/i_Na': [0, -9, -1 - e, -2 - e, 0] },
  }))

  it('makes one cell per group, plotted against the varying input', () => {
    const study = ivStudy()
    const { cells, indices } = groupedItemCells(study, study.data_items, experiments, {
      'membrane/V_hold': 'mV',
    })
    expect([...indices]).toEqual([0, 1, 2])
    expect(cells).toHaveLength(1)
    const [cell] = cells
    expect(cell).toMatchObject({ title: 'peak I_Na', yUnit: 'nA', xLabel: 'membrane/V_hold', xUnit: 'mV' })
    expect(cell.featureItems.map((it) => it.input_x)).toEqual([-40, -20, 0])
    // Computed over its own sub-experiment, not the -9 in the first.
    expect(cell.featureItems.map((it) => it.model_value)).toEqual([-2, -3, -4])
  })

  it("keeps the backend's model value", () => {
    const study = ivStudy()
    const items = study.data_items.map((it) => ({ ...it, model_value: 7 }))
    const { cells } = groupedItemCells(study, items, experiments)
    expect(cells[0].featureItems.map((it) => it.model_value)).toEqual([7, 7, 7])
  })

  it('falls back to the experiment index with no varying input', () => {
    const study = ivStudy()
    delete study.protocol_info.params_to_change['membrane/V_hold']
    const { cells } = groupedItemCells(study, study.data_items, experiments)
    expect(cells[0].xLabel).toBe('experiment')
    expect(cells[0].featureItems.map((it) => it.input_x)).toEqual([0, 1, 2])
  })
})

describe('buildFeatureChartData against an input', () => {
  it('places points at input_x and joins the model in input order', () => {
    const items = [
      { data_item_name: 'a', value: 1, std: 0.5, model_value: 2, input_x: 10 },
      { data_item_name: 'b', value: 3, model_value: 1, input_x: -10 },
    ]
    const { datasets, xRange } = buildFeatureChartData(items)
    const [obs, model] = datasets
    expect(obs.data.map((p) => p.x)).toEqual([10, -10])
    expect(model.data.map((p) => p.x)).toEqual([-10, 10])
    expect(model.showLine).toBe(true)
    expect(xRange.min).toBeLessThan(-10)
    expect(xRange.max).toBeGreaterThan(10)
  })

  it('keeps time placement when an item has no input_x', () => {
    const items = [{ data_item_name: 'a', value: 1, model_value: 2 }]
    const { datasets, xRange } = buildFeatureChartData(items, { time: [0, 4] })
    expect(datasets[0].data[0].x).toBe(2)
    expect(datasets[1].showLine).toBe(false)
    expect(xRange).toEqual({ min: 0, max: 4 })
  })
})

describe('keepsTimeCourse', () => {
  it('drops a plot only when every item it drew was grouped', () => {
    expect(keepsTimeCourse(1, 0, false)).toBe(false)
    expect(keepsTimeCourse(2, 1, false)).toBe(true)
    expect(keepsTimeCourse(0, 0, false)).toBe(true)
    expect(keepsTimeCourse(1, 0, true)).toBe(true)
  })
})
