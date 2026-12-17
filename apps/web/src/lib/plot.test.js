import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import * as protocolKit from '@physiomelinks/protocol-kit'
import {
  obsModelVar,
  isPlottableOverlay,
  derivePlotVariables,
  overlayItemsFor,
  attachOutputSeries,
  buildChartData,
  computeFeature,
  controlledSeries,
  buildExtraPlotCells,
  lighten,
  shadeForStart,
  unitForVars,
  hasMixedUnits,
  withOverlayVars,
  timeUnit,
  emulatorFeatureFor,
  constantLineRange,
  sliceByTime,
  overlayPlotType,
  overlayPlotTypes,
  hasSeparateChart,
  POINTS_FROM,
  attachModelValues,
  isSameScaleItem,
  offScaleGroups,
  buildFeatureChartData,
  modelFeatureFor,
  SEPARATE_VS_SUBEXP,
  SEPARATE_VS_PARAMS_TO_CHANGE,
  subexpInput,
  featureInput,
  phaseLabel,
  phaseSpans,
  controlledSummary,
  isFitted,
  isPlaceholderStd,
  targetSource,
  phaseLabelShown,
  dataTitle,
} from './plot'

// Mirrors the SN_simple obs_data shape (3 experiments, predictions + overlays).
const obs = {
  n_experiments: 3,
  experiment_labels: ['SHR', 'SHR M', 'I_ramp'],
  prediction_items: [
    { data_item_name: 'Cai', operands: ['var_SN/Cai'], trace_name_for_plotting: 'Ca_{ter}', experiment_idx: 0 },
    { data_item_name: 'V', operands: ['soma_SN/V'], trace_name_for_plotting: 'V', experiment_idx: 0 },
  ],
  data_items: [
    { data_item_name: 'soma_SN/V', operands: ['soma_SN/V'], data_type: 'constant', plot_type: 'horizontal', value: 20, experiment_idx: 2 },
    { data_item_name: 'soma_SN/V', operands: ['time', 'soma_SN/V'], data_type: 'constant', plot_type: 'vertical', value: 2.02, experiment_idx: 0 },
    { data_item_name: 'soma_SN/V', operands: ['time', 'soma_SN/V'], data_type: 'constant', plot_type: 'None', value: 0, experiment_idx: 0 },
  ],
}

describe('obs plot helpers', () => {
  it('obsModelVar picks the non-time operand', () => {
    expect(obsModelVar({ operands: ['time', 'soma_SN/V'] })).toBe('soma_SN/V')
    expect(obsModelVar({ operands: ['Lotka_Volterra_module/x'], data_item_name: 'x_max' })).toBe(
      'Lotka_Volterra_module/x',
    )
    expect(obsModelVar({ data_item_name: 'var_SN/Cai' })).toBe('var_SN/Cai')
  })

  it('isPlottableOverlay skips frequency and plot_type None', () => {
    expect(isPlottableOverlay({ plot_type: 'horizontal' })).toBe(true)
    expect(isPlottableOverlay({ plot_type: 'vertical' })).toBe(true)
    expect(isPlottableOverlay({ plot_type: 'None' })).toBe(false)
    expect(isPlottableOverlay({ plot_type: 'horizontal', data_type: 'frequency' })).toBe(false)
  })

  it('derivePlotVariables unions predictions + plottable data items', () => {
    const vars = derivePlotVariables(obs)
    expect(vars.map((v) => v.qname)).toEqual(['var_SN/Cai', 'soma_SN/V'])
    expect(vars.find((v) => v.qname === 'var_SN/Cai').label).toBe('Ca_{ter}')
  })

  it('derivePlotVariables keeps a scored item\'s label over a prediction item\'s on one operand (#600)', () => {
    const vars = derivePlotVariables({
      prediction_items: [{ operands: ['heart/q_lv'], trace_name_for_plotting: 'q_{pred}' }],
      data_items: [
        { data_item_name: 'sv', operands: ['heart/q_lv'], plot_type: 'horizontal', trace_name_for_plotting: 'q_{LV}' },
      ],
    })
    expect(vars).toHaveLength(1)
    expect(vars[0].label).toBe('q_{LV}')
  })

  it('overlayItemsFor filters by experiment + variable, skipping None', () => {
    const e0 = overlayItemsFor(obs, 0, 'soma_SN/V')
    expect(e0).toHaveLength(1)
    expect(e0[0].plot_type).toBe('vertical')

    const e2 = overlayItemsFor(obs, 2, 'soma_SN/V')
    expect(e2).toHaveLength(1)
    expect(e2[0].plot_type).toBe('horizontal')

    expect(overlayItemsFor(obs, 1, 'soma_SN/V')).toHaveLength(0)
  })
})

describe('data-only obs_data (3compartment shape)', () => {
  // Bare-array obs: no prediction_items, horizontal / horizontal_from_min items.
  const obs3 = {
    has_protocol: false,
    data_items: [
      { data_item_name: 'flow aortic root', operands: ['aortic_root/v'], data_type: 'constant', plot_type: 'horizontal', value: 1e-4 },
      { data_item_name: 'stroke volume', operands: ['heart/q_lv'], data_type: 'constant', plot_type: 'horizontal_from_min', value: 1.04e-4 },
      { data_item_name: 'pressure aortic root', operands: ['aortic_root/u'], data_type: 'constant', plot_type: 'horizontal', value: 16000 },
    ],
  }

  it('horizontal_from_min counts as a plottable overlay', () => {
    expect(isPlottableOverlay({ plot_type: 'horizontal_from_min' })).toBe(true)
  })

  it('derives one plot variable per referenced operand', () => {
    expect(derivePlotVariables(obs3).map((v) => v.qname)).toEqual([
      'aortic_root/v',
      'heart/q_lv',
      'aortic_root/u',
    ])
  })

  it('overlays attach by variable for the single (experiment 0) run', () => {
    const items = overlayItemsFor(obs3, 0, 'aortic_root/u')
    expect(items).toHaveLength(1)
    expect(items[0].value).toBe(16000)
  })
})

describe('controlledSeries (params_to_change)', () => {
  const pi = {
    pre_times: [0, 0, 0],
    sim_times: [[1, 2], [1, 2], [1, 1]],
    params_to_change: {
      'soma_SN/I_in': [[0, -0.15], [0, -0.15], [0.0, 'ramp_port']],
      'soma_SN/g_M': [[0.08, 0.08], [0.12, 0.12], [0.08, 0.08]],
    },
    protocol_traces: { ramp_port: { t: [0, 0.5, 1], values: [0, -0.15, -0.3] } },
  }

  it('builds a step series held over each sub-experiment', () => {
    const iin = controlledSeries(pi, 0).find((s) => s.qname === 'soma_SN/I_in')
    // sub0: 0 over [0,1]; sub1: -0.15 over [1,3]
    expect(iin.time).toEqual([0, 1, 1, 3])
    expect(iin.values).toEqual([0, 0, -0.15, -0.15])
  })

  it('uses protocol_traces for a string sub-value, offset to the sub start', () => {
    const iin = controlledSeries(pi, 2).find((s) => s.qname === 'soma_SN/I_in')
    expect(iin.time).toEqual([0, 1, 1, 1.5, 2])
    expect(iin.values).toEqual([0, 0, 0, -0.15, -0.3])
  })

  // The controlled-variable plot is where a user checks that the protocol is
  // what they meant, so a declared shape has to draw the same as the point table
  // it replaces -- otherwise the plot silently stops showing the pacing.
  it('draws a protocol_shapes entry as its waveform', () => {
    const shaped = {
      pre_times: [0],
      sim_times: [[2000]],
      params_to_change: { 'engine/pace': [['stim']] },
      protocol_shapes: {
        stim: { events: [{ level: 1, start: 100, length: 2, period: 1000, multiplier: 0 }] },
      },
    }
    const s = controlledSeries(shaped, 0)[0]
    expect(s.qname).toBe('engine/pace')
    // Two beats: up at 100 and again at 1100, back down each time.
    const highs = s.time.filter((_t, i) => s.values[i] === 1)
    expect(highs.length).toBe(4) // rise and fall points of two stimuli
    expect(Math.min(...highs)).toBeCloseTo(100, 1)
    expect(s.time[s.time.length - 1]).toBe(2000)
  })

  it('offsets a shape to the start of its sub-experiment', () => {
    const shaped = {
      pre_times: [0],
      sim_times: [[10, 10]],
      params_to_change: { 'a/x': [[0, 'stim']] },
      protocol_shapes: { stim: { events: [{ level: 1, start: 2, length: 1, period: 0 }] } },
    }
    const s = controlledSeries(shaped, 0)[0]
    const highs = s.time.filter((_t, i) => s.values[i] === 1)
    expect(Math.min(...highs)).toBeCloseTo(12, 1) // 10 (sub start) + 2
  })

  it('returns one series per controlled parameter', () => {
    expect(controlledSeries(pi, 0).map((s) => s.qname)).toEqual([
      'soma_SN/I_in',
      'soma_SN/g_M',
    ])
  })

  it('is empty without protocol_info / params_to_change', () => {
    expect(controlledSeries(null, 0)).toEqual([])
    expect(controlledSeries({ params_to_change: {} }, 0)).toEqual([])
  })
})

describe('emulatorFeatureFor', () => {
  const item = {
    trace_name_for_plotting: 'x_{SS}',
    operation: 'steady_state_avg',
    operands: ['benchmark/x'],
  }

  it("matches circulatory_autogen's own feature label", () => {
    const features = { 'x_{SS} (steady_state_avg benchmark/x)': 1.5 }
    expect(emulatorFeatureFor(features, item)).toBe(1.5)
  })

  it('matches the disambiguated label CA writes when one repeats', () => {
    // CA appends "[exp e, sub s]" only when two data_items would share a label,
    // so both spellings have to resolve or a multi-experiment study loses its
    // overlay without saying why.
    const features = { 'x_{SS} (steady_state_avg benchmark/x) [exp 1, sub 0]': 2.5 }
    expect(emulatorFeatureFor(features, item)).toBe(2.5)
  })

  it('returns null for a feature the emulator does not carry', () => {
    expect(emulatorFeatureFor({ 'something else': 1 }, item)).toBe(null)
    expect(emulatorFeatureFor(null, item)).toBe(null)
  })
})

describe('computeFeature', () => {
  const time = [0, 1, 2, 3]
  it('computes max/min with the time of occurrence', () => {
    expect(computeFeature('max', time, [1, 5, 3, 2])).toEqual({ value: 5, at: 1 })
    expect(computeFeature('min', time, [4, 5, 1, 2])).toEqual({ value: 1, at: 2 })
  })
  it('computes mean and max_minus_min', () => {
    expect(computeFeature('mean', time, [1, 2, 3, 4]).value).toBeCloseTo(2.5)
    expect(computeFeature('max_minus_min', time, [1, 2, 3, 4]).value).toBe(3)
  })
  it('returns null for unsupported (e.g. spike frequency) operations', () => {
    expect(computeFeature('calc_spike_frequency_windowed', time, [1, 2])).toBeNull()
  })
})

