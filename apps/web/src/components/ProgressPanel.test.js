import { describe, it, expect, vi } from 'vitest'
import { mount } from '@vue/test-utils'

// Avoid chart.js touching a (jsdom-less) canvas; we only assert on chart data.
vi.mock('vue-chartjs', () => ({ Line: { name: 'Line', render: () => null } }))

import ProgressPanel from './ProgressPanel.vue'

describe('ProgressPanel', () => {
  it('test_plots_best_line_and_band_for_single_start_ga', () => {
    const wrapper = mount(ProgressPanel, {
      props: {
        costHistory: [
          [0.9, 1.0, 1.1],
          [0.4, 0.6, 0.8],
        ],
      },
    })
    const sets = wrapper.vm.costData.datasets
    // best line (col 0) + a filled band over the top-10 spread.
    expect(sets.map((d) => d.data)).toEqual([
      [0.9, 0.4],
      [1.1, 0.8],
    ])
    expect(sets.some((d) => d.fill === '-1')).toBe(true)
    expect(wrapper.vm.xLabel).toBe('generation')
  })

  it('test_plots_one_line_per_start_for_multi_start', () => {
    const wrapper = mount(ProgressPanel, {
      props: {
        costHistory: [],
        startCosts: [
          [1.5, 1.2, 1.0],
          [2.0, 1.1],
          [3.0],
        ],
      },
    })
    const sets = wrapper.vm.costData.datasets
    expect(sets).toHaveLength(3)
    expect(sets.map((d) => d.label)).toEqual(['start 0', 'start 1', 'start 2'])
    expect(sets.map((d) => d.data)).toEqual([
      [1.5, 1.2, 1.0],
      [2.0, 1.1],
      [3.0],
    ])
    // No fill band in multi-start mode.
    expect(sets.some((d) => d.fill)).toBe(false)
    expect(wrapper.vm.xLabel).toBe('iteration')
    // The panel renders even though costHistory is empty.
    expect(wrapper.find('[data-testid="progress-panel"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('Run an analysis')
  })

  it('test_a_cma_es_run_shows_its_parameter_history_without_a_cost_history', () => {
    // CMA-ES (and Bayesian optimisation) record only their best parameters as they improve,
    // no cost per generation: the calibration section showed nothing for them (T-0316).
    const wrapper = mount(ProgressPanel, {
      props: {
        costHistory: [],
        paramNames: ['a', 'b'],
        paramHistory: [
          [0.5, 0.5],
          [0.4, 0.7],
        ],
      },
    })
    expect(wrapper.find('[data-testid="progress-calibration"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Best parameter values vs generation')
    expect(wrapper.find('[data-testid="progress-no-cost"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('Cost vs')
    expect(wrapper.text()).not.toContain('Run an analysis')
  })

  it('test_a_run_with_costs_has_no_no_cost_note', () => {
    const wrapper = mount(ProgressPanel, {
      props: { costHistory: [[0.9], [0.4]], paramNames: ['a'], paramHistory: [[0.5], [0.4]] },
    })
    expect(wrapper.find('[data-testid="progress-no-cost"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Cost vs')
  })

  it('test_shows_empty_hint_without_any_data', () => {
    const wrapper = mount(ProgressPanel, { props: { costHistory: [], startCosts: [] } })
    expect(wrapper.text()).toContain('Run an analysis')
  })

  it('test_multi_start_cost_lines_are_shades_of_one_base_colour', () => {
    const wrapper = mount(ProgressPanel, {
      props: { costHistory: [], startCosts: [[1.5, 1.0], [2.0, 1.1], [3.0, 1.2]] },
    })
    const colours = wrapper.vm.costData.datasets.map((d) => d.borderColor)
    // start 0 is the base palette colour; later starts are distinct (shaded).
    expect(colours[0]).toBe('#5b9bd5')
    expect(new Set(colours).size).toBe(3)
  })

  it('test_plots_param_per_colour_and_start_per_shade_normalised_to_range', () => {
    const wrapper = mount(ProgressPanel, {
      props: {
        costHistory: [],
        startCosts: [[1.5], [2.0]],
        startParams: {
          param_names: ['well x', 'well y'],
          starts: [
            // start 0: two iterations, each [x, y]
            [
              [1.2, 3.4],
              [1.0, 3.0],
            ],
            // start 1
            [
              [2.2, 4.4],
              [1.9, 4.0],
            ],
          ],
        },
        // params_for_id ranges keyed by qname (slash form); labels come slashless.
        paramSpecs: {
          'well/x': { min: 0, max: 2 },
          'well/y': { min: 2, max: 4 },
        },
      },
    })
    expect(wrapper.vm.hasStartParams).toBe(true)
    const sets = wrapper.vm.startParamData.datasets
    // 2 params × 2 starts = 4 lines.
    expect(sets).toHaveLength(4)
    // Values are normalised to each param's [min, max]: x in [0,2] -> /2;
    // y in [2,4] -> (v-2)/2. Start 0's well x column [1.2, 1.0] -> [0.6, 0.5].
    const wellX_start0 = sets.find((d) => d.label === 'well x' && d._legend === true)
    expect(wellX_start0.data).toEqual([0.6, 0.5])
    const wellY_start0 = sets.find((d) => d.label === 'well y' && d._legend === true)
    expect(wellY_start0.data).toEqual([0.7, 0.5])
    // well x uses palette[0] as its base; well y uses palette[1].
    expect(sets.filter((d) => d.label === 'well x')[0].borderColor).toBe('#5b9bd5')
    expect(sets.filter((d) => d.label === 'well y')[0].borderColor).toBe('#ed7d31')
    // Within a param, start 0 is the base colour and start 1 a lighter shade.
    const wellX = sets.filter((d) => d.label === 'well x')
    expect(wellX[0].borderColor).not.toBe(wellX[1].borderColor)
    // One legend entry per param (the start-0 datasets).
    expect(sets.filter((d) => d._legend).length).toBe(2)
    // The per-start param chart renders.
    expect(wrapper.text()).toContain('Normalised parameter values vs iteration')
  })

  it('test_hides_metric_toggle_without_gradient_data', () => {
    const wrapper = mount(ProgressPanel, {
      props: { costHistory: [[0.9], [0.4]] },
    })
    expect(wrapper.vm.hasGradient).toBe(false)
    expect(wrapper.find('[data-testid="metric-toggle"]').exists()).toBe(false)
    // Falls back to cost even if asked for gradient.
    expect(wrapper.vm.activeMetric).toBe('cost')
  })

  it('test_shows_metric_toggle_and_switches_to_gradient_single_start', async () => {
    const wrapper = mount(ProgressPanel, {
      props: {
        // single-start gradient-based run: one cost per iteration + dJ/dp vectors.
        costHistory: [[0.9], [0.4], [0.1]],
        // gradient converges toward 0; |grad|_inf = max|component|.
        gradHistory: [
          [1.0, -2.0],
          [0.5, -1.0],
          [0.01, -0.02],
        ],
      },
    })
    expect(wrapper.vm.hasGradient).toBe(true)
    expect(wrapper.find('[data-testid="metric-toggle"]').exists()).toBe(true)
    // Default shows the cost series.
    expect(wrapper.vm.activeMetric).toBe('cost')
    expect(wrapper.vm.displayData.datasets[0].data).toEqual([0.9, 0.4, 0.1])
    // Switch to gradient: a single |grad|_inf line.
    await wrapper.find('[data-testid="metric-gradient"]').trigger('click')
    expect(wrapper.vm.activeMetric).toBe('gradient')
    expect(wrapper.vm.displayData.datasets).toHaveLength(1)
    expect(wrapper.vm.displayData.datasets[0].data).toEqual([2.0, 1.0, 0.02])
  })

  it('test_y_axis_toggle_switches_between_log_and_linear', async () => {
    const wrapper = mount(ProgressPanel, {
      props: {
        costHistory: [[0.9], [0.4], [0.1]],
        gradHistory: [[1.0], [0.5], [0.01]],
      },
    })
    // Cost defaults to a logarithmic y-axis.
    expect(wrapper.vm.costOptions.scales.y.type).toBe('logarithmic')
    // Toggle to linear.
    await wrapper.find('[data-testid="yscale-linear"]').trigger('click')
    expect(wrapper.vm.costOptions.scales.y.type).toBe('linear')
    // Back to log.
    await wrapper.find('[data-testid="yscale-log"]').trigger('click')
    expect(wrapper.vm.costOptions.scales.y.type).toBe('logarithmic')
  })

  it('test_gradient_metric_defaults_to_linear_y_but_can_be_toggled_to_log', async () => {
    const wrapper = mount(ProgressPanel, {
      props: { costHistory: [[0.9], [0.4]], gradHistory: [[1.0], [0.01]] },
    })
    await wrapper.find('[data-testid="metric-gradient"]').trigger('click')
    // Gradient decays toward 0, so linear by default.
    expect(wrapper.vm.costOptions.scales.y.type).toBe('linear')
    // The user can still force log.
    await wrapper.find('[data-testid="yscale-log"]').trigger('click')
    expect(wrapper.vm.costOptions.scales.y.type).toBe('logarithmic')
  })

  it('test_gradient_toggle_plots_one_line_per_start_for_multi_start', async () => {
    const wrapper = mount(ProgressPanel, {
      props: {
        costHistory: [],
        startCosts: [
          [1.5, 1.2],
          [2.0, 1.1],
        ],
        startGrads: {
          param_names: ['well x', 'well y'],
          starts: [
            // start 0: two iterations, each [dJ/dx, dJ/dy]
            [
              [1.0, -2.0],
              [0.5, -1.0],
            ],
            // start 1
            [
              [3.0, -4.0],
              [1.5, -2.0],
            ],
          ],
        },
      },
    })
    expect(wrapper.vm.hasGradient).toBe(true)
    await wrapper.find('[data-testid="metric-gradient"]').trigger('click')
    const sets = wrapper.vm.displayData.datasets
    // One |grad|_inf curve per start, mirroring the multi-start cost plot.
    expect(sets).toHaveLength(2)
    expect(sets.map((d) => d.label)).toEqual(['start 0', 'start 1'])
    expect(sets.map((d) => d.data)).toEqual([
      [2.0, 1.0],
      [4.0, 2.0],
    ])
    // No fill band in multi-start gradient mode.
    expect(sets.some((d) => d.fill)).toBe(false)
  })

  it('test_param_plot_falls_back_to_raw_when_range_unknown', () => {
    const wrapper = mount(ProgressPanel, {
      props: {
        costHistory: [],
        startCosts: [[1.5]],
        startParams: {
          param_names: ['well x'],
          starts: [[[1.2], [1.0]]],
        },
        // No matching spec -> values left un-normalised.
        paramSpecs: {},
      },
    })
    const [set] = wrapper.vm.startParamData.datasets
    expect(set.data).toEqual([1.2, 1.0])
  })
})

// ---------------------------------------------------------------------------
// Data cursor (issue #179)
//
// Tooltip was registered but unreachable: the lines are drawn with
// pointRadius: 0 and Chart.js's default hover requires the pointer to intersect
// a point, so there was nothing to hover. The callbacks are asserted directly —
// they are where the reading happens, and they need no canvas.
// ---------------------------------------------------------------------------
describe('ProgressPanel data cursor', () => {
  const SPECS = { 'aortic_root/C': { min: 1, max: 5 }, 'global/E_lv_A': { min: 0, max: 10 } }

  const ga = () =>
    mount(ProgressPanel, {
      props: {
        costHistory: [[0.9], [0.4]],
        paramNames: ['aortic_root C', 'global E_lv_A'],
        paramHistory: [
          [0.25, 0.5],
          [0.75, 0.1],
        ],
        paramSpecs: SPECS,
      },
    })

  it('reads values by hovering anywhere, not only on a point', () => {
    const vm = ga().vm
    for (const opts of [vm.costOptions, vm.paramOptions, vm.startParamOptions]) {
      expect(opts.interaction.mode).toBe('index')
      expect(opts.interaction.intersect).toBe(false)
    }
  })

  it('shows the cost exactly rather than rounded to nothing', () => {
    const { label } = ga().vm.costOptions.plugins.tooltip.callbacks
    const text = label({ dataset: { label: 'best cost' }, parsed: { y: 1.2345678e-7 } })
    // toLocaleString would render this as "0" — which answers nothing.
    expect(text).toBe('best cost: 1.2346e-7')
  })

  it('lists the parameters that produced the cost at the cursor', () => {
    const { afterBody } = ga().vm.costOptions.plugins.tooltip.callbacks
    const lines = afterBody([{ dataIndex: 1 }])
    // Generation 1: 0.75 of [1, 5] = 4, and 0.1 of [0, 10] = 1.
    expect(lines).toContain('aortic_root C: 4 (0.750 of range)')
    expect(lines).toContain('global E_lv_A: 1 (0.100 of range)')
  })

  it('does not guess a parameter set when there are several starts', () => {
    // A generation does not identify one parameter set in a multi-start run,
    // and the per-start parameter chart answers it without guessing.
    const wrapper = mount(ProgressPanel, {
      props: {
        costHistory: [],
        startCosts: [[1.0], [2.0]],
        paramNames: ['aortic_root C'],
        paramHistory: [[0.25]],
        paramSpecs: SPECS,
      },
    })
    expect(wrapper.vm.costOptions.plugins.tooltip.callbacks.afterBody([{ dataIndex: 0 }])).toEqual([])
  })

  it('shows a parameter’s own value, not the normalised one on the axis', () => {
    const { label } = ga().vm.paramOptions.plugins.tooltip.callbacks
    expect(label({ dataset: { label: 'aortic_root C' }, parsed: { y: 0.25 } })).toBe(
      'aortic_root C: 2 (0.250 of range)',
    )
  })

  it('falls back to the normalised value when the range is unknown', () => {
    // Inventing a value from a range we do not have would be worse than showing
    // the one the axis already shows.
    const { label } = ga().vm.paramOptions.plugins.tooltip.callbacks
    expect(label({ dataset: { label: 'not/in/params_for_id' }, parsed: { y: 0.25 } })).toBe(
      'not/in/params_for_id: 0.25',
    )
  })

  it('draws a crosshair at the hovered point', () => {
    const ctx = {
      save: vi.fn(), beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(),
      stroke: vi.fn(), restore: vi.fn(), setLineDash: vi.fn(),
    }
    const chart = {
      ctx,
      chartArea: { top: 0, bottom: 100 },
      tooltip: { getActiveElements: () => [{ element: { x: 42 } }] },
    }
    ga().vm.crosshair.afterDatasetsDraw(chart)
    expect(ctx.moveTo).toHaveBeenCalledWith(42, 0)
    expect(ctx.lineTo).toHaveBeenCalledWith(42, 100)
  })

  it('draws nothing when the pointer is off the plot', () => {
    const ctx = { save: vi.fn(), beginPath: vi.fn(), moveTo: vi.fn(), stroke: vi.fn() }
    const chart = { ctx, chartArea: { top: 0, bottom: 100 }, tooltip: { getActiveElements: () => [] } }
    ga().vm.crosshair.afterDatasetsDraw(chart)
    expect(ctx.moveTo).not.toHaveBeenCalled()
  })
})

describe('ProgressPanel sections (CA #702 progress files)', () => {
  const run = (kind, phases = []) => ({ kind, state: 'running', started: '', updated: '', phases })

  it('shows a section per analysis that has a progress file, under the Analysis headings', () => {
    const w = mount(ProgressPanel, {
      props: {
        emulatorProgress: run('emulation'),
        profileProgress: run('profile_likelihood'),
        sensitivityProgress: run('sobol'),
        sensitivitySobol: {
          design: { names: ['a', 'b'], bounds: [[0, 1], [0, 1]], rows: [], status: [],
                    counts: { total: 4, ran: 0, failed: 0, not_run: 4 } },
          convergence: null,
        },
      },
    })
    const headings = w.findAll('section.progress-section > h2').map((h) => h.text())
    expect(headings).toEqual(['Emulator', 'Identifiability', 'Sensitivity'])
    expect(w.get('[data-testid="progress-identifiability"]').text()).toContain('Profile likelihood')
    expect(w.get('[data-testid="progress-sensitivity"]').find('[data-testid="sobol-pairs"]').exists())
      .toBe(true)
    expect(w.text()).not.toContain('Run an analysis')
  })

  it("puts a reduction's Sobol run under Identifiability, not Sensitivity", () => {
    const w = mount(ProgressPanel, { props: { reductionProgress: run('sobol') } })
    expect(w.get('[data-testid="progress-identifiability"]').text()).toContain('Parameter reduction')
    expect(w.find('[data-testid="progress-sensitivity"]').exists()).toBe(false)
  })

  it('keeps the calibration charts under Calibration', () => {
    const w = mount(ProgressPanel, { props: { costHistory: [[1.0], [0.5]] } })
    expect(w.get('[data-testid="progress-calibration"] h2').text()).toBe('Calibration')
  })

  describe('clicking a point sets the parameters (#272)', () => {
    // A stand-in for the Chart.js chart: the line nearest the click.
    const chartNear = (datasetIndex, index) => ({
      getElementsAtEventForMode: () => [{ datasetIndex, index }],
    })

    it('a single-start run sends the generation, denormalised', () => {
      const wrapper = mount(ProgressPanel, {
        props: {
          costHistory: [[2.0], [1.0]],
          paramNames: ['a p', 'a q'],
          paramHistory: [[0.0, 0.5], [0.25, 1.0]],
          paramSpecs: { 'a/p': { min: 1, max: 5 } },
        },
      })
      wrapper.vm.costOptions.onClick({}, [{ index: 1 }])
      wrapper.vm.paramOptions.onClick({}, [{ index: 0 }])
      expect(wrapper.emitted('set-params').map(([e]) => e)).toEqual([
        // a/q has no range, so its value cannot be denormalised: null, never 0.5
        { labels: ['a p', 'a q'], values: [2, null], source: 'generation 1' },
        { labels: ['a p', 'a q'], values: [1, null], source: 'generation 0' },
      ])
      expect(wrapper.find('[data-testid="progress-click-hint"]').exists()).toBe(true)
    })

    it('a multi-start run sends the start nearest the click', () => {
      const startParams = {
        param_names: ['a p', 'a q'],
        starts: [
          [[1, 10], [2, 20]],
          [[3, 30], [4, 40]],
        ],
      }
      const wrapper = mount(ProgressPanel, {
        props: { startCosts: [[5, 4], [6, 3]], startParams },
      })
      // cost chart: one line per start
      wrapper.vm.costOptions.onClick({}, [], chartNear(1, 0))
      // parameter chart: lines parameter-major, so line 3 is a q of start 1
      wrapper.vm.startParamOptions.onClick({}, [], chartNear(3, 1))
      expect(wrapper.emitted('set-params').map(([e]) => e)).toEqual([
        { labels: ['a p', 'a q'], values: [3, 30], source: 'start 1, iteration 0' },
        { labels: ['a p', 'a q'], values: [4, 40], source: 'start 1, iteration 1' },
      ])
    })
  })
})