describe('buildChartData calculated features', () => {
  it('plots the calculated feature beside the experimental value', () => {
    const sim = { time: [0, 1, 2], outputs: { 'aortic_root/v': [1e-4, 5e-4, 2e-4] } }
    const item = {
      trace_name_for_plotting: 'v_{AR}',
      data_type: 'constant',
      operation: 'max',
      operands: ['aortic_root/v'],
      plot_type: 'horizontal',
      value: 4e-4,
    }
    const { datasets } = buildChartData(sim, { dataItems: [item], varLabel: 'v_{AR}' })
    const obs = datasets.find((d) => d.kind === 'obs-constant')
    const calc = datasets.find((d) => d.kind === 'calc-constant')
    expect(obs.data[0].y).toBe(4e-4) // experimental max
    expect(calc.data[0].y).toBe(5e-4) // calculated max from the trace
    expect(obs.legendStyle).toBe('dash')
    expect(calc.legendStyle).toBe('line')
    expect(calc.mathLabel).toBe('v_{AR}')
  })

  it('draws the emulator prediction beside the measurement and the model', () => {
    // The comparison the Emulator tab exists to make: three lines in one colour
    // -- what was measured, what the model says, and what the surrogate says the
    // model says -- so a user dragging a parameter can see where they diverge.
    const sim = { time: [0, 1, 2], outputs: { 'aortic_root/v': [1e-4, 5e-4, 2e-4] } }
    const item = {
      trace_name_for_plotting: 'v_{AR}',
      data_type: 'constant',
      operation: 'max',
      operands: ['aortic_root/v'],
      plot_type: 'horizontal',
      value: 4e-4,
    }
    const { datasets } = buildChartData(sim, {
      dataItems: [item],
      emulatorFeatures: { 'v_{AR} (max aortic_root/v)': 4.6e-4 },
    })
    const obs = datasets.find((d) => d.kind === 'obs-constant')
    const calc = datasets.find((d) => d.kind === 'calc-constant')
    const emu = datasets.find((d) => d.kind === 'emu-constant')
    expect(obs.data[0].y).toBe(4e-4)
    expect(calc.data[0].y).toBe(5e-4)
    expect(emu.data[0].y).toBe(4.6e-4)
    // Three distinguishable styles, or the lines cannot be told apart.
    expect(obs.legendStyle).toBe('dash')
    expect(calc.legendStyle).toBe('line')
    expect(emu.legendStyle).toBe('dot')
    // Same colour as its own item's other two lines: the grouping is by feature.
    expect(emu.borderColor).toBe(calc.borderColor)
  })

  it('draws no emulator line when no emulator is in use', () => {
    const sim = { time: [0, 1], outputs: { 'aortic_root/v': [1e-4, 5e-4] } }
    const item = {
      trace_name_for_plotting: 'v_{AR}',
      data_type: 'constant',
      operation: 'max',
      operands: ['aortic_root/v'],
      plot_type: 'horizontal',
      value: 4e-4,
    }
    const { datasets } = buildChartData(sim, { dataItems: [item] })
    expect(datasets.some((d) => d.kind === 'emu-constant')).toBe(false)
  })

  it('shifts the emulator line by the same base as the model for max_minus_min', () => {
    // max_minus_min is drawn as an offset from the trace minimum, so an
    // unshifted emulator value would sit somewhere the eye cannot compare it.
    const sim = { time: [0, 1, 2], outputs: { 'heart/q_lv': [10, 40, 20] } }
    const item = {
      trace_name_for_plotting: 'q',
      data_type: 'constant',
      operation: 'max_minus_min',
      operands: ['heart/q_lv'],
      plot_type: 'horizontal',
      value: 25,
    }
    const { datasets } = buildChartData(sim, {
      dataItems: [item],
      emulatorFeatures: { 'q (max_minus_min heart/q_lv)': 28 },
    })
    const emu = datasets.find((d) => d.kind === 'emu-constant')
    expect(emu.data[0].y).toBe(38) // min(10) + 28
  })

  it('drops the emulator overlay on a phase-plane cell, as it does the obs ones', () => {
    const sim = { time: [0, 1], outputs: { 'a/y': [1, 2] } }
    const item = {
      trace_name_for_plotting: 'y',
      data_type: 'constant',
      operation: 'max',
      operands: ['a/y'],
      plot_type: 'horizontal',
      value: 2,
    }
    const { datasets } = buildChartData(sim, {
      dataItems: [item],
      emulatorFeatures: { 'y (max a/y)': 2.1 },
      xSource: [0, 1],
    })
    expect(datasets.some((d) => d.kind === 'emu-constant')).toBe(false)
  })

  it('stepped option disables line smoothing (for controlled step series)', () => {
    const sim = { time: [0, 1, 1, 3], outputs: { 'soma_SN/I_in': [0, 0, -0.15, -0.15] } }
    const smooth = buildChartData(sim, {}).datasets.find((d) => d.kind === 'simulation')
    const stepped = buildChartData(sim, { stepped: true }).datasets.find((d) => d.kind === 'simulation')
    expect(smooth.tension).toBe(0.15)
    expect(stepped.tension).toBe(0)
  })

  it('simulation dataset carries the LaTeX varLabel and a line legend style', () => {
    const sim = { time: [0, 1], outputs: { 'aortic_root/v': [1, 2] } }
    const { datasets } = buildChartData(sim, { varLabel: 'v_{AR}' })
    const s = datasets.find((d) => d.kind === 'simulation')
    expect(s.mathLabel).toBe('v_{AR}')
    expect(s.legendStyle).toBe('line')
  })

  // Issue #196: with several variables on one plot, `varLabel` (the cell's
  // y-axis label) can only name the first — otherwise every legend entry reads
  // as the primary variable and the overlay is unidentifiable.
  it('names overlaid variables by their own qname, not by the cell label', () => {
    const sim = {
      time: [0, 1],
      outputs: { 'aortic_root/v': [1, 2], 'heart/P_lv': [3, 4] },
    }
    const traces = buildChartData(sim, { varLabel: 'v_{AR}' }).datasets.filter(
      (d) => d.kind === 'simulation',
    )
    expect(traces.map((d) => d.mathLabel)).toEqual(['v_{AR}', 'heart/P_lv'])
  })

  it('gives each variable on a plot its own colour', () => {
    const sim = {
      time: [0, 1],
      outputs: { 'aortic_root/v': [1, 2], 'heart/P_lv': [3, 4], 'heart/V_lv': [5, 6] },
    }
    const colors = buildChartData(sim, {})
      .datasets.filter((d) => d.kind === 'simulation')
      .map((d) => d.borderColor)
    expect(new Set(colors).size).toBe(3)
  })
})

// Issue #196: overlay several variables on one plot cell.
describe('withOverlayVars', () => {
  const units = { 'm/x': 'mM', 'm/y': 'mM', 'm/p': 'kPa' }
  const outputs = { 'm/x': [1, 2], 'm/y': [3, 4], 'm/p': [5, 6] }
  const cell = () => ({
    key: 'single',
    title: 'x',
    varLabel: 'x',
    yUnit: 'mM',
    simResult: { time: [0, 1], outputs: { 'm/x': [1, 2] } },
  })

  it('appends the overlaid series after the cell\'s own', () => {
    const out = withOverlayVars(cell(), ['m/y'], outputs, units)
    expect(Object.keys(out.simResult.outputs)).toEqual(['m/x', 'm/y'])
    expect(out.simResult.outputs['m/y']).toEqual([3, 4])
    expect(out.overlayVars).toEqual(['m/y'])
    // The rest of the cell is untouched — an overlay must not relabel the plot.
    expect(out.title).toBe('x')
    expect(out.simResult.time).toEqual([0, 1])
  })

  it('keeps the shared unit when the variables agree, and drops it when they do not', () => {
    expect(withOverlayVars(cell(), ['m/y'], outputs, units).yUnit).toBe('mM')
    const mixed = withOverlayVars(cell(), ['m/p'], outputs, units)
    expect(mixed.yUnit).toBe('')
    expect(mixed.mixedUnits).toBe(true)
  })

  it('returns the cell untouched when there is nothing to add', () => {
    const c = cell()
    expect(withOverlayVars(c, [], outputs, units)).toBe(c)
    expect(withOverlayVars(c, undefined, outputs, units)).toBe(c)
    // Already drawn here: overlaying it again would double the line.
    expect(withOverlayVars(c, ['m/x'], outputs, units)).toBe(c)
  })

  // A variable added just before a re-run has no series yet; an empty trace is
  // the honest rendering, and blowing up on the missing key is not.
  it('tolerates a variable the run has not returned yet', () => {
    const out = withOverlayVars(cell(), ['m/z'], outputs, units)
    expect(out.simResult.outputs['m/z']).toEqual([])
  })
})

describe('hasMixedUnits', () => {
  const units = { 'm/x': 'mM', 'm/y': 'mM', 'm/p': 'kPa', 'm/d': 'dimensionless' }

  it('is true only when two variables declare different real units', () => {
    expect(hasMixedUnits(units, ['m/x', 'm/y'])).toBe(false)
    expect(hasMixedUnits(units, ['m/x', 'm/p'])).toBe(true)
  })

  // An unknown or dimensionless unit contradicts nothing, so it must not raise
  // a warning about units the model never claimed.
  it('ignores unknown and dimensionless units', () => {
    expect(hasMixedUnits(units, ['m/x', 'm/d'])).toBe(false)
    expect(hasMixedUnits(units, ['m/x', 'm/unknown'])).toBe(false)
    expect(hasMixedUnits(undefined, ['m/x', 'm/p'])).toBe(false)
  })
})

describe('buildChartData reference lines', () => {
  const simResult = { time: [0, 1, 2], outputs: { 'soma_SN/V': [-80, -50, -79] } }

  it('renders a vertical line spanning the y-range at x=value', () => {
    const { datasets } = buildChartData(simResult, {
      dataItems: [{ trace_name_for_plotting: 't_peak', plot_type: 'vertical', value: 2.02, data_type: 'constant' }],
    })
    const v = datasets.find((d) => d.kind === 'obs-vertical')
    expect(v).toBeTruthy()
    expect(v.data[0]).toEqual({ x: 2.02, y: -80 })
    expect(v.data[1]).toEqual({ x: 2.02, y: -50 })
  })

  it('renders a horizontal line for a constant overlay', () => {
    const { datasets } = buildChartData(simResult, {
      dataItems: [{ trace_name_for_plotting: 'V_max', plot_type: 'horizontal', value: 20, data_type: 'constant' }],
    })
    expect(datasets.some((d) => d.kind === 'obs-constant' && Array.isArray(d.borderDash))).toBe(true)
  })
})

describe('series_output overlay (issue #111)', () => {
  it('attachOutputSeries attaches the transformed series by data_item index', () => {
    const allItems = [
      { data_item_name: 'a', operands: ['m/a'] },
      { data_item_name: 'b', operands: ['m/b'] },
    ]
    const seriesByIndex = { 1: [60, 30, 20] } // only the 2nd item has one
    const attached = attachOutputSeries([allItems[1], allItems[0]], seriesByIndex, allItems)
    expect(attached[0].output_series).toEqual([60, 30, 20])
    expect(attached[1].output_series).toBeUndefined()
    // originals untouched (clones only when a series is attached)
    expect(allItems[1].output_series).toBeUndefined()
  })

  it('attachOutputSeries is a no-op without a series map', () => {
    const items = [{ data_item_name: 'a' }]
    expect(attachOutputSeries(items, undefined, items)).toBe(items)
  })

  it('plots the operation series_output series in place of the raw operand', () => {
    // Raw operand is the period; the operation transforms it to 60/period.
    const sim = { time: [0, 1, 2, 3], outputs: { 'heart/period': [1, 2, 3, 4] } }
    const item = {
      trace_name_for_plotting: 'HR',
      data_type: 'constant',
      operation: 'mean_heart_rate_bpm_in_range',
      operands: ['heart/period'],
      plot_type: 'horizontal',
      value: 60,
      output_series: [60, 30, 20, 15],
    }
    const { datasets } = buildChartData(sim, { dataItems: [item], varLabel: 'HR' })
    const lines = datasets.filter((d) => d.kind === 'simulation')
    // Exactly one model line, and it carries the transformed series, not the raw.
    expect(lines).toHaveLength(1)
    expect(lines[0].data.map((p) => p.y)).toEqual([60, 30, 20, 15])
    expect(lines[0].data.map((p) => p.y)).not.toEqual([1, 2, 3, 4])
    expect(lines[0].mathLabel).toBe('HR')
  })

  it('falls back to the raw operand when no series_output is attached', () => {
    const sim = { time: [0, 1, 2, 3], outputs: { 'heart/period': [1, 2, 3, 4] } }
    const item = {
      trace_name_for_plotting: 'HR',
      data_type: 'constant',
      operation: 'mean_heart_rate_bpm_in_range',
      operands: ['heart/period'],
      plot_type: 'horizontal',
      value: 60,
    }
    const { datasets } = buildChartData(sim, { dataItems: [item], varLabel: 'HR' })
    const line = datasets.find((d) => d.kind === 'simulation')
    expect(line.data.map((p) => p.y)).toEqual([1, 2, 3, 4])
  })
})

describe('buildExtraPlotCells', () => {
  const outputs = { 'm/x': [1, 2, 3], 'm/y': [4, 5, 6] }
  const time = [0, 1, 2]
  const extras = [
    { id: 1, groupKey: 'exp0', qname: 'm/x', label: 'm/x' },
    { id: 2, groupKey: 'exp1', qname: 'm/y', label: 'm/y' },
    { id: 3, groupKey: 'exp0', qname: 'm/y', label: 'm/y' },
  ]

  it('only returns cells whose groupKey matches the experiment', () => {
    const cells = buildExtraPlotCells(extras, 'exp0', time, outputs)
    expect(cells.map((c) => c.removeId)).toEqual([1, 3])
  })

  it('builds a single-variable simResult from the group outputs', () => {
    const [cell] = buildExtraPlotCells(extras, 'exp1', time, outputs)
    expect(cell.simResult).toEqual({ time, outputs: { 'm/y': [4, 5, 6] } })
    expect(cell.removeId).toBe(2)
    expect(cell.key).toBe('extra:2')
  })

  it('falls back to an empty series when the variable is absent', () => {
    const [cell] = buildExtraPlotCells(
      [{ id: 9, groupKey: 'exp0', qname: 'm/z', label: 'm/z' }],
      'exp0',
      time,
      outputs,
    )
    expect(cell.simResult.outputs).toEqual({ 'm/z': [] })
  })

  it('returns nothing when no extras match', () => {
    expect(buildExtraPlotCells(extras, 'data-only', time, outputs)).toEqual([])
    expect(buildExtraPlotCells(undefined, 'exp0', time, outputs)).toEqual([])
  })

  it('carries the plotted variable units onto the cell (issue #125)', () => {
    const units = { 'm/x': 'mmHg', 'm/y': 'mM' }
    const [cell] = buildExtraPlotCells(extras, 'exp1', time, outputs, units)
    expect(cell.yUnit).toBe('mM')
    expect(buildExtraPlotCells(extras, 'exp1', time, outputs)[0].yUnit).toBe('')
  })

  // Issue #124: an extra plot may set `xqname` to plot y against another
  // variable (a PV loop) instead of against time.
  it('wires outputs[xqname] in as the x series when set', () => {
    const [cell] = buildExtraPlotCells(
      [{ id: 4, groupKey: 'exp0', qname: 'm/y', xqname: 'm/x', label: 'm/y' }],
      'exp0',
      time,
      outputs,
    )
    expect(cell.simResult).toEqual({
      time,
      outputs: { 'm/y': [4, 5, 6] },
      xValues: [1, 2, 3],
    })
    expect(cell.xLabel).toBe('m/x')
    // The title is the y variable alone; the x one is named under the x axis.
    expect(cell.title).toBe('m/y')
  })

  // The x axis of a phase-plane cell is a model variable, so it takes that
  // variable's unit -- not the time unit the caller would otherwise supply.
  it('takes the x-axis units from the x variable (issues #124 + #125)', () => {
    const [cell] = buildExtraPlotCells(
      [{ id: 4, groupKey: 'exp0', qname: 'm/y', xqname: 'm/x', label: 'm/y' }],
      'exp0',
      time,
      outputs,
      { 'm/x': 'mL', 'm/y': 'mmHg' },
    )
    expect(cell.xUnit).toBe('mL')
    expect(cell.yUnit).toBe('mmHg')
  })

  it('leaves a time-series cell untouched (no x series, no x label)', () => {
    const [cell] = buildExtraPlotCells(extras, 'exp1', time, outputs)
    expect('xValues' in cell.simResult).toBe(false)
    expect('xLabel' in cell).toBe(false)
    expect('xUnit' in cell).toBe(false)
  })

  it('falls back to an empty x series when the x variable is absent', () => {
    const [cell] = buildExtraPlotCells(
      [{ id: 5, groupKey: 'exp0', qname: 'm/y', xqname: 'm/z', label: 'm/y' }],
      'exp0',
      time,
      outputs,
    )
    expect(cell.simResult.xValues).toEqual([])
  })
})

describe('unitForVars / timeUnit (issue #125)', () => {
  const units = {
    'main/t': 'second',
    'main/p_o2': 'kPa',
    'main/c_o2': 'mM',
    'main/other': 'mM',
  }

  it('returns the units of the primary variable', () => {
    expect(unitForVars(units, ['main/p_o2'])).toBe('kPa')
  })

  it('returns the shared units when every plotted variable agrees', () => {
    expect(unitForVars(units, ['main/c_o2', 'main/other'])).toBe('mM')
  })

  it('returns nothing when the plotted variables have mixed units', () => {
    expect(unitForVars(units, ['main/p_o2', 'main/c_o2'])).toBe('')
  })

  it('degrades gracefully with unknown variables or no units map', () => {
    expect(unitForVars(units, ['main/nope'])).toBe('')
    expect(unitForVars(units, [])).toBe('')
    expect(unitForVars(undefined, ['main/p_o2'])).toBe('')
  })

  it('finds the time units from a variable named time or t', () => {
    expect(timeUnit(units)).toBe('second')
    expect(timeUnit({ 'environment/time': 'ms', 'm/x': 'mM' })).toBe('ms')
    expect(timeUnit({ 'm/x': 'mM' })).toBe('')
    expect(timeUnit(undefined)).toBe('')
  })
})

// Issue #124: phase-plane plots — y against any other variable, not time.
describe('buildChartData with a non-time x axis', () => {
  const sim = {
    time: [0, 1, 2, 3],
    outputs: { 'heart/P_lv': [10, 40, 30, 10] },
    xValues: [5, 9, 7, 5],
  }

  it('plots against simResult.xValues instead of time', () => {
    const { datasets } = buildChartData(sim)
    expect(datasets[0].data).toEqual([
      { x: 5, y: 10 },
      { x: 9, y: 40 },
      { x: 7, y: 30 },
      { x: 5, y: 10 },
    ])
  })

  it('accepts an xSource option too, taking precedence over time', () => {
    const { datasets } = buildChartData(
      { time: [0, 1], outputs: { 'm/y': [3, 4] } },
      { xSource: [8, 9] },
    )
    expect(datasets[0].data).toEqual([
      { x: 8, y: 3 },
      { x: 9, y: 4 },
    ])
  })

  it('truncates to the shorter of the x and y series', () => {
    const { datasets } = buildChartData({
      time: [0, 1, 2],
      outputs: { 'm/y': [1, 2, 3] },
      xValues: [7, 8],
    })
    expect(datasets[0].data).toEqual([
      { x: 7, y: 1 },
      { x: 8, y: 2 },
    ])
  })

  it('does not smooth the loop (tension 0, like stepped series)', () => {
    expect(buildChartData(sim).datasets[0].tension).toBe(0)
  })

  // Reference lines span/cross the time axis, so they are meaningless here —
  // drop them rather than draw them at the wrong x.
  it('drops obs overlays instead of drawing them against the wrong axis', () => {
    const { datasets } = buildChartData(sim, {
      dataItems: [
        {
          data_item_name: 'heart/P_lv',
          operands: ['heart/P_lv'],
          data_type: 'constant',
          plot_type: 'horizontal',
          operation: 'max',
          value: 42,
        },
      ],
    })
    expect(datasets).toHaveLength(1)
    expect(datasets[0].kind).toBe('simulation')
  })

  it('keeps the default time path unchanged when no x series is given', () => {
    const plain = { time: [0, 1, 2], outputs: { 'm/y': [1, 2, 3] } }
    const { datasets } = buildChartData(plain)
    expect(datasets[0].data).toEqual([
      { x: 0, y: 1 },
      { x: 1, y: 2 },
      { x: 2, y: 3 },
    ])
    expect(datasets[0].tension).toBe(0.15)
  })
})

describe('lighten / shadeForStart', () => {
  it('lighten blends toward white; t=0 is identity, t=1 is white', () => {
    expect(lighten('#5b9bd5', 0)).toBe('#5b9bd5')
    expect(lighten('#5b9bd5', 1)).toBe('#ffffff')
    expect(lighten('#000000', 0.5)).toBe('#808080')
  })

  it('shadeForStart returns the base for start 0 and lighter shades after', () => {
    // Single start -> base colour unchanged.
    expect(shadeForStart('#5b9bd5', 0, 1)).toBe('#5b9bd5')
    // First of several starts is the base; later starts are strictly lighter.
    expect(shadeForStart('#5b9bd5', 0, 4)).toBe('#5b9bd5')
    const mid = shadeForStart('#5b9bd5', 2, 4)
    const last = shadeForStart('#5b9bd5', 3, 4)
    expect(mid).not.toBe('#5b9bd5')
    // Monotonically lighter: the last start's red channel exceeds the mid one's.
    expect(parseInt(last.slice(1, 3), 16)).toBeGreaterThan(parseInt(mid.slice(1, 3), 16))
  })
})

// Saved runs overlaid for comparison (issue #126).
describe('buildChartData with saved-run overlays', () => {
  const sim = { time: [0, 1, 2], outputs: { 'm/x': [1, 2, 3] } }
  const saved = [{ prefix: 'run_a', color: '#70ad47', time: [0, 1, 2], values: [4, 5, 6] }]

  it('adds one dataset per shown run, in that run colour', () => {
    const { datasets } = buildChartData(sim, { savedSeries: saved })
    const overlay = datasets.filter((d) => d.kind === 'saved')
    expect(overlay).toHaveLength(1)
    expect(overlay[0].borderColor).toBe('#70ad47')
    expect(overlay[0].data).toEqual([
      { x: 0, y: 4 },
      { x: 1, y: 5 },
      { x: 2, y: 6 },
    ])
  })

  it('labels it with the file prefix, so the legend names the run', () => {
    const { datasets } = buildChartData(sim, { savedSeries: saved })
    const overlay = datasets.find((d) => d.kind === 'saved')
    expect(overlay.label).toBe('run_a')
    expect(overlay.mathLabel).toBe('run_a')
  })

  // The live trace is the one being read; a saved run is a backdrop.
  it('draws it dashed and thinner than the live trace', () => {
    const { datasets } = buildChartData(sim, { savedSeries: saved })
    const live = datasets.find((d) => d.kind === 'simulation')
    const overlay = datasets.find((d) => d.kind === 'saved')
    expect(overlay.borderDash).toBeTruthy()
    expect(overlay.borderWidth).toBeLessThan(live.borderWidth)
  })

  // It was recorded from a different run, whose sampling need not match.
  it('plots it against its own time base', () => {
    const { datasets } = buildChartData(sim, {
      savedSeries: [{ prefix: 'r', color: '#000', time: [10, 20], values: [1, 2] }],
    })
    const overlay = datasets.find((d) => d.kind === 'saved')
    expect(overlay.data).toEqual([
      { x: 10, y: 1 },
      { x: 20, y: 2 },
    ])
  })

  it('falls back to this run x when the saved one has no time', () => {
    const { datasets } = buildChartData(sim, {
      savedSeries: [{ prefix: 'r', color: '#000', values: [7, 8, 9] }],
    })
    expect(datasets.find((d) => d.kind === 'saved').data[0]).toEqual({ x: 0, y: 7 })
  })

  it('skips an empty saved series rather than drawing nothing visible', () => {
    const { datasets } = buildChartData(sim, {
      savedSeries: [{ prefix: 'r', color: '#000', values: [] }],
    })
    expect(datasets.some((d) => d.kind === 'saved')).toBe(false)
  })

  it('leaves the live trace untouched', () => {
    const plain = buildChartData(sim).datasets.find((d) => d.kind === 'simulation')
    const withSaved = buildChartData(sim, { savedSeries: saved }).datasets.find(
      (d) => d.kind === 'simulation',
    )
    expect(withSaved.data).toEqual(plain.data)
    expect(withSaved.borderColor).toBe(plain.borderColor)
  })

  // A saved run carries its own x series now (#150), so a phase-plane cell can
  // overlay it -- against that x, never against this run's.
  it('plots a phase-plane overlay against the saved run own x series', () => {
    const { datasets } = buildChartData(
      { ...sim, xValues: [5, 6, 7] },
      {
        savedSeries: [
          { prefix: 'r', color: '#000', time: [0, 1, 2], values: [4, 5, 6], xValues: [9, 8, 7] },
        ],
      },
    )
    const overlay = datasets.find((d) => d.kind === 'saved')
    expect(overlay.data).toEqual([
      { x: 9, y: 4 },
      { x: 8, y: 5 },
      { x: 7, y: 6 },
    ])
  })

  // Pairing this run's x with a saved run's y would draw a curve neither of
  // them followed.
  it('drops a phase-plane overlay that has no x series of its own', () => {
    const { datasets } = buildChartData(
      { ...sim, xValues: [5, 6, 7] },
      { savedSeries: saved },
    )
    expect(datasets.some((d) => d.kind === 'saved')).toBe(false)
  })

  // The regression the user hit: several ticked runs, one trace.
  it('draws every shown run, not just one', () => {
    const { datasets } = buildChartData(sim, {
      savedSeries: [
        { prefix: 'a', color: '#111', time: [0, 1, 2], values: [4, 5, 6] },
        { prefix: 'b', color: '#222', time: [0, 1, 2], values: [7, 8, 9] },
        { prefix: 'c', color: '#333', time: [0, 1, 2], values: [1, 1, 1] },
      ],
    })
    expect(datasets.filter((d) => d.kind === 'saved')).toHaveLength(3)
  })

  it('is a no-op when nothing is shown', () => {
    expect(buildChartData(sim, { savedSeries: [] }).datasets).toEqual(
      buildChartData(sim).datasets,
    )
  })
})

// Issue #126: callers look up per-variable extras by qname.
describe('buildExtraPlotCells qname', () => {
  it('exposes the model variable the cell draws', () => {
    const [cell] = buildExtraPlotCells(
      [{ id: 1, groupKey: 'exp0', qname: 'm/y', label: 'm/y' }],
      'exp0',
      [0, 1],
      { 'm/y': [1, 2] },
    )
    expect(cell.qname).toBe('m/y')
  })

  it('exposes the x variable of a phase-plane cell (#150)', () => {
    const [cell] = buildExtraPlotCells(
      [{ id: 1, groupKey: 'exp0', qname: 'm/y', xqname: 'm/x', label: 'm/y' }],
      'exp0',
      [0, 1],
      { 'm/y': [1, 2], 'm/x': [3, 4] },
    )
    expect(cell.xqname).toBe('m/x')
    // A time-series cell has none, which is what marks it as one.
    const [plain] = buildExtraPlotCells(
      [{ id: 2, groupKey: 'exp0', qname: 'm/y', label: 'm/y' }],
      'exp0',
      [0, 1],
      { 'm/y': [1, 2] },
    )
    expect(plain.xqname).toBeNull()
  })
})

// Issue #27: a model that never declares a time unit reports `dimensionless`
// (a Myokit .mmt with a bare `time = 0 bind time`, converted to CellML).
describe('timeUnit with an undeclared unit', () => {
  it('treats dimensionless as no unit at all', () => {
    expect(timeUnit({ 'engine/time': 'dimensionless', 'm/x': 'mV' })).toBe('')
  })

  it('still finds a real declared unit', () => {
    expect(timeUnit({ 'environment/time': 'ms' })).toBe('ms')
  })

  it('skips a dimensionless time in favour of a declared one', () => {
    expect(timeUnit({ 'engine/time': 'dimensionless', 'environment/t': 'second' })).toBe(
      'second',
    )
  })
})

// A recorded trace carried at weight 0 (resources/3compartment_recorded_trace.omex).
// The measurement *is* a series: the point of carrying it is to see it behind the
// simulation, and it scores nothing. `buildChartData` has always known how to draw one
// -- but `isPlottableOverlay` refused it, so it never reached a cell and that drawing
// code was unreachable from the panel.
describe('a recorded trace carried at weight zero', () => {
  const trace = {
    data_item_name: 'recorded aortic root pressure',
    trace_name_for_plotting: 'u_{AR} recorded',
    data_type: 'series',
    operands: ['aortic_root/u'],
    operation: null,
    unit: 'J_per_m3',
    weight: 0,
    obs_dt: 0.02,
    value: [10500, 11000, 12000, 11500],
    plot_type: 'series',
  }

  it('is plottable, so it reaches a cell', () => {
    expect(isPlottableOverlay(trace)).toBe(true)
  })

  it('gives its variable a plot cell', () => {
    const vars = derivePlotVariables({ data_items: [trace] })
    // `qnames` carries every spelling of the variable this plot covers (#347);
    // one here, since only one names it.
    expect(vars).toEqual([
      { qname: 'aortic_root/u', label: 'u_{AR} recorded', qnames: ['aortic_root/u'] },
    ])
  })

  it('is selected as an overlay for the variable it was measured on', () => {
    const items = overlayItemsFor({ data_items: [trace] }, 0, 'aortic_root/u')
    expect(items).toHaveLength(1)
    expect(items[0].data_item_name).toBe('recorded aortic root pressure')
  })

  it('is drawn as points on the obs_dt time axis, against the model line', () => {
    const chart = buildChartData(
      { time: [0, 0.02, 0.04, 0.06], outputs: { 'aortic_root/u': [10400, 11100, 11900, 11600] } },
      { qnames: ['aortic_root/u'], dataItems: [trace] },
    )
    const drawn = chart.datasets.find((d) => d.kind === 'obs-series')
    expect(drawn, 'the recorded trace was not drawn').toBeTruthy()
    expect(drawn.data.map((p) => [Number(p.x.toFixed(3)), p.y])).toEqual([
      [0, 10500],
      [0.02, 11000],
      [0.04, 12000],
      [0.06, 11500],
    ])
    // Points, not a line: it is a measurement, and joining the samples would invite
    // reading the interpolation between them as data.
    expect(drawn.showLine).toBe(false)
    // And the model's own trace is still there to compare it against.
    expect(chart.datasets.some((d) => d.kind !== 'obs-series')).toBe(true)
  })

  it('a zero weight does not hide it -- weight is about the cost, not the plot', () => {
    expect(isPlottableOverlay({ ...trace, weight: 0 })).toBe(true)
    expect(isPlottableOverlay({ ...trace, weight: 5 })).toBe(true)
  })
})

// A time-of-peak item and a recorded series belong to their sub-experiment too, as CA
// scores them (#376): the issue's example, 0..20 s over sub-experiments [10, 10] with
// peaks at 3 s (sub 0) and 15 s (sub 1).
describe('vertical items and recorded series use their own sub-experiment (#376)', () => {
  const time = [...Array(21).keys()]
  const x = time.map((t) => (t === 3 ? 10 : t === 15 ? 5 : 0))
  const dataItems = [
    { variable: 'x', operation: 'first_peak_time', plot_type: 'vertical', data_type: 'constant',
      value: 15, subexperiment_idx: 1, name_for_plotting: 'fpt' },
    { variable: 'x', data_type: 'series', obs_dt: 1, value: [0, 0, 0, 0, 0, 5, 0, 0, 0, 0, 0],
      subexperiment_idx: 1, name_for_plotting: 'rec' },
  ]
  const xs = (datasets, kind) => datasets.find((d) => d.kind === kind).data.map((p) => p.x)

  it('finds the peak time within the item\'s sub-experiment, where CA scores it', () => {
    const { datasets } = buildChartData({ time, outputs: { x } }, { dataItems, subexpTimes: [10, 10] })
    expect(xs(datasets, 'obs-vertical')).toEqual([15, 15])
    expect(xs(datasets, 'calc-vertical')).toEqual([15, 15])
  })

  it('draws a recorded series from the start of its sub-experiment', () => {
    const { datasets } = buildChartData({ time, outputs: { x } }, { dataItems, subexpTimes: [10, 10] })
    expect(xs(datasets, 'obs-series')).toEqual([10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20])
  })

  it('keeps the whole run with a single sub-experiment', () => {
    const { datasets } = buildChartData({ time, outputs: { x } }, {
      dataItems: dataItems.map((d) => ({ ...d, subexperiment_idx: 0, value: d.data_type === 'series' ? d.value : 3 })),
      subexpTimes: [20],
    })
    expect(xs(datasets, 'calc-vertical')).toEqual([3, 3])
    expect(xs(datasets, 'obs-series')[0]).toBe(0)
  })
})

// A reference line has to describe the window its operation actually reduced
// (#347). Drawn across the whole experiment, a value measured on the second
// sub-experiment sits over the first as well -- which is how a max measured on
// one reads as though it were the other's.
describe('constant reference lines are confined to the window they describe (#347)', () => {
  // Two sub-experiments, 1 s each, laid end to end. u_AR ramps 0 -> 4 over the
  // first and 10 -> 14 over the second, so a max is unmistakably one or other.
  const TIME = [0, 0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2]
  const U_AR = [0, 1, 2, 3, 4, 10, 11, 12, 13]
  const SIM = { time: TIME, outputs: { 'ar/u': U_AR } }
  const SUBEXP = [1, 1]

  const item = (over) => ({
    data_item_name: over.data_item_name ?? 'x',
    trace_name_for_plotting: 'u_{AR}',
    operands: ['ar/u'],
    data_type: 'constant',
    plot_type: 'horizontal',
    experiment_idx: 0,
    subexperiment_idx: 0,
    value: 1,
    ...over,
  })

  const kinds = (datasets, kind) => datasets.filter((d) => d.kind === kind)
  const spanOf = (d) => [d.data[0].x, d.data[1].x]

  it('spans only the sub-experiment the item belongs to', () => {
    const first = item({ data_item_name: 'max sub0', operation: 'max', subexperiment_idx: 0 })
    const second = item({ data_item_name: 'max sub1', operation: 'max', subexperiment_idx: 1 })
    const { datasets } = buildChartData(SIM, {
      dataItems: [first, second],
      subexpTimes: SUBEXP,
    })

    const obs = kinds(datasets, 'obs-constant')
    expect(spanOf(obs[0])).toEqual([0, 1])
    expect(spanOf(obs[1])).toEqual([1, 2])
  })

  it('computes the feature from that sub-experiment, not the whole trace', () => {
    // The extraction half of the bug: over the whole trace both maxima are 13.
    const { datasets } = buildChartData(SIM, {
      dataItems: [
        item({ data_item_name: 'max sub0', operation: 'max', subexperiment_idx: 0 }),
        item({ data_item_name: 'max sub1', operation: 'max', subexperiment_idx: 1 }),
      ],
      subexpTimes: SUBEXP,
    })

    const calc = kinds(datasets, 'calc-constant').map((d) => d.data[0].y)
    expect(calc).toEqual([4, 13])
  })

  it('narrows further to start_frac/end_frac within the sub-experiment', () => {
    const { datasets } = buildChartData(SIM, {
      dataItems: [
        item({
          operation: 'max_in_range',
          subexperiment_idx: 1,
          operation_kwargs: { start_frac: 0.5, end_frac: 1 },
        }),
      ],
      subexpTimes: SUBEXP,
    })

    // Second sub-experiment is [1, 2]; the back half of it is [1.5, 2].
    expect(spanOf(kinds(datasets, 'obs-constant')[0])).toEqual([1.5, 2])
  })

  it('keeps the full axis when there is no protocol to narrow by', () => {
    const { datasets } = buildChartData(SIM, {
      dataItems: [item({ operation: 'max' })],
    })
    expect(spanOf(kinds(datasets, 'obs-constant')[0])).toEqual([0, 2])
  })

  it('leaves a vertical line alone -- it marks a time, not a window', () => {
    const { datasets } = buildChartData(SIM, {
      dataItems: [item({ operation: 'first_peak_time', plot_type: 'vertical', value: 0.5 })],
      subexpTimes: SUBEXP,
    })
    const v = kinds(datasets, 'obs-vertical')[0]
    expect(v.data[0].x).toBe(0.5)
    expect(v.data[1].x).toBe(0.5)
  })
})

// What the figure should contain, counted rather than eyeballed: one plot per
// trace, and on each of them one dashed ground-truth line and one solid model
// line per data_item measured on that trace (#347).
// The obs_data from the issue itself, not a stand-in: two sub-experiments of
// 10 s, seven data_items over three traces, and -- the part that made the figure
// wrong -- the sub-experiment-1 max naming its variable as `aortic_root_module/u`
// where the other u_{AR} items say `aortic_root/u`. The flat model connects those
// two components, so they are one variable under two spellings.
describe('the multi-sub-experiment study from #347', () => {
  // The repo's own resources/, resolved the way tourSteps.test.js does -- the
  // fixture is the file from the issue, kept where the other study fixtures live
  // rather than copied into the test.
  const OBS = JSON.parse(
    readFileSync(
      path.resolve(
        path.dirname(fileURLToPath(import.meta.url)),
        '../../../../resources/3compartment_obs_data_multi_subexp.json',
      ),
      'utf-8',
    ),
  )
  const SUBEXP = OBS.protocol_info.sim_times[0] // [10, 10]

  // A trace per plotted variable. u ramps 0 -> 4 over the first sub-experiment
  // and 10 -> 13 over the second, so a max is unmistakably one or the other.
  const TIME = [0, 5, 10, 15, 20]
  const OUTPUTS = {
    'aortic_root/u': [0, 2, 4, 11, 13],
    'aortic_root/v': [0, 5, 9, 3, 1],
    'heart/q_lv': [1, 4, 7, 2, 0],
  }

  const uniqueTraceLabels = new Set(
    OBS.data_items.map((d) => d.trace_name_for_plotting),
  )

  const cellFor = (v) => {
    const items = overlayItemsFor(OBS, 0, v.qnames ?? [v.qname])
    const { datasets } = buildChartData(
      { time: TIME, outputs: { [v.qname]: OUTPUTS[v.qname] } },
      { dataItems: items, subexpTimes: SUBEXP },
    )
    return {
      items: items.length,
      gt: datasets.filter((d) => d.kind === 'obs-constant').length,
      model: datasets.filter((d) => d.kind === 'calc-constant').length,
    }
  }

  it('draws one plot per unique trace label', () => {
    // Three labels: v_{AR}, q_{lv}, u_{AR}. Keyed by qname this gave four --
    // two of them both titled u_{AR}, with the features split between them.
    expect(uniqueTraceLabels.size).toBe(3)
    const vars = derivePlotVariables(OBS)
    expect(vars).toHaveLength(uniqueTraceLabels.size)
    expect(new Set(vars.map((v) => v.label))).toEqual(uniqueTraceLabels)
  })

  it('keeps both spellings of one variable on the same plot', () => {
    const u = derivePlotVariables(OBS).find((v) => v.label === 'u_{AR}')
    expect(u.qnames).toEqual(['aortic_root/u', 'aortic_root_module/u'])
  })

  it('draws one ground-truth and one model line per data_item on each plot', () => {
    const perLabel = Object.fromEntries(
      derivePlotVariables(OBS).map((v) => [v.label, cellFor(v)]),
    )

    // u_{AR} carries four features (mean, max, min on sub 0; max on sub 1),
    // v_{AR} two, q_{lv} one -- seven in all, each contributing exactly one
    // measured line and one model line, with nothing leaking between traces.
    expect(perLabel['u_{AR}']).toEqual({ items: 4, gt: 4, model: 4 })
    expect(perLabel['v_{AR}']).toEqual({ items: 2, gt: 2, model: 2 })
    expect(perLabel['q_{lv}']).toEqual({ items: 1, gt: 1, model: 1 })

    const total = Object.values(perLabel).reduce((a, c) => a + c.items, 0)
    expect(total).toBe(OBS.data_items.length)
  })

  it('puts each u_{AR} line on the sub-experiment it was measured on', () => {
    const u = derivePlotVariables(OBS).find((v) => v.label === 'u_{AR}')
    const items = overlayItemsFor(OBS, 0, u.qnames)
    const { datasets } = buildChartData(
      { time: TIME, outputs: { 'aortic_root/u': OUTPUTS['aortic_root/u'] } },
      { dataItems: items, subexpTimes: SUBEXP },
    )
    const model = datasets.filter((d) => d.kind === 'calc-constant')

    // mean/max/min over [0, 10] -> 2 / 4 / 0; the post max over [10, 20] -> 13.
    // Before the fix the last one spanned the whole axis and reported 13 for a
    // window it never looked at, which is the reported symptom.
    expect(model.map((d) => [d.data[0].x, d.data[1].x, d.data[0].y])).toEqual([
      [0, 10, 2],
      [0, 10, 4],
      [0, 10, 0],
      [10, 20, 13],
    ])
  })
})

describe('constantLineRange', () => {
  it('falls back to the full axis on a degenerate protocol', () => {
    const bounds = { xMin: 0, xMax: 2, subexpTimes: [1, 0] }
    expect(constantLineRange({ subexperiment_idx: 1 }, bounds)).toEqual({ lo: 0, hi: 2 })
  })

  it('ignores an out-of-range subexperiment_idx rather than reading past the end', () => {
    const bounds = { xMin: 0, xMax: 2, subexpTimes: [1, 1] }
    expect(constantLineRange({ subexperiment_idx: 7 }, bounds)).toEqual({ lo: 0, hi: 2 })
  })

  it('ignores fractions that are not a fraction of the window', () => {
    const bounds = { xMin: 0, xMax: 2, subexpTimes: [] }
    const wild = { operation_kwargs: { start_frac: -1, end_frac: 3 } }
    expect(constantLineRange(wild, bounds)).toEqual({ lo: 0, hi: 2 })
  })
})

describe('sliceByTime', () => {
  it('slices time and values together, so an index still names its own sample', () => {
    const out = sliceByTime([0, 1, 2, 3], [10, 11, 12, 13], 1, 2)
    expect(out).toEqual({ time: [1, 2], values: [11, 12] })
  })

  it('returns everything rather than nothing when the window catches no sample', () => {
    const out = sliceByTime([0, 1], [5, 6], 90, 99)
    expect(out).toEqual({ time: [0, 1], values: [5, 6] })
  })

  it('passes mismatched inputs through untouched', () => {
    expect(sliceByTime([0, 1], [5], 0, 1)).toEqual({ time: [0, 1], values: [5] })
  })
})

// T-0312: a steady-state study measures one constant per sub-experiment (the
// oxyhaemoglobin one: 188 subs, mean(Hb/S_eq) each, no plot_type). libcuflynx draws
// a constant with no plot_type as horizontal; CUFLynx skipped them, so the cell
// never appeared.
describe('constants with no plot_type, one per sub-experiment (T-0312)', () => {
  it("takes libcuflynx's default: no plot_type is horizontal, an empty one draws nothing", () => {
    expect(overlayPlotType({ data_type: 'constant' })).toBe('horizontal')
    expect(isPlottableOverlay({ data_type: 'constant' })).toBe(true)
    expect(isPlottableOverlay({ data_type: 'constant', plot_type: '' })).toBe(false)
    expect(isPlottableOverlay({ data_type: 'constant', plot_type: null })).toBe(false)
    expect(isPlottableOverlay({ data_type: 'constant', plot_type: 'none' })).toBe(false)
    expect(overlayPlotType({ data_type: 'constant', plot_type: 'vertical' })).toBe('vertical')
  })

  const N = 8
  const TIME = [0]
  const S = [0]
  // Sub-experiment s (1 s long) holds S = s / 10 throughout; no sample sits on a
  // boundary, which the inclusive windows would share with the next one.
  for (let s = 0; s < N; s++) {
    TIME.push(s + 0.1, s + 0.5, s + 0.9)
    S.push(s / 10, s / 10, s / 10)
  }
  TIME.push(N)
  S.push((N - 1) / 10)
  const SIM = { time: TIME, outputs: { 'Hb/S_eq': S } }
  const SUBEXP = Array(N).fill(1)
  const item = (s, ref = 'winslow1977oxygen; Table II') => ({
    data_item_name: `S_${ref.slice(0, 3)}_${s}`,
    data_type: 'constant',
    operands: ['Hb/S_eq'],
    operation: 'mean',
    value: s / 10 + 0.05,
    std: 0.01,
    experiment_idx: 0,
    subexperiment_idx: s,
    data_reference: ref,
  })
  const items = Array.from({ length: N }, (_, s) => item(s))

  it('gives the variable a plot cell carrying every item', () => {
    const obsData = { protocol_info: {}, data_items: items }
    expect(derivePlotVariables(obsData).map((v) => v.qname)).toEqual(['Hb/S_eq'])
    expect(overlayItemsFor(obsData, 0, 'Hb/S_eq')).toHaveLength(N)
  })

  it('draws a dataset as data and model points, one per sub-experiment, not as lines', () => {
    expect(N).toBeGreaterThanOrEqual(POINTS_FROM)
    const { datasets } = buildChartData(SIM, { dataItems: items, subexpTimes: SUBEXP })
    expect(datasets.filter((d) => d.kind === 'obs-constant')).toEqual([])
    const obs = datasets.find((d) => d.kind === 'obs-points')
    const calc = datasets.find((d) => d.kind === 'calc-points')
    expect(obs.mathLabel).toBe('winslow1977oxygen')
    expect(obs.data.map((p) => p.x)).toEqual(SUBEXP.map((_, s) => s + 0.5))
    expect(obs.data[3]).toMatchObject({ y: 0.35, std: 0.01, name: 'S_win_3' })
    // The model's mean over each sub-experiment's own window.
    calc.data.forEach((p, s) => expect(p.y).toBeCloseTo(s / 10))
    expect(obs.borderColor).toBe(calc.borderColor)
    expect([obs.legendStyle, calc.legendStyle]).toEqual(['point', 'ring'])
  })

  it('gives each dataset its own colour', () => {
    const other = Array.from({ length: N }, (_, s) => item(s, 'joels1958carbon; Fig 2'))
    const { datasets } = buildChartData(SIM, { dataItems: [...items, ...other], subexpTimes: SUBEXP })
    const obs = datasets.filter((d) => d.kind === 'obs-points')
    expect(obs.map((d) => d.mathLabel)).toEqual(['winslow1977oxygen', 'joels1958carbon'])
    expect(obs[0].borderColor).not.toBe(obs[1].borderColor)
  })

  it('adds the emulator prediction as a third point per sub-experiment', () => {
    const emulatorFeatures = Object.fromEntries(items.map((it) => [it.data_item_name, 0.5]))
    const { datasets } = buildChartData(SIM, { dataItems: items, subexpTimes: SUBEXP, emulatorFeatures })
    const emu = datasets.find((d) => d.kind === 'emu-points')
    expect(emu.data).toHaveLength(N)
    expect(emu.legendStyle).toBe('cross')
  })

  it('keeps reference lines below POINTS_FROM items', () => {
    const few = items.slice(0, POINTS_FROM - 1)
    const { datasets } = buildChartData(SIM, { dataItems: few, subexpTimes: SUBEXP })
    expect(datasets.filter((d) => d.kind === 'obs-constant')).toHaveLength(few.length)
    expect(datasets.find((d) => d.kind === 'obs-points')).toBeUndefined()
  })

  it('names a line with no plotting name by its data_item, not "obs"', () => {
    const guard = { ...item(0), data_item_name: 'bohr_guard', operation: 'bohr_guard', data_reference: '' }
    const { datasets } = buildChartData(SIM, { dataItems: [guard], subexpTimes: SUBEXP })
    expect(datasets.find((d) => d.kind === 'obs-constant').mathLabel).toBe('bohr_guard')
  })
})

describe('features scored off the operand scale', () => {
  // A dimensionless ratio of a current measured in fA: ~0.9 against a trace of ~1e7.
  const ratio = (sub, value, extra = {}) => ({
    data_item_name: `ratio_${sub}`,
    data_type: 'constant',
    operands: ['cell/I', 'cell/I'],
    operation: 'calculate_two_observable_division_series',
    trace_name_for_plotting: 'I',
    unit: 'dimensionless',
    value,
    std: 0.05,
    experiment_idx: 0,
    subexperiment_idx: sub,
    ...extra,
  })
  const peak = { data_item_name: 'I_max', data_type: 'constant', operands: ['cell/I'], operation: 'max', value: 1e7 }
  const all = [peak, ratio(0, 0.9), ratio(1, 0.8)]
  const row = (model, exp = 0, sub = 0) => ({ model, experiment_idx: exp, subexperiment_idx: sub })

  it('attaches the backend model value of each item by its position', () => {
    const cost = { items: [row(1.1e7), row(0.85, 0, 0), row(0.7, 0, 1)] }
    const out = attachModelValues(all, cost, all)
    expect(out.map((it) => it.model_value)).toEqual([1.1e7, 0.85, 0.7])
    // A subset is matched by where each item sits in the whole list.
    expect(attachModelValues([all[2]], cost, all)[0].model_value).toBe(0.7)
  })

  it('attaches nothing when the cost rows are not of these items', () => {
    expect(attachModelValues(all, { items: [row(1), row(2)] }, all)).toBe(all)
    const shifted = attachModelValues(all, { items: [row(1), row(2, 0, 1), row(3, 1, 1)] }, all)
    expect(shifted.map((it) => it.model_value)).toEqual([1, undefined, undefined])
    expect(attachModelValues(all, null, all)).toBe(all)
  })

  it('leaves an item without a number unvalued', () => {
    const out = attachModelValues(all, { items: [row(null), row(NaN), row(0.7, 0, 1)] }, all)
    expect(out.map((it) => 'model_value' in it)).toEqual([false, false, true])
  })

  it('plots the backend model value in place of one computed here', () => {
    const sim = { time: [0, 1, 2], outputs: { 'cell/I': [1, 5, 3] } }
    const { datasets } = buildChartData(sim, { dataItems: [{ ...peak, model_value: 42 }] })
    expect(datasets.find((d) => d.kind === 'calc-constant').data[0].y).toBe(42)
    // Without one, the local feature still stands.
    const local = buildChartData(sim, { dataItems: [peak] }).datasets
    expect(local.find((d) => d.kind === 'calc-constant').data[0].y).toBe(5)
  })

  it('keeps max_minus_min shifted onto the trace when the value comes from the backend', () => {
    const sim = { time: [0, 1, 2], outputs: { 'cell/I': [1, 5, 3] } }
    const item = { ...peak, operation: 'max_minus_min', value: 4, model_value: 3 }
    const { datasets } = buildChartData(sim, { dataItems: [item] })
    expect(datasets.find((d) => d.kind === 'calc-constant').data[0].y).toBe(4)
  })

  it('uses the backend model value for a point too', () => {
    const items = Array.from({ length: POINTS_FROM }, (_, s) => ({
      ...ratio(s, 0.9), operation: 'mean', model_value: s,
    }))
    const sim = { time: [0, POINTS_FROM], outputs: { 'cell/I': [0, 0] } }
    const { datasets } = buildChartData(sim, { dataItems: items, subexpTimes: Array(POINTS_FROM).fill(1) })
    expect(datasets.find((d) => d.kind === 'calc-points').data.map((p) => p.y)).toEqual(items.map((_, s) => s))
  })

  // An obs_data document with a recorded trace of cell/I in fA, as libcuflynx reads the
  // trace's unit (it reads no model units).
  const trace = { data_item_name: 'I', data_type: 'series', unit: 'fA', operands: ['cell/I'] }
  const doc = (protocolInfo = {}, dataItems = [trace]) => ({ data_items: dataItems, protocol_info: protocolInfo })
  const twoSubs = { sim_times: [[1, 2]] }

  it('reads a constant with no recorded trace against it by its operation', () => {
    expect(isSameScaleItem(peak)).toBe(true)
    expect(isSameScaleItem({ data_type: 'constant' })).toBe(true)
    expect(isSameScaleItem({ data_type: 'constant', operation: 'max_minus_min_in_range' })).toBe(true)
    expect(isSameScaleItem(ratio(0, 0.9))).toBe(false)
    expect(isSameScaleItem({ data_type: 'constant', operation: 'first_peak_time' })).toBe(false)
    expect(isSameScaleItem({ data_type: 'series', operation: 'calculate_period' })).toBe(true)
  })

  it('decides by the unit of a series item on the same operand when there is one', () => {
    // A unit of its own moves even a whitelisted operation off the trace ...
    expect(isSameScaleItem({ ...peak, unit: 'pA' }, doc())).toBe(false)
    // ... and the trace's unit keeps an unlisted one on it.
    expect(isSameScaleItem(ratio(0, 0.9, { unit: 'fA' }), doc())).toBe(true)
    expect(isSameScaleItem(ratio(0, 0.9), doc())).toBe(false)
  })

  it('follows an explicit plot_type over the units', () => {
    expect(isSameScaleItem({ ...peak, unit: 'fA', plot_type: SEPARATE_VS_SUBEXP }, doc())).toBe(false)
    expect(isSameScaleItem(ratio(0, 0.9, { plot_type: 'horizontal' }), doc())).toBe(true)
    expect(offScaleGroups([{ ...peak, unit: 'fA', plot_type: SEPARATE_VS_SUBEXP }], doc())).toHaveLength(1)
  })

  it('draws an item whose plot_type is a list on its trace and in a chart of its own', () => {
    const both = { ...peak, unit: 'fA', plot_type: [SEPARATE_VS_PARAMS_TO_CHANGE, 'horizontal'] }
    expect(overlayPlotTypes(both)).toEqual([SEPARATE_VS_PARAMS_TO_CHANGE, 'horizontal'])
    // The trace draws it with its on-trace type, whatever the list's order.
    expect(overlayPlotType(both)).toBe('horizontal')
    expect(isPlottableOverlay(both)).toBe(true)
    expect(isSameScaleItem(both, doc())).toBe(true)
    expect(hasSeparateChart(both, doc())).toBe(true)
    const [group] = offScaleGroups([both], doc())
    expect(group.plotType).toBe(SEPARATE_VS_PARAMS_TO_CHANGE)
    expect(group.items).toEqual([both])
    // "none" in a list is dropped; a list of only separate types stays off the trace.
    const separateOnly = { ...peak, plot_type: ['none', SEPARATE_VS_SUBEXP] }
    expect(overlayPlotTypes(separateOnly)).toEqual([SEPARATE_VS_SUBEXP])
    expect(isSameScaleItem(separateOnly, doc())).toBe(false)
    expect(hasSeparateChart(separateOnly, doc())).toBe(true)
    // An empty list draws nothing, as plot_type "none" does.
    const none = { ...peak, plot_type: [] }
    expect([isPlottableOverlay(none), isSameScaleItem(none), hasSeparateChart(none)]).toEqual([false, false, false])
    // A string still works.
    expect(hasSeparateChart({ ...peak, unit: 'fA', plot_type: 'horizontal' }, doc())).toBe(false)
  })

  it("gives a constant with no plot_type libcuflynx's default by unit and protocol (Q-0370)", () => {
    const sameUnit = { ...peak, unit: 'fA' }
    // In its trace's unit and a protocol with several sub-experiments: on its trace and on a chart of its own.
    expect(overlayPlotTypes(sameUnit, doc(twoSubs))).toEqual([SEPARATE_VS_SUBEXP, 'horizontal'])
    expect([isSameScaleItem(sameUnit, doc(twoSubs)), hasSeparateChart(sameUnit, doc(twoSubs))]).toEqual([true, true])
    // ... a single sub-experiment: on its trace only.
    expect(overlayPlotTypes(sameUnit, doc({ sim_times: [[1]] }))).toEqual(['horizontal'])
    expect(hasSeparateChart(sameUnit, doc())).toBe(false)
    // ... an input varying over its sub-experiments names the chart's axis.
    const varied = doc({ sim_times: [[1, 2]], params_to_change: { 'cell/g': [[1, 2]] } })
    expect(overlayPlotTypes(sameUnit, varied)).toEqual([SEPARATE_VS_PARAMS_TO_CHANGE, 'horizontal'])
    // A unit of its own: its own chart only, whatever the protocol.
    expect(overlayPlotTypes(ratio(0, 0.9), doc({ sim_times: [[1]] }))).toEqual([SEPARATE_VS_SUBEXP])
    // No trace recorded: its operation decides its unit.
    expect(hasSeparateChart(peak, doc(twoSubs, []))).toBe(true)
    expect(isSameScaleItem(peak, doc(twoSubs, []))).toBe(true)
    // An explicit plot_type is followed as written.
    expect(hasSeparateChart({ ...sameUnit, plot_type: 'horizontal' }, doc(twoSubs))).toBe(false)
    expect(offScaleGroups([sameUnit, { ...sameUnit, plot_type: 'horizontal' }], doc(twoSubs)).map((g) => g.items)).toEqual([[sameUnit]])
  })

  it('groups off-scale items by plotting name, else trace and operation', () => {
    const named = ratio(2, 0.7, { item_name_for_plotting: 'I ratio' })
    const groups = offScaleGroups([peak, ...all.slice(1), named, { ...ratio(0, 1), plot_type: 'none' }])
    expect(groups.map((g) => [g.name, g.items.length, g.unit])).toEqual([
      ['I (calculate_two_observable_division_series)', 2, 'dimensionless'],
      ['I ratio', 1, 'dimensionless'],
    ])
    const bare = offScaleGroups([{ ...ratio(0, 1), trace_name_for_plotting: undefined }])
    expect(bare[0].name).toBe('cell/I (calculate_two_observable_division_series)')
  })

  it('draws the measurement and the model against the sub-experiment index', () => {
    const items = [ratio(0, 0.9, { model_value: 0.85 }), ratio(2, 0.8)]
    const { datasets, xRange, xTicks, yRange } = buildFeatureChartData(items)
    const obs = datasets.find((d) => d.kind === 'obs-points')
    const calc = datasets.find((d) => d.kind === 'calc-points')
    expect(obs.data).toEqual([
      { x: 0, y: 0.9, name: 'ratio_0', std: 0.05 },
      { x: 2, y: 0.8, name: 'ratio_2', std: 0.05 },
    ])
    expect(calc.data).toEqual([{ x: 0, y: 0.85, name: 'ratio_0' }])
    expect([obs.legendStyle, calc.legendStyle]).toEqual(['point', 'ring'])
    expect(xRange).toEqual({ min: -0.5, max: 2.5 })
    expect(xTicks).toEqual([0, 1, 2])
    // obs +- std is covered, not just the points.
    expect(yRange.min).toBeLessThan(0.75)
    expect(yRange.max).toBeGreaterThan(0.95)
  })

  it("draws each measurement's std as an error bar", () => {
    const { datasets } = buildFeatureChartData([ratio(1, 0.9, { std: -0.1 }), ratio(2, 0.5, { std: undefined })])
    const bars = datasets.find((d) => d.kind === 'obs-error-bars')
    expect(bars.decoration).toBe(true)
    expect(bars.spanGaps).toBe(false)
    // One item has a std: its bar and two caps, each ended by a gap.
    const segments = []
    let run = []
    for (const p of bars.data) {
      if (Number.isNaN(p.y)) {
        segments.push(run)
        run = []
      } else run.push([Number(p.x.toFixed(3)), Number(p.y.toFixed(3))])
    }
    expect(segments).toEqual([
      [[1, 0.8], [1, 1]],
      [[0.92, 0.8], [1.08, 0.8]],
      [[0.92, 1], [1.08, 1]],
    ])
  })

  it("is protocol-kit's input rule and plot types, not a copy of them", () => {
    expect(subexpInput).toBe(protocolKit.subexpInput)
    expect(SEPARATE_VS_SUBEXP).toBe(protocolKit.SEPARATE_VS_SUBEXP)
    expect(SEPARATE_VS_PARAMS_TO_CHANGE).toBe(protocolKit.SEPARATE_VS_PARAMS_TO_CHANGE)
  })

  // CA's subexp_input: the first entry that is a number in every sub-experiment and varies.
  const PARAMS_TO_CHANGE = {
    'cell/label': [['a', 'b', 'c']],
    'cell/g_K': [[2, 2, 2], [1, 1, 1]],
    'cell/I_stim': [[0.5, 1, 2], [1, 2, 3]],
    'cell/V_hold': [[-80, -60, -40]],
  }

  it('picks the first params_to_change entry that varies as a number, per experiment', () => {
    expect(subexpInput(PARAMS_TO_CHANGE, 0)).toEqual({ name: 'cell/I_stim', values: [0.5, 1, 2] })
    expect(subexpInput(PARAMS_TO_CHANGE, 1)).toEqual({ name: 'cell/I_stim', values: [1, 2, 3] })
    // Experiment 2 has no row anywhere; constant or non-numeric rows never count.
    expect(subexpInput(PARAMS_TO_CHANGE, 2)).toBe(null)
    expect(subexpInput({ 'cell/g_K': [[2, 2]] })).toBe(null)
    expect(subexpInput({ 'cell/g_K': [[2, 'x']] })).toBe(null)
    expect(subexpInput(null)).toBe(null)
    expect(subexpInput([[1, 2]])).toBe(null)
  })

  it('draws against the input unless the plot_type asks for the index', () => {
    const input = { name: 'cell/I_stim', values: [0.5, 1, 2] }
    expect(featureInput(SEPARATE_VS_PARAMS_TO_CHANGE, PARAMS_TO_CHANGE, 0)).toEqual(input)
    // No plot_type (an off-scale default) takes the input too ...
    expect(featureInput(null, PARAMS_TO_CHANGE, 0)).toEqual(input)
    // ... separate_vs_subexp keeps the index, and with no input either falls back to it.
    expect(featureInput(SEPARATE_VS_SUBEXP, PARAMS_TO_CHANGE, 0)).toBe(null)
    expect(featureInput(SEPARATE_VS_PARAMS_TO_CHANGE, {}, 0)).toBe(null)
  })

  it('keeps separate_vs_params_to_change off the trace and records a group plot_type', () => {
    const item = { ...peak, unit: 'fA', plot_type: SEPARATE_VS_PARAMS_TO_CHANGE }
    expect(isSameScaleItem(item, doc())).toBe(false)
    expect(isPlottableOverlay(item)).toBe(true)
    const [named] = offScaleGroups([ratio(0, 0.9, { plot_type: [] }), ratio(1, 0.8, { plot_type: SEPARATE_VS_PARAMS_TO_CHANGE })], doc())
    expect(named.plotType).toBe(SEPARATE_VS_PARAMS_TO_CHANGE)
    // The default names the type it draws (separate_vs_subexp with no varying input).
    expect(offScaleGroups([ratio(0, 0.9)], doc())[0].plotType).toBe(SEPARATE_VS_SUBEXP)
  })

  it('draws a same-unit default against the input its experiment varies', () => {
    const protocolInfo = { params_to_change: { 'cell/I_stim': [[0.5, 1, 2], [1, 1, 1]] }, sim_times: [[1, 1, 1], [1]] }
    const [group] = offScaleGroups([{ ...peak, unit: 'fA' }, { ...peak, unit: 'fA', experiment_idx: 1 }], doc(protocolInfo))
    expect(group.items).toHaveLength(1)
    // libcuflynx's default names the input's axis.
    expect(group.plotType).toBe(SEPARATE_VS_PARAMS_TO_CHANGE)
    expect(featureInput(group.plotType, protocolInfo.params_to_change, 0)).toEqual({ name: 'cell/I_stim', values: [0.5, 1, 2] })
  })

  it("draws against the input's values, a tick on each", () => {
    const input = { name: 'cell/I_stim', values: [0.5, 1, 2] }
    const items = [ratio(0, 0.9, { model_value: 0.85 }), ratio(2, 0.8), ratio(5, 0.1)]
    const { datasets, xRange, xTicks } = buildFeatureChartData(items, { input })
    // Sub-experiment 5 has no input value and is not drawn.
    expect(datasets.find((d) => d.kind === 'obs-points').data.map((p) => p.x)).toEqual([0.5, 2])
    expect(datasets.find((d) => d.kind === 'calc-points').data.map((p) => p.x)).toEqual([0.5])
    expect(xTicks).toEqual([0.5, 1, 2])
    // Half the closest spacing (0.5) beyond the outer ticks.
    expect(xRange).toEqual({ min: 0.25, max: 2.25 })
    // Caps scale with that spacing: 0.08 of 0.5 either side.
    const bars = datasets.find((d) => d.kind === 'obs-error-bars').data
    expect(Number((bars[4].x - bars[3].x).toFixed(3))).toBe(0.08)
  })

  it('covers a model value outside the measurements and draws no model without one', () => {
    const { datasets, yRange } = buildFeatureChartData([ratio(0, 0.9, { model_value: 3 })])
    expect(datasets.find((d) => d.kind === 'obs-points').data[0].x).toBe(0)
    expect(yRange.max).toBeGreaterThan(3)
    const none = buildFeatureChartData([ratio(0, 0.9, { std: undefined })]).datasets
    expect(none.map((d) => d.kind)).toEqual(['obs-points'])
  })
})

describe('modelFeatureFor', () => {
  const time = [0, 1, 2, 3, 4]
  const values = [5, 1, 9, 2, 3]

  it("prefers the backend's model value", () => {
    expect(modelFeatureFor({ operation: 'max', model_value: 4 }, { time, values })).toEqual({ value: 4, at: null })
  })

  it('reduces only its sub-experiment', () => {
    const item = { operation: 'max', subexperiment_idx: 1 }
    expect(modelFeatureFor(item, { time, values, subexpTimes: [2, 2] })).toEqual({ value: 9, at: 2 })
    expect(modelFeatureFor({ ...item, subexperiment_idx: 0 }, { time, values, subexpTimes: [2, 2] }).value).toBe(9)
  })

  it('narrows to start_frac/end_frac', () => {
    const item = { operation: 'max', operation_kwargs: { start_frac: 0.5, end_frac: 1 } }
    expect(modelFeatureFor(item, { time, values }).value).toBe(9)
    const late = { operation: 'max', operation_kwargs: { start_frac: 0.75, end_frac: 1 } }
    expect(modelFeatureFor(late, { time, values }).value).toBe(3)
  })

  it('takes an explicit window', () => {
    expect(modelFeatureFor({ operation: 'min' }, { time, values, window: { lo: 2, hi: 4 } }).value).toBe(2)
  })
})

// T-1065: the slide-35 rules, shared with libcuflynx's static trace plots (T-1070).
describe('trace plot rules (slide 35)', () => {
  // The enterocyte whole-cell protocol: rest, a 1 s glucose inflow, then glucose in the lumen.
  const pi = {
    pre_times: [300000],
    sim_times: [[200, 1, 900]],
    params_to_change: {
      'lumen/v_Glc': [[0, 15000, 0]],
      'enterocyte/c_Na_init': [[12, 12, 12]],
    },
  }
  const units = { 'lumen/v_Glc': 'fmol_per_s', 'enterocyte/c_Na_init': 'mM' }

  it('labels a phase from the inputs that change and are not 0 there, else rest', () => {
    expect([0, 1, 2].map((k) => phaseLabel(pi, 0, k, units))).toEqual(['rest', 'v_Glc 1.5e4 fmol_per_s', 'rest'])
  })

  it('takes protocol_info.subexperiment_labels when given', () => {
    const labelled = { ...pi, subexperiment_labels: [['rest', 'glucose inflow', 'lumen glucose 15 mM']] }
    expect(phaseLabel(labelled, 0, 2, units)).toBe('lumen glucose 15 mM')
    // a blank label falls back to the rule
    expect(phaseLabel({ ...pi, subexperiment_labels: [['', ' ', '']] }, 0, 1, units)).toBe('v_Glc 1.5e4 fmol_per_s')
  })

  it('names a trace or shape input by its name', () => {
    const traced = { sim_times: [[1, 1]], params_to_change: { 'm/I': [[0, 'ramp']] } }
    expect(phaseLabel(traced, 0, 1)).toBe('I: ramp')
  })

  it('spans the phases from the trace start, shading every other one', () => {
    expect(phaseSpans(pi, 0, { units, x0: -200 })).toEqual([
      { lo: -200, hi: 0, label: 'rest', shaded: true },
      { lo: 0, hi: 1, label: 'v_Glc 1.5e4 fmol_per_s', shaded: false },
      { lo: 1, hi: 901, label: 'rest', shaded: true },
    ])
  })

  it('merges neighbouring phases with the same label', () => {
    const p = { sim_times: [[1, 2, 3]], params_to_change: { 'm/u': [[0, 5, 5]] } }
    expect(phaseSpans(p, 0).map((s) => [s.lo, s.hi, s.label])).toEqual([[0, 1, 'rest'], [1, 6, 'u 5']])
  })

  it('labels a phase only when it is 8% of the axis and the label fits', () => {
    expect(phaseLabelShown(100, 1000, 60)).toBe(true)
    expect(phaseLabelShown(70, 1000, 20)).toBe(false)
    expect(phaseLabelShown(100, 1000, 97)).toBe(false)
  })

  it('has no phases for one sub-experiment, or one label throughout', () => {
    expect(phaseSpans({ sim_times: [[10]] }, 0)).toEqual([])
    expect(phaseSpans({ sim_times: [[1, 1]], params_to_change: { 'm/u': [[2, 2]] } }, 0)).toEqual([])
  })

  it('summarises the inputs in one line, the changing ones first', () => {
    expect(controlledSummary(pi, 0, { units })).toBe('v_Glc 0 → 1.5e4 → 0 fmol_per_s at t = 200, 201; held: c_Na_init 12 mM')
  })

  it('shortens an input with more than three values', () => {
    const p = { sim_times: [[1, 1, 1, 1, 1]], params_to_change: { 'm/c': [[0, 5, 10, 15, 20]] } }
    expect(controlledSummary(p, 0, { units: { 'm/c': 'mM' } })).toBe('c 4 steps, 0–20 mM')
  })

  it('counts a pulse train in steps by its values in turn, and names a trace input', () => {
    const p = { sim_times: [[1, 1, 1, 1]], params_to_change: { 'm/u': [[0, 1, 0, 1]], 'm/f': [['rest', 'ramp', 'ramp', 'rest']] } }
    expect(controlledSummary(p, 0)).toBe('u 3 steps, 0–1; f: rest → ramp')
  })

  it('reads weight 0 or a placeholder std as not fitted', () => {
    expect(isFitted({ value: 1, std: 0.1 })).toBe(true)
    expect(isFitted({ value: 1, std: 0.1, weight: 0 })).toBe(false)
    expect(isFitted({ value: 0, std: 1e15, weight: 1 })).toBe(false)
    expect(isPlaceholderStd({ std: 1e15 })).toBe(true)
    expect(isPlaceholderStd({ std: 4 })).toBe(false)
  })

  it('takes a source from data_reference before any ;, and nothing else', () => {
    expect(targetSource({ data_reference: 'rabbit ileum (Rose & Schultz 1971); p. 648' })).toBe('rabbit ileum (Rose & Schultz 1971)')
    expect(targetSource({ reference_key: 'rose1971' })).toBe('')
  })

  it('titles the data with its distinct sources', () => {
    const items = [{ data_reference: 'rabbit ileum' }, { data_reference: 'Necturus' }, { data_reference: 'rabbit ileum' }]
    expect(dataTitle('Experiment 0: whole cell', items)).toBe('Experiment 0: whole cell against rabbit ileum; Necturus')
    expect(dataTitle('Experiment 0', [])).toBe('Experiment 0')
  })

  it('offsets the controlled inputs to the trace start', () => {
    const vglc = controlledSeries(pi, 0, -200).find((s) => s.qname === 'lumen/v_Glc')
    expect(vglc.time).toEqual([-200, 0, 0, 1, 1, 901])
  })

  describe('target bands', () => {
    const sim = { time: [0, 1, 2, 3], outputs: { 'm/x': [1, 2, 3, 4] } }
    const item = (extra) => ({ data_item_name: 'x_rest', variable: 'm/x', data_type: 'constant', operation: 'mean', value: 2, std: 0.5, ...extra })

    it('draws ±1 std over the target window, the measurement through it', () => {
      const { datasets } = buildChartData(sim, { dataItems: [item({ data_reference: 'rabbit' })], subexpTimes: [1, 2] })
      const band = datasets.filter((d) => d.kind === 'obs-band')
      expect(band.map((d) => d.data)).toEqual([
        [{ x: 0, y: 1.5 }, { x: 1, y: 1.5 }],
        [{ x: 0, y: 2.5 }, { x: 1, y: 2.5 }],
      ])
      expect(band[1].fill).toBe('-1')
      expect(band.every((d) => d.decoration)).toBe(true)
      const obsLine = datasets.find((d) => d.kind === 'obs-constant')
      expect(obsLine).toMatchObject({ legendStyle: 'band', suffix: 'obs mean, rabbit, fitted' })
    })

    it('says not fitted, with no source when the item names none', () => {
      const { datasets } = buildChartData(sim, { dataItems: [item({ weight: 0 })] })
      expect(datasets.find((d) => d.kind === 'obs-constant').suffix).toBe('obs mean, not fitted')
    })

    it('draws no band or measurement for a placeholder std, only the model value', () => {
      const { datasets } = buildChartData(sim, { dataItems: [item({ value: 0, std: 1e15, weight: 0 })] })
      expect(datasets.map((d) => d.kind)).toEqual(['simulation', 'calc-constant'])
    })
  })
})
