import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import AnalysisPanel from './AnalysisPanel.vue'

describe('AnalysisPanel sections fold', () => {
  const sections = (w) => w.findAll('section.analysis-section').map((s) => ({
    title: s.find('h2').text().replace(/^[▾▸]\s*/, '').split(' ')[0],
    folded: 'folded' in s.element.dataset,
  }))

  it('every section is open when no workflow step is selected, and each heading folds it', async () => {
    const w = mount(AnalysisPanel)
    expect(sections(w).every((s) => !s.folded)).toBe(true)
    await w.find('section.analysis-section h2').trigger('click')
    expect(sections(w)[0].folded).toBe(true)
  })

  it('lists its sections in the order of the left tabs (Finbar, 2026-11-20)', () => {
    // Surrogate (Emulator), Identifiability (Parameter reduction, Identifiability),
    // Sensitivity, Calibration, UQ
    expect(sections(mount(AnalysisPanel)).map((s) => s.title)).toEqual(
      ['Emulator', 'Parameter', 'Identifiability', 'Sensitivity', 'Calibration', 'UQ'])
  })

  it("opens only the selected step's section", async () => {
    const w = mount(AnalysisPanel, { props: { focus: 'uq' } })
    const open = sections(w).filter((s) => !s.folded).map((s) => s.title)
    expect(open).toEqual(['UQ'])
    await w.setProps({ focus: 'calibration' })
    expect(sections(w).filter((s) => !s.folded).map((s) => s.title)).toEqual(['Calibration'])
  })

  it("plots each profile of a profile-likelihood run, opened for an identifiability step", () => {
    const iaProfiles = [
      { param_name: 'Hb/kappa_R_state', best_val: 50.6, best_cost: 0.907,
        param_values: [47.6, 50.6, 53.6], costs: [2.7, 0.907, 2.1],
        ci_95: { lower: 49.2, upper: 51.6, cost_threshold: 1.15 } },
      // never crossed the threshold above the best fit: unbounded there
      { param_name: 'Hb/kappa_T_state', best_val: 5.8e9, param_values: [5e9, 5.8e9, 6.6e9],
        costs: [1.4, 0.907, 1.0], ci_95: { lower: 5.3e9, upper: null, cost_threshold: 1.15 } },
    ]
    const w = mount(AnalysisPanel, { props: { focus: 'identifiability', iaProfiles } })
    expect(sections(w).filter((s) => !s.folded).map((s) => s.title)).toEqual(['Identifiability'])
    const plots = w.findAll('[data-testid="profile-plot"]')
    expect(plots).toHaveLength(2)
    expect(plots[0].text()).toContain('Hb/kappa_R_state')
    expect(plots[0].find('[data-testid="profile-interval"]').text()).toContain('95% [49.2, 51.6]')
    expect(plots[0].text()).not.toContain('not bounded')
    expect(plots[0].findAll('.parity-point')).toHaveLength(3)
    // CA's 95% cost threshold, drawn across the plot
    const guide = plots[0].find('[data-testid="chart-guide"]')
    expect(guide.attributes('y1')).toBe(guide.attributes('y2'))
    expect(plots[1].find('[data-testid="profile-interval"]').text()).toContain('unbounded]')
    expect(plots[1].text()).toContain('not bounded on both sides')
  })

  it('says how to get profiles when there are none', () => {
    const w = mount(AnalysisPanel, { props: { focus: 'identifiability' } })
    expect(w.find('[data-testid="identifiability-section"]').text())
      .toContain('Run a profile likelihood')
    expect(w.find('[data-testid="profile-plot"]').exists()).toBe(false)
  })

  it("shows the workflow's figures last, only when a figure step has drawn", async () => {
    const figures = [{ step: 'traces', function: 'sweep_traces', files: [
      { name: 'a.png', url: '/api/workflow/figure?step=traces&name=figure%2Fa.png', image: true },
      { name: 'scores.csv', url: '/api/workflow/figure?step=traces&name=figure%2Fscores.csv', image: false },
    ] }]
    const w = mount(AnalysisPanel, { props: { focus: 'figures', workflowFigures: figures } })
    expect(sections(w).map((s) => s.title).at(-1)).toBe('Figures')
    expect(sections(w).filter((s) => !s.folded).map((s) => s.title)).toEqual(['Figures'])
    const step = w.find('[data-testid="figures-traces"]')
    expect(step.text()).toContain('sweep_traces')
    expect(step.find('img').attributes('src')).toBe(figures[0].files[0].url)
    // a file that is not an image is a link, never a blob: the server serves it
    const links = step.findAll('a')
    expect(links.map((a) => a.attributes('href'))).toEqual(figures[0].files.map((f) => f.url))
    expect(links.every((a) => a.attributes('target') === '_blank')).toBe(true)
    await w.setProps({ workflowFigures: [] })
    expect(w.find('[data-testid="figures-section"]').exists()).toBe(false)
  })
})

describe('AnalysisPanel error bars with no value', () => {
  it('draws a dash and no bar for a null percent error, keeping every label', () => {
    const w = mount(AnalysisPanel, {
      props: { percentError: [12.5, null], stdError: [0.5, 0.2], errorLabels: ['u', 'ratio'] },
    })
    const chart = w.find('[data-testid="percent-error-chart"]')
    expect(chart.exists()).toBe(true)
    expect(chart.text()).toContain('12.5%')
    expect(chart.text()).toContain('ratio')
    expect(chart.text()).toContain('—')
  })
})

const UQ_PARAMS = [
  {
    qname: 'Lotka_Volterra_module/alpha',
    mean: 1.2,
    std: 0.3,
    q05: 0.7,
    q50: 1.2,
    q95: 1.8,
    bins: [0.5, 1.0, 1.5, 2.0],
    counts: [3, 8, 4],
  },
]

describe('AnalysisPanel UQ section', () => {
  it('shows an empty hint when there are no UQ results', () => {
    const wrapper = mount(AnalysisPanel)
    expect(wrapper.text()).toContain('Run a UQ analysis')
    expect(wrapper.find('[data-testid="uq-density"]').exists()).toBe(false)
  })

  it('renders a density plot + stats per parameter, with the LaTeX label', () => {
    const wrapper = mount(AnalysisPanel, {
      props: {
        uqParams: UQ_PARAMS,
        uqMethod: 'mcmc',
        paramLabels: { 'Lotka_Volterra_module/alpha': '\\alpha' },
      },
    })
    const rows = wrapper.findAll('[data-testid="uq-row"]')
    expect(rows).toHaveLength(1)
    // density SVG with a histogram polygon
    const density = wrapper.find('[data-testid="uq-density"]')
    expect(density.exists()).toBe(true)
    expect(density.find('polygon').exists()).toBe(true)
    // mean ± std and the 90% CI are shown
    expect(rows[0].text()).toContain('±')
    expect(rows[0].text()).toContain('90% CI')
    // LaTeX label rendered via KaTeX (not the raw backslash form)
    expect(rows[0].find('.uq-label').html()).toContain('katex')
  })

  it('puts a parameter scale under the posterior', () => {
    // Without it the density has a shape but no position: the mean is in the
    // header text and nothing says where the tails actually reach.
    const wrapper = mount(AnalysisPanel, { props: { uqParams: UQ_PARAMS, uqMethod: 'mcmc' } })
    const axis = wrapper.find('[data-testid="uq-axis"]')
    expect(axis.exists()).toBe(true)
    expect(axis.findAll('span').length).toBeGreaterThan(1)
    // Labels are HTML, positioned by percent: the plot is stretched to the row
    // width, which would distort text drawn inside the SVG.
    expect(axis.find('span').attributes('style')).toContain('left')
  })
})

describe('AnalysisPanel UQ section, a Laplace covariance that is not positive definite', () => {
  const NOT_PD = 'not identifiable (covariance not positive definite)'
  const LAPLACE = [
    { ...UQ_PARAMS[0] },
    {
      qname: 'Lotka_Volterra_module/beta', mean: 0.4, std: null, q05: null, q50: 0.4,
      q95: null, bins: [], counts: [], not_identifiable: NOT_PD,
    },
  ]

  it('says a parameter is not identifiable instead of showing a std or a density', () => {
    const wrapper = mount(AnalysisPanel, { props: { uqParams: LAPLACE, uqMethod: 'laplace' } })
    const rows = wrapper.findAll('[data-testid="uq-row"]')
    expect(rows).toHaveLength(2)
    expect(rows[0].find('[data-testid="uq-density"]').exists()).toBe(true)
    expect(rows[1].find('[data-testid="uq-density"]').exists()).toBe(false)
    expect(rows[1].find('[data-testid="uq-axis"]').exists()).toBe(false)
    expect(rows[1].get('[data-testid="uq-not-identifiable"]').text()).toContain(NOT_PD)
    // never a std of 0, which would read as perfectly determined
    expect(rows[1].text()).not.toContain('±')
    expect(rows[1].text()).not.toContain('90% CI')
  })

  it('reports how many draws fell outside the bounds', () => {
    const wrapper = mount(AnalysisPanel, {
      props: { uqParams: LAPLACE, uqMethod: 'laplace', uqOutsideBounds: { count: 1179, of: 2000 } },
    })
    expect(wrapper.get('[data-testid="uq-outside-bounds"]').text()).toContain(
      '1179 of 2000 draws fell outside the params_for_id bounds')
    const bare = mount(AnalysisPanel, { props: { uqParams: LAPLACE, uqMethod: 'laplace' } })
    expect(bare.find('[data-testid="uq-outside-bounds"]').exists()).toBe(false)
  })
})

const SENS = {
  indices: { local: { 'y^{0,0} [max]': { 'm/a': 0.5, 'm/b': -0.2 } } },
  paramNames: ['m/a', 'm/b'],
  outputNames: ['y^{0,0} [max]'],
}
const SAVED = [
  { id: 1, label: '#1 Sobol · saltelli · n256', at: '10:00:00' },
  { id: 2, label: '#2 Local · FD · current', at: '10:05:00' },
]

describe('AnalysisPanel sensitivity comparison', () => {
  it('lists saved runs and emits select / remove / clear', async () => {
    const wrapper = mount(AnalysisPanel, {
      props: { ...SENS, savedResults: SAVED, selectedResultId: 2 },
    })
    const chips = wrapper.findAll('[data-testid^="run-chip-"]')
    expect(chips).toHaveLength(2)
    expect(wrapper.find('[data-testid="run-chip-2"]').classes()).toContain('active')

    await wrapper.find('[data-testid="run-chip-1"]').trigger('click')
    expect(wrapper.emitted('select-result')[0]).toEqual([1])

    // the × removes that run without also selecting it (@click.stop)
    await wrapper.find('[data-testid="run-remove-1"]').trigger('click')
    expect(wrapper.emitted('remove-result')[0]).toEqual([1])
    expect(wrapper.emitted('select-result')).toHaveLength(1)

    await wrapper.find('[data-testid="clear-runs"]').trigger('click')
    expect(wrapper.emitted('clear-results')).toBeTruthy()
  })

  it('hides the run selector when nothing is saved', () => {
    const wrapper = mount(AnalysisPanel, { props: { ...SENS, savedResults: [] } })
    expect(wrapper.find('[data-testid="saved-runs"]').exists()).toBe(false)
  })

  it('typesets the var^{e,s} [op] output-name column header via KaTeX', () => {
    const wrapper = mount(AnalysisPanel, { props: { ...SENS } })
    const head = wrapper.find('[data-testid="heatmap-table"] thead .col-head')
    // The ^{0,0} superscript means the label is LaTeX, so the cell content is
    // typeset via KaTeX (the raw caret/brace form survives only in the title
    // tooltip, kept for accessibility / hover).
    expect(head.find('.katex').exists()).toBe(true)
    expect(head.attributes('title')).toBe('y^{0,0} [max]')
    // the [operation] suffix is plain text, NOT typeset by KaTeX
    const op = head.find('.op-label')
    expect(op.exists()).toBe(true)
    expect(op.text()).toBe('[max]')
    expect(op.find('.katex').exists()).toBe(false)
    // indices are still looked up by the (reformatted) output-name string key
    const cell = wrapper.find('[data-testid="heatmap-table"] tbody .cell')
    expect(cell.text()).toBe('0.50')
  })
})

describe('AnalysisPanel nominal (local SA)', () => {
  it('shows the nominal parameter values between Runs and Index for a local run', () => {
    const wrapper = mount(AnalysisPanel, {
      props: {
        ...SENS,
        nominal: [1.5, 2.5e-8],
        nominalSource: 'current parameter values (from sliders)',
        paramLabels: { 'm/a': 'a', 'm/b': 'b' },
      },
    })
    const row = wrapper.find('[data-testid="nominal-row"]')
    expect(row.exists()).toBe(true)
    const chips = row.findAll('.nominal-chip')
    expect(chips).toHaveLength(2)
    // Values formatted (plain + scientific), aligned with paramNames.
    expect(chips[0].find('.nominal-val').text()).toBe('1.5')
    expect(chips[1].find('.nominal-val').text()).toBe('2.5e-8')
    // The source of the nominal point is shown.
    expect(row.text()).toContain('from current parameter values')
  })

  it('hides the nominal row for a Sobol (global) run even if nominal is passed', () => {
    const sobol = {
      indices: { S1: { y: { 'm/a': 0.3 } }, ST: { y: { 'm/a': 0.5 } } },
      paramNames: ['m/a'],
      outputNames: ['y'],
    }
    const wrapper = mount(AnalysisPanel, { props: { ...sobol, nominal: [1.0] } })
    expect(wrapper.find('[data-testid="nominal-row"]').exists()).toBe(false)
  })

  it('hides the nominal row for a local run when no nominal is provided', () => {
    const wrapper = mount(AnalysisPanel, { props: { ...SENS } })
    expect(wrapper.find('[data-testid="nominal-row"]').exists()).toBe(false)
  })
})


// Issue #159: manual exploration had a picture and no number. The cost of the
// current parameters belongs where fit is judged, and next to the best fit so
// "am I winning" is answerable.
describe('AnalysisPanel cost (#159)', () => {
  const CURRENT = {
    cost: 1363.2,
    items: [
      { label: 'u_{AR}', percent_error: 5.4, std_error: 0.54, cost: 900 },
      { label: 'v_{AR}', percent_error: -2.9, std_error: -0.29, cost: 463.2 },
    ],
  }
  const BASELINE = {
    label: 'calibration best fit',
    cost: 12.5,
    items: [
      { label: 'u_{AR}', percent_error: 0.9, std_error: 0.09 },
      { label: 'v_{AR}', percent_error: -0.4, std_error: -0.04 },
    ],
  }

  const mountIt = (props = {}) => mount(AnalysisPanel, { props: { ...props } })

  it('shows the current cost even with no calibration to compare against', () => {
    const w = mountIt({ currentCost: CURRENT })
    expect(w.find('[data-testid="analysis-cost-current"]').text()).toBe('1363')
  })

  it('shows the baseline beside it once there is one', () => {
    const w = mountIt({ currentCost: CURRENT, baselineCost: BASELINE })
    expect(w.find('[data-testid="analysis-cost-baseline"]').text()).toBe('12.5')
    expect(w.text()).toContain('calibration best fit')
  })

  it('colours each cost figure as its own series (#221)', () => {
    // The two numbers used to sit in body text, so which cost belonged to
    // which series had to be read from the caption. They now carry the same
    // colours their bars and legend swatches do.
    const w = mountIt({ currentCost: CURRENT, baselineCost: BASELINE })
    const current = w.find('[data-testid="analysis-cost-current"]').attributes('style')
    const baseline = w.find('[data-testid="analysis-cost-baseline"]').attributes('style')

    expect(current).toContain('rgb(91, 155, 213)') // CURRENT_COLOUR  #5b9bd5
    expect(baseline).toContain('rgb(161, 66, 244)') // BASELINE_COLOUR #a142f4
    expect(current).not.toBe(baseline)
  })

  it('offers no comparison when there is nothing to compare with', () => {
    const w = mountIt({ currentCost: CURRENT })
    expect(w.find('[data-testid="compare-costs"]').exists()).toBe(false)
  })

  it('keeps the comparison charts off until asked', () => {
    const w = mountIt({ currentCost: CURRENT, baselineCost: BASELINE })
    expect(w.find('[data-testid="compare-percent-chart"]').exists()).toBe(false)
  })

  it('draws both series once the box is ticked', async () => {
    const w = mountIt({ currentCost: CURRENT, baselineCost: BASELINE })
    await w.find('[data-testid="compare-costs"]').setValue(true)
    const rows = w.findAll('[data-testid="compare-percent-chart"] .bar-row')
    expect(rows).toHaveLength(2)
    // Two fills per row: the current parameters and the baseline.
    expect(rows[0].findAll('.bar-fill')).toHaveLength(2)
  })

  it('gives the two series different colours, since they must be told apart', async () => {
    const w = mountIt({ currentCost: CURRENT, baselineCost: BASELINE })
    await w.find('[data-testid="compare-costs"]').setValue(true)
    const fills = w.findAll('[data-testid="compare-percent-chart"] .bar-fill')
    expect(fills[0].attributes('style')).not.toBe(fills[1].attributes('style'))
  })

  it('says nothing rather than zero when the cost is unknown', () => {
    const w = mountIt({ currentCost: { cost: null, items: [{ label: 'x', percent_error: 1 }] } })
    expect(w.find('[data-testid="analysis-cost-current"]').text()).toBe('—')
  })

  it('shows a cost spanning orders of magnitude without losing it to rounding', () => {
    const w = mountIt({ currentCost: { cost: 0.000123, items: CURRENT.items } })
    expect(w.find('[data-testid="analysis-cost-current"]').text()).toContain('e-4')
  })

  it('skips an observable that could not be scored rather than drawing it at zero', async () => {
    const w = mountIt({
      currentCost: {
        cost: 5,
        items: [
          { label: 'a', percent_error: 5, cost: 5 },
          { label: 'b', percent_error: null, cost: null },
        ],
      },
      baselineCost: BASELINE,
    })
    await w.find('[data-testid="compare-costs"]').setValue(true)
    expect(w.findAll('[data-testid="compare-percent-chart"] .bar-row')).toHaveLength(1)
  })
})


// Found by using it: ticking the box hid the calibration bars instead of adding
// a series beside them, and the best fit's own cost read as a dash.
describe('AnalysisPanel comparison (#159 follow-up)', () => {
  const CURRENT = {
    cost: 1363,
    items: [{ label: 'u', percent_error: 5.4, std_error: 0.54, cost: 900 }],
  }
  const BASELINE = {
    label: 'calibration best fit',
    cost: 12.5,
    items: [{ label: 'u', percent_error: 0.9, std_error: 0.09 }],
  }

  it('replaces the calibration charts rather than adding below them', async () => {
    const w = mount(AnalysisPanel, {
      props: {
        percentError: [1.2],
        stdError: [0.12],
        errorLabels: ['u'],
        currentCost: CURRENT,
        baselineCost: BASELINE,
      },
    })
    expect(w.find('[data-testid="percent-error-chart"]').exists()).toBe(true)
    await w.find('[data-testid="compare-costs"]').setValue(true)
    // The comparison already carries the best fit as its second series, so
    // keeping the originals below would plot the same numbers twice.
    expect(w.find('[data-testid="compare-percent-chart"]').exists()).toBe(true)
    expect(w.find('[data-testid="percent-error-chart"]').exists()).toBe(false)
  })

  it('goes back to the best-fit bars alone when unticked', async () => {
    const w = mount(AnalysisPanel, {
      props: {
        percentError: [1.2],
        stdError: [0.12],
        errorLabels: ['u'],
        currentCost: CURRENT,
        baselineCost: BASELINE,
      },
    })
    const box = w.find('[data-testid="compare-costs"]')
    await box.setValue(true)
    await box.setValue(false)
    expect(w.find('[data-testid="percent-error-chart"]').exists()).toBe(true)
    expect(w.find('[data-testid="compare-percent-chart"]').exists()).toBe(false)
  })

  it('shows the best fit as a number, not a dash', () => {
    const w = mount(AnalysisPanel, { props: { currentCost: CURRENT, baselineCost: BASELINE } })
    expect(w.find('[data-testid="analysis-cost-baseline"]').text()).toBe('12.5')
  })
})

// ---------------------------------------------------------------------------
// Legend for the comparison bars (issue #178)
//
// Ticking "compare" draws two bars per observable in two colours, and nothing
// on screen said which colour was which. The bars are the only thing telling
// the current parameters from the best fit, so an unlabelled colour makes the
// chart unreadable rather than merely terse.
// ---------------------------------------------------------------------------
describe('AnalysisPanel comparison legend (#178)', () => {
  const CURRENT = {
    cost: 1363.2,
    items: [{ label: 'u_{AR}', percent_error: 5.4, std_error: 0.54, cost: 900 }],
  }
  const BASELINE = {
    label: 'calibration best fit',
    cost: 12.5,
    items: [{ label: 'u_{AR}', percent_error: 0.9, std_error: 0.09 }],
  }
  const mountIt = (props = {}) => mount(AnalysisPanel, { props: { ...props } })

  it('names both series once the charts are comparing', async () => {
    const w = mountIt({ currentCost: CURRENT, baselineCost: BASELINE })
    await w.find('[data-testid="compare-costs"]').setValue(true)
    const legends = w.findAll('[data-testid="compare-legend"]')
    // One per chart: the two charts scroll independently, so a single legend at
    // the top is off screen exactly when it is needed.
    expect(legends).toHaveLength(2)
    expect(legends[0].text()).toContain('current parameters')
    expect(legends[0].text()).toContain('calibration best fit')
  })

  it('uses the same colours as the bars it explains', async () => {
    const w = mountIt({ currentCost: CURRENT, baselineCost: BASELINE })
    await w.find('[data-testid="compare-costs"]').setValue(true)
    const swatches = w.find('[data-testid="compare-legend"]').findAll('.legend-swatch')
    const bars = w.find('[data-testid="compare-percent-chart"]').findAll('.bar-fill')
    // Bound from the same constants as the bars, so the two cannot drift.
    expect(swatches[0].attributes('style')).toContain(
      bars[0].attributes('style').match(/background:[^;]+/)[0],
    )
    expect(swatches[1].attributes('style')).toContain(
      bars[1].attributes('style').match(/background:[^;]+/)[0],
    )
  })

  it('is not shown when there is nothing to compare against', () => {
    const w = mountIt({ currentCost: CURRENT })
    expect(w.find('[data-testid="compare-legend"]').exists()).toBe(false)
  })

  it('takes the baseline’s own name, so it is not always “baseline”', async () => {
    const w = mountIt({
      currentCost: CURRENT,
      baselineCost: { ...BASELINE, label: 'bounds centre' },
    })
    await w.find('[data-testid="compare-costs"]').setValue(true)
    expect(w.find('[data-testid="compare-legend"]').text()).toContain('bounds centre')
  })
})

describe('emulator error', () => {
  const METADATA = {
    feature_labels: ['x (max a/x)', 'y (max a/y)'],
    feature_r2: [0.999, 0.42],
    feature_rmse: [0.01, 0.9],
    feature_mae: [0.008, 0.7],
    feature_bias: [0.0, -0.6],
    feature_max_abs_error: [0.02, 1.4],
    feature_nrmse: [0.002, 0.31],
  }
  const POINTS = {
    theta: [[0.1, 1.0], [0.9, 2.0]],
    y_true: [[1.0, 5.0], [2.0, 6.0]],
    y_pred: [[1.05, 4.0], [1.90, 6.9]],
    residual: [[0.05, -1.0], [-0.10, 0.9]],
    feature_labels: METADATA.feature_labels,
    param_entry_labels: ['a/p', 'a/q'],
  }

  it('says what to do when no emulator has been trained', () => {
    const wrapper = mount(AnalysisPanel)
    expect(wrapper.find('[data-testid="emulator-error-table"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Train an emulator')
  })

  it('shows every statistic, because R2 alone cannot rank features', () => {
    const wrapper = mount(AnalysisPanel, { props: { emulatorMetadata: METADATA } })
    const table = wrapper.find('[data-testid="emulator-error-table"]')
    expect(table.exists()).toBe(true)
    const text = table.text()
    // The second feature scores badly and is biased low; both must be visible,
    // since a good R2 with a bias shifts every downstream cost.
    expect(text).toContain('0.4200')
    expect(text).toContain('-0.600')
  })

  it('distinguishes "no emulator" from "no held-out points"', () => {
    // An emulator trained before CA saved them is still a usable emulator; the
    // summary is real and only the plots are missing.
    const wrapper = mount(AnalysisPanel, { props: { emulatorMetadata: METADATA } })
    expect(wrapper.find('[data-testid="emu-no-points"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="emu-parity"]').exists()).toBe(false)
  })

  it('plots predicted against simulated on a shared range', () => {
    const wrapper = mount(AnalysisPanel, {
      props: { emulatorMetadata: METADATA, emulatorErrorPoints: POINTS },
    })
    const parity = wrapper.find('[data-testid="emu-parity"]')
    expect(parity.exists()).toBe(true)
    // One point per held-out sample.
    expect(parity.findAll('.parity-point')).toHaveLength(2)
    // And a residual panel per parameter, which is what says *where* it is wrong.
    expect(wrapper.findAll('[data-testid="emu-residual"]')).toHaveLength(2)
  })

  it('clicking a held-out point asks for the parameters it was simulated at (#272)', async () => {
    const wrapper = mount(AnalysisPanel, {
      props: { emulatorMetadata: METADATA, emulatorErrorPoints: POINTS },
    })
    // the second point, in the parity plot and in a residual plot alike
    await wrapper.findAll('[data-testid="emu-parity"] [data-testid="chart-point"]')[1].trigger('click')
    await wrapper.findAll('[data-testid="emu-residual"]')[0]
      .findAll('[data-testid="chart-point"]')[1].trigger('click')
    const sent = wrapper.emitted('set-params')
    expect(sent).toHaveLength(2)
    for (const [payload] of sent) {
      expect(payload).toEqual({
        labels: ['a/p', 'a/q'],
        values: [0.9, 2.0],
        source: 'emulator held-out point 2',
      })
    }
  })

  it('gives every emulator plot named, ticked axes', () => {
    // A scatter with no axes shows the shape of the error but not its size.
    const wrapper = mount(AnalysisPanel, {
      props: { emulatorMetadata: METADATA, emulatorErrorPoints: POINTS },
    })
    const parity = wrapper.find('[data-testid="emu-parity"]')
    expect(parity.text()).toContain('simulated')
    expect(parity.text()).toContain('emulated')
    expect(parity.findAll('.tick').length).toBeGreaterThan(0)

    for (const res of wrapper.findAll('[data-testid="emu-residual"]')) {
      expect(res.text()).toContain('residual')
      expect(res.findAll('.tick').length).toBeGreaterThan(0)
    }
  })

  it('normalises the residual by the truth, so the axis carries a size', () => {
    // A raw residual axis whose only labelled value is the zero line says the
    // error has a shape but not how big it is. Dividing by the ground truth
    // makes 0.05 mean "5% out" without knowing the feature's units.
    const wrapper = mount(AnalysisPanel, {
      props: { emulatorMetadata: METADATA, emulatorErrorPoints: POINTS },
    })
    const res = wrapper.find('[data-testid="emu-residual"]')
    expect(res.text()).toContain('residual / truth')
    // POINTS feature 0: residuals 0.05 and -0.10 against truths 1.0 and 2.0.
    const ys = res.findAll('.parity-point').map((p) => Number(p.attributes('cy')))
    const guideY = Number(res.find('[data-testid="chart-guide"]').attributes('y1'))
    // 0.05/1.0 = +0.05 and -0.10/2.0 = -0.05 are equal and opposite, so the two
    // points sit the same distance either side of zero -- which the raw
    // residuals (0.05, -0.10) would not do.
    expect(guideY - ys[0]).toBeCloseTo(ys[1] - guideY, 6)
    // and the ticks show real fractions, not just the zero line
    const labels = res.findAll('.tick').map((t) => t.text())
    expect(labels.filter((t) => t !== '0').length).toBeGreaterThan(0)
  })

  it('falls back to the truth spread when a truth is zero, and says so', () => {
    // Dividing by zero would plot Infinity; dropping the point would hide error.
    const zeroTruth = {
      ...POINTS,
      y_true: [[0.0, 5.0], [2.0, 6.0]],
    }
    const wrapper = mount(AnalysisPanel, {
      props: { emulatorMetadata: METADATA, emulatorErrorPoints: zeroTruth },
    })
    const res = wrapper.find('[data-testid="emu-residual"]')
    expect(res.text()).toContain('residual / range')
    expect(wrapper.text()).toContain('at least one of them is zero')
    for (const p of res.findAll('.parity-point')) {
      expect(Number.isFinite(Number(p.attributes('cy')))).toBe(true)
    }
  })

  it('scales the parity plot with the data, not with the box', () => {
    // The 1:1 line used to be a CSS-rotated div sized 141.4% of the box, which
    // is the diagonal only when the box is square; at any other width it left
    // exact predictions sitting off the line. It is drawn in the points' own
    // coordinates now, so this holds whatever width the panel is given.
    const exact = {
      ...POINTS,
      y_true: [[1.0, 5.0], [2.0, 6.0]],
      y_pred: [[1.0, 5.0], [2.0, 6.0]],
    }
    const wrapper = mount(AnalysisPanel, {
      props: { emulatorMetadata: METADATA, emulatorErrorPoints: exact },
    })
    const guide = wrapper.find('[data-testid="emu-parity"] [data-testid="chart-guide"]')
    const at = (a) => Number(guide.attributes(a))
    const points = wrapper.findAll('[data-testid="emu-parity"] .parity-point')
    expect(points.length).toBe(2)
    for (const pt of points) {
      const t = (Number(pt.attributes('cx')) - at('x1')) / (at('x2') - at('x1'))
      expect(Number(pt.attributes('cy'))).toBeCloseTo(at('y1') + t * (at('y2') - at('y1')), 6)
    }
  })

  it('heads the section "Emulator", not "Emulator error"', () => {
    // It carries the error statistics, but the section is the emulator's: the
    // plots and whether it is in use for analyses live here too.
    const wrapper = mount(AnalysisPanel, { props: { emulatorMetadata: METADATA } })
    const heads = wrapper.findAll('h2').map((h) => h.text())
    expect(heads.some((h) => h.startsWith('Emulator'))).toBe(true)
    expect(heads.some((h) => h.includes('Emulator error'))).toBe(false)
  })
})

// ---------------------------------------------------------------------------
// Which model the calibration errors describe (#333)
//
// A calibration run with "use the emulator" on fits the surrogate, so the
// percent/std errors it writes and the cost it reports are the emulator's. The
// same best fit put through the solver is the other half of the answer, and
// there was no way to ask for it. Both arrive already measured, at one point and
// through one cost path, so the tick box only chooses which is drawn.
// ---------------------------------------------------------------------------
describe('AnalysisPanel calibration source (#333)', () => {
  const MODEL = {
    cost: 12.5,
    n_weighted: 2,
    items: [
      { label: 'u', observed: 10, model: 9, percent_error: -10, std_error: -1, cost: 12 },
      { label: 'v', observed: 4, model: 4.4, percent_error: 10, std_error: 0.4, cost: 13 },
    ],
  }
  const EMULATED = {
    cost: 9.5,
    n_weighted: 2,
    items: [
      { label: 'u', observed: 10, model: 9.6, percent_error: -4, std_error: -0.4, cost: 9 },
      { label: 'v', observed: 4, model: 4.1, percent_error: 2.5, std_error: 0.1, cost: 10 },
    ],
  }
  const CALIB = { percentError: [-4, 2.5], stdError: [-0.4, 0.1], errorLabels: ['u', 'v'] }

  const mountIt = (props = {}) =>
    mount(AnalysisPanel, {
      props: {
        ...CALIB,
        bestFitModelCost: MODEL,
        bestFitEmulatorCost: EMULATED,
        ...props,
      },
    })

  it('offers the choice only when both sides exist', () => {
    expect(mountIt().find('[data-testid="calibration-source"]').exists()).toBe(true)
    // No emulator for this study: the section is exactly what it was.
    const alone = mountIt({ bestFitEmulatorCost: null })
    expect(alone.find('[data-testid="calibration-source"]').exists()).toBe(false)
    expect(alone.find('[data-testid="percent-error-chart"]').exists()).toBe(true)
    // No calibration to describe.
    const none = mount(AnalysisPanel, { props: { bestFitModelCost: MODEL } })
    expect(none.find('[data-testid="calibration-source"]').exists()).toBe(false)
  })

  it('names the model the bars came from, and adds the emulator when comparing', async () => {
    const w = mountIt()
    expect(w.find('[data-testid="calibration-source-label"]').text()).toContain(
      'the forward model',
    )
    expect(w.find('[data-testid="calibration-source-cost"]').text()).toBe('12.5')
    // Off by default: a second set of bars is a comparison when asked for.
    expect(w.find('[data-testid="calibration-emulator-cost"]').exists()).toBe(false)
    await w.find('[data-testid="compare-with-emulator"]').setValue(true)
    expect(w.find('[data-testid="calibration-emulator-cost"]').text()).toBe('9.5')
  })

  it('is off by default, whatever the calibration minimised', () => {
    // The tick box means "show me both", so it starts unticked even when the
    // calibration itself ran on the emulator -- the caption says which model the
    // single-source bars belong to.
    for (const usedEmulator of [true, false]) {
      const w = mountIt({ calibrationUsedEmulator: usedEmulator })
      expect(w.find('[data-testid="compare-with-emulator"]').element.checked).toBe(false)
      expect(w.find('[data-testid="emulator-percent-chart"]').exists()).toBe(false)
      expect(w.find('[data-testid="percent-error-chart"]').text()).toContain('-10.0%')
    }
  })

  it('draws two bars per observable when comparing, like the current comparison', async () => {
    const w = mountIt()
    await w.find('[data-testid="compare-with-emulator"]').setValue(true)

    const percent = w.find('[data-testid="emulator-percent-chart"]')
    const std = w.find('[data-testid="emulator-std-chart"]')
    expect(percent.exists()).toBe(true)
    expect(std.exists()).toBe(true)
    // Two fills per row: the forward model and the emulator at the same best fit.
    expect(percent.findAll('.bar-row').length).toBe(2)
    expect(percent.findAll('.bar-row')[0].findAll('.bar-fill').length).toBe(2)
    expect(std.findAll('.bar-row')[0].findAll('.bar-fill').length).toBe(2)
    // ...and the legend says which is which.
    expect(w.find('[data-testid="emulator-compare-legend"]').text()).toContain('emulator')
  })

  // The comparison *replaces* the plain charts, exactly as "compare current" does. It used
  // to be a separate v-if outside that chain, so ticking it left the single-source charts up
  // and added a second pair below: two sets of bars for the same observables, with nothing
  // on screen saying the first pair was superseded.
  it('replaces the single-source bars rather than adding a second pair', async () => {
    const w = mountIt()
    expect(w.find('[data-testid="percent-error-chart"]').exists()).toBe(true)

    await w.find('[data-testid="compare-with-emulator"]').setValue(true)

    expect(w.find('[data-testid="percent-error-chart"]').exists()).toBe(false)
    expect(w.find('[data-testid="std-error-chart"]').exists()).toBe(false)
    const labels = w
      .findAll('[data-testid="emulator-percent-chart"] .bar-label')
      .map((n) => n.text())
    expect(labels).toEqual(['u', 'v'])

    // ...and unticking brings them back, rather than leaving nothing.
    await w.find('[data-testid="compare-with-emulator"]').setValue(false)
    expect(w.find('[data-testid="percent-error-chart"]').exists()).toBe(true)
    expect(w.find('[data-testid="emulator-percent-chart"]').exists()).toBe(false)
  })

  // Which model the bars describe matters more while comparing, not less -- so the readout
  // is above the chain rather than inside the branch it used to share with the plain charts.
  it('keeps the calibration-source readout visible while comparing', async () => {
    const w = mountIt()
    await w.find('[data-testid="compare-with-emulator"]').setValue(true)
    expect(w.find('[data-testid="calibration-source-label"]').exists()).toBe(true)
    expect(w.find('[data-testid="calibration-emulator-cost"]').exists()).toBe(true)
  })

  it('falls back to the calibration\'s own vectors when there is nothing to switch', () => {
    const w = mount(AnalysisPanel, { props: { ...CALIB } })
    expect(w.find('[data-testid="percent-error-chart"]').text()).toContain('-4.0%')
    expect(w.find('[data-testid="calibration-source"]').exists()).toBe(false)
  })
})

// --- posterior predictive ---------------------------------------------------
// A chain says what the parameters could be; these say whether the model at
// those parameters reproduces what was measured.

const coverageStub = (predictive = 0.81, dataInterval = 0.79) => ({
  used_emulator: false,
  coverage: {
    num_observables: 12,
    levels: {
      '0.8': { predictive_coverage: predictive, sample_interval_coverage: dataInterval },
      '0.95': { predictive_coverage: 0.94, sample_interval_coverage: 0.96 },
    },
  },
})

const predictiveStub = () => ({
  available: true,
  labels: ['obs_a', 'obs_b'],
  lo: [-1.5, 3.0],
  median: [0.2, 4.0],
  hi: [1.4, 5.0],
  num_samples: 100,
})

describe('AnalysisPanel — posterior predictive', () => {
  it('says a run was not scored rather than showing it as zero', () => {
    const wrapper = mount(AnalysisPanel, {
      props: { uqParams: UQ_PARAMS, uqMethod: 'mcmc' },
    })
    expect(wrapper.find('[data-testid="no-coverage"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="coverage-table"]').exists()).toBe(false)
  })

  it('says a run is not scored because a parameter is not identifiable', () => {
    const wrapper = mount(AnalysisPanel, {
      props: {
        uqParams: [...UQ_PARAMS, {
          qname: 'm/spare', mean: 1, std: null, q05: null, q50: 1, q95: null,
          bins: [], counts: [], not_identifiable: 'not identifiable',
        }],
        uqMethod: 'laplace',
      },
    })
    const hint = wrapper.find('[data-testid="no-coverage"]').text()
    expect(hint).toContain('not identifiable')
    expect(hint).not.toContain('turned off')
  })

  it('shows nothing at all until a UQ run exists', () => {
    const wrapper = mount(AnalysisPanel, {
      props: { coverage: coverageStub(), posteriorPredictive: predictiveStub() },
    })
    expect(wrapper.find('[data-testid="coverage"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="posterior-predictive"]').exists()).toBe(false)
  })

  it('names the parameters whose uncertainty the check leaves out', async () => {
    const wrapper = mount(AnalysisPanel, {
      props: {
        uqParams: UQ_PARAMS, uqMethod: 'laplace', coverage: coverageStub(),
        posteriorPredictive: { ...predictiveStub(), held: ['m/spare', 'm/k'] },
        paramLabels: { 'm/k': 'k_{on}' },
      },
    })
    for (const id of ['predictive-held', 'coverage-held']) {
      const note = wrapper.find(`[data-testid="${id}"]`)
      expect(note.text()).toContain('Leaves out the uncertainty of m/spare, ')
      expect(note.text()).toContain('(not identifiable)')
      expect(note.find('.katex').exists()).toBe(true)
    }
    for (const held of [[], undefined]) {
      await wrapper.setProps({ posteriorPredictive: { ...predictiveStub(), held } })
      expect(wrapper.find('[data-testid="predictive-chart"]').exists()).toBe(true)
      expect(wrapper.find('[data-testid="predictive-held"]').exists()).toBe(false)
      expect(wrapper.find('[data-testid="coverage-held"]').exists()).toBe(false)
    }
  })

  it('reports coverage against its nominal level', () => {
    const wrapper = mount(AnalysisPanel, {
      props: {
        uqParams: UQ_PARAMS, uqMethod: 'mcmc', coverage: coverageStub(),
      },
    })
    const text = wrapper.find('[data-testid="coverage-table"]').text()
    expect(text).toContain('80%')
    expect(text).toContain('81%')
    expect(text).toContain('79%')
  })

  it('marks coverage that is well below nominal', () => {
    const wrapper = mount(AnalysisPanel, {
      props: {
        uqParams: UQ_PARAMS, uqMethod: 'mcmc', coverage: coverageStub(0.0, 0.08),
      },
    })
    // The finding is the gap, not the number -- left unmarked it has to be
    // spotted by comparing two columns of small numbers.
    expect(wrapper.findAll('.coverage-low').length).toBeGreaterThan(0)
  })

  it('says when the check ran against the emulator', () => {
    const withEmulator = { ...coverageStub(), used_emulator: true }
    const wrapper = mount(AnalysisPanel, {
      props: { uqParams: UQ_PARAMS, uqMethod: 'mcmc', coverage: withEmulator },
    })
    expect(wrapper.find('[data-testid="coverage"]').text()).toContain('emulator')
  })

  it('draws one interval per observable, with its median', () => {
    const wrapper = mount(AnalysisPanel, {
      props: {
        uqParams: UQ_PARAMS, uqMethod: 'mcmc',
        coverage: coverageStub(), posteriorPredictive: predictiveStub(),
      },
    })
    const rows = wrapper.find('[data-testid="predictive-chart"]').findAll('.bar-row')
    expect(rows).toHaveLength(2)
    expect(rows[0].text()).toContain('obs_a')
    expect(rows[0].text()).toContain('+0.2σ')
    expect(rows[1].text()).toContain('+4.0σ')
    expect(wrapper.findAll('.predictive-median')).toHaveLength(2)
  })

  it('draws the outputs as violins when the run describes them', async () => {
    const condition = {
      item: 'max V', condition: 'Experiment 0', name: '', measured: 2, std: 1, n: 9,
      min: 0, q25: 1, median: 2, q75: 3, max: 4, density: { y: [0, 4], width: [1, 1] },
    }
    const props = { uqParams: UQ_PARAMS, uqMethod: 'mcmc', coverage: coverageStub(),
      posteriorPredictive: predictiveStub(), observableItems: { 'max V': { unit: 'mV' } } }
    const wrapper = mount(AnalysisPanel, { props })
    expect(wrapper.find('[data-testid="predictive-violins"]').exists()).toBe(false)
    await wrapper.setProps({ posteriorPredictive: {
      ...predictiveStub(), outputs: [{ label: 'max V', conditions: [condition] }] } })
    expect(wrapper.find('[data-testid="violin-unit"]').text()).toBe('mV')
  })

  it('does not draw the chart when the run was not scored', () => {
    const wrapper = mount(AnalysisPanel, {
      props: {
        uqParams: UQ_PARAMS, uqMethod: 'mcmc',
        posteriorPredictive: { available: false },
      },
    })
    expect(wrapper.find('[data-testid="posterior-predictive"]').exists()).toBe(false)
  })
})

describe('AnalysisPanel Validation section (CA #535)', () => {
  const VALIDATION = {
    items: [
      {
        data_item_name: 'y_validation', operand: 'main/y', unit: 'mV', data_type: 'series',
        n_points: 3, rmse: 0.25, nrmse: 0.125, mean_abs_z: 0.5, within_2std: 2 / 3,
        t: [0, 0.5, 1], data: [0, 1, 2], std: [0.5, 0.5, 0.5], model: [0.1, 1.2, 2.4],
      },
      {
        data_item_name: 'v_end', operand: 'main/v', unit: 'm3', data_type: 'constant',
        n_points: 1, rmse: 2, nrmse: 0.5, mean_abs_z: null, within_2std: null,
        t: [2], data: [4], std: null, model: [2],
      },
    ],
  }

  it('is not drawn at all when there is no validation', () => {
    for (const validation of [null, { items: [] }]) {
      const w = mount(AnalysisPanel, { props: { validation } })
      expect(w.find('[data-testid="validation-section"]').exists()).toBe(false)
      expect(w.text()).not.toContain('Validation')
    }
  })

  it('tabulates each item with its scores', () => {
    const w = mount(AnalysisPanel, { props: { validation: VALIDATION } })
    expect(w.find('[data-testid="validation-section"]').exists()).toBe(true)
    const rows = w.findAll('[data-testid="validation-row"]')
    expect(rows).toHaveLength(2)
    const cells = rows[0].findAll('td').map((c) => c.text())
    expect(cells).toEqual(['y_validation', 'main/y', 'mV', '3', '0.250', '0.1250', '0.500', '67%'])
    // No std: the z scores are unknown, which is not the same as zero.
    const noStd = rows[1].findAll('td').map((c) => c.text())
    expect(noStd.slice(6)).toEqual(['—', '—'])
  })

  it('plots the model against the held-out data, with ±std bars', () => {
    const w = mount(AnalysisPanel, { props: { validation: VALIDATION } })
    const charts = w.findAll('[data-testid="validation-chart"]')
    // one chart per series; the constant goes to the shared scalar chart
    expect(charts).toHaveLength(1)
    expect(charts[0].text()).toContain('y_validation')
    expect(charts[0].findAll('.parity-point')).toHaveLength(3)
    expect(charts[0].findAll('[data-testid="chart-error-bar"]')).toHaveLength(3)
    expect(charts[0].find('polyline[data-testid="chart-line"]').exists()).toBe(true)
    const scalars = w.find('[data-testid="validation-features-chart"]')
    expect(scalars.findAll('.parity-point')).toHaveLength(1)
    // without a std, no bar
    expect(scalars.findAll('[data-testid="chart-error-bar"]')).toHaveLength(0)
  })

  it('comes after the Calibration section', () => {
    const w = mount(AnalysisPanel, { props: { validation: VALIDATION } })
    const headings = w.findAll('h2').map((h) => h.text())
    const calib = headings.indexOf('Calibration')
    expect(calib).toBeGreaterThanOrEqual(0)
    expect(headings[calib + 1]).toBe('Validation')
  })
})

describe('AnalysisPanel validation with an older libcuflynx', () => {
  it('shows the one-line note, and no section, when there is no validation', () => {
    const note = 'Validation against the held-out data in prediction_items needs a newer libcuflynx.'
    const w = mount(AnalysisPanel, { props: { validation: null, validationNote: note } })
    expect(w.find('[data-testid="validation-section"]').exists()).toBe(false)
    expect(w.find('[data-testid="validation-needs-newer"]').text()).toBe(note)
  })

  it('shows nothing without a note', () => {
    const w = mount(AnalysisPanel, { props: { validation: null } })
    expect(w.find('[data-testid="validation-needs-newer"]').exists()).toBe(false)
  })
})

describe('AnalysisPanel validation of prediction features (libcuflynx #536)', () => {
  // validation_results.json as libcuflynx wrote it after calibrating the Hudson Bay
  // lynx-hare instance (Lotka_Volterra nn): two held-out series and six scalar
  // features (max / min / mean of each population), rounded to 4 d.p.
  const REAL = {"items": [{"data_item_name": "x_validation", "operand": "mod/x", "operation": null, "unit": "dimensionless", "data_type": "series", "n_points": 21, "rmse": 23.7013, "nrmse": 0.3396, "mean_abs_z": 2.2186, "within_2std": 0.5238, "t": [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0, 20.0], "data": [30.0, 47.2, 70.2, 77.4, 36.3, 20.6, 18.1, 21.4, 22.0, 25.4, 27.1, 40.3, 57.0, 76.6, 52.3, 19.5, 11.2, 7.6, 14.6, 16.2, 24.7], "std": [7.5, 11.8, 17.55, 19.35, 9.075, 5.15, 4.525, 5.35, 5.5, 6.35, 6.775, 10.075, 14.25, 19.15, 13.075, 4.875, 2.8, 1.9, 3.65, 4.05, 6.175], "model": [15.3373, 19.2885, 26.2347, 33.8101, 33.9176, 23.592, 16.113, 14.711, 17.3205, 23.1665, 31.0813, 35.4359, 28.1267, 18.2526, 14.7015, 15.8692, 20.4758, 27.8756, 34.7902, 32.33, 21.5254]}, {"data_item_name": "y_validation", "operand": "mod/y", "operation": null, "unit": "dimensionless", "data_type": "series", "n_points": 21, "rmse": 17.6917, "nrmse": 0.3193, "mean_abs_z": 2.115, "within_2std": 0.4762, "t": [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0, 20.0], "data": [4.0, 6.1, 9.8, 35.2, 59.4, 41.7, 19.0, 13.0, 8.3, 9.1, 7.4, 8.0, 12.3, 19.5, 45.7, 51.1, 29.7, 15.8, 9.7, 10.1, 8.6], "std": [1.0, 1.525, 2.45, 8.8, 14.85, 10.425, 4.75, 3.25, 2.075, 2.275, 1.85, 2.0, 3.075, 4.875, 11.425, 12.775, 7.425, 3.95, 2.425, 2.525, 2.15], "model": [10.1517, 7.4794, 7.1435, 9.7833, 16.731, 21.7544, 17.8035, 11.9207, 8.2569, 6.991, 8.2637, 13.5209, 20.8314, 20.0911, 14.0838, 9.4131, 7.2236, 7.3873, 10.8429, 18.3384, 21.5508]}, {"data_item_name": "x_max_validation", "operand": "mod/x", "operation": "max", "unit": "dimensionless", "data_type": "constant", "n_points": 1, "rmse": 41.9368, "nrmse": 0.5418, "mean_abs_z": 2.1673, "within_2std": 0.0, "t": [20.0], "data": [77.4], "std": [19.35], "model": [35.4632]}, {"data_item_name": "x_min_validation", "operand": "mod/x", "operation": "min", "unit": "dimensionless", "data_type": "constant", "n_points": 1, "rmse": 7.0235, "nrmse": 0.9241, "mean_abs_z": 3.6966, "within_2std": 0.0, "t": [20.0], "data": [7.6], "std": [1.9], "model": [14.6235]}, {"data_item_name": "x_mean_validation", "operand": "mod/x", "operation": "mean", "unit": "dimensionless", "data_type": "constant", "n_points": 1, "rmse": 9.7847, "nrmse": 0.2871, "mean_abs_z": 4.4864, "within_2std": 0.0, "t": [20.0], "data": [34.081], "std": [2.181], "model": [24.2962]}, {"data_item_name": "y_max_validation", "operand": "mod/y", "operation": "max", "unit": "dimensionless", "data_type": "constant", "n_points": 1, "rmse": 37.6454, "nrmse": 0.6338, "mean_abs_z": 2.535, "within_2std": 0.0, "t": [20.0], "data": [59.4], "std": [14.85], "model": [21.7546]}, {"data_item_name": "y_min_validation", "operand": "mod/y", "operation": "min", "unit": "dimensionless", "data_type": "constant", "n_points": 1, "rmse": 2.9909, "nrmse": 0.7477, "mean_abs_z": 2.9909, "within_2std": 0.0, "t": [20.0], "data": [4.0], "std": [1.0], "model": [6.9909]}, {"data_item_name": "y_mean_validation", "operand": "mod/y", "operation": "mean", "unit": "dimensionless", "data_type": "constant", "n_points": 1, "rmse": 7.4722, "nrmse": 0.3705, "mean_abs_z": 5.288, "within_2std": 0.0, "t": [20.0], "data": [20.1667], "std": [1.4131], "model": [12.6944]}]}

  it('names a feature by its operation', () => {
    const w = mount(AnalysisPanel, { props: { validation: REAL } })
    const names = w.findAll('[data-testid="validation-row"]').map((r) => r.findAll('td')[0].text())
    expect(names).toEqual([
      'x_validation', 'y_validation',
      'x_max_validation (max)', 'x_min_validation (min)', 'x_mean_validation (mean)',
      'y_max_validation (max)', 'y_min_validation (min)', 'y_mean_validation (mean)',
    ])
  })

  it('draws the series one chart each and the six features in one parity chart', () => {
    const w = mount(AnalysisPanel, { props: { validation: REAL } })
    const series = w.findAll('[data-testid="validation-chart"]')
    expect(series.map((c) => c.find('h3').text())).toEqual(['x_validation', 'y_validation'])
    const scalars = w.find('[data-testid="validation-features-chart"]')
    expect(scalars.findAll('.parity-point')).toHaveLength(6)
    expect(scalars.findAll('[data-testid="chart-error-bar"]')).toHaveLength(6)
    // each point says which feature it is, the model's value and the data's
    const titles = scalars.findAll('.parity-point title').map((t) => t.text())
    expect(titles[0]).toMatch(/^x_max_validation \(max\): data 77\.4 ± 19\.35, model /)
  })

  it('draws no scalar chart when every item is a series', () => {
    const onlySeries = { items: REAL.items.filter((i) => !i.operation) }
    const w = mount(AnalysisPanel, { props: { validation: onlySeries } })
    expect(w.find('[data-testid="validation-features-chart"]').exists()).toBe(false)
  })
})

describe('AnalysisPanel prediction features in SA and emulator results', () => {
  it('tags the Sobol / local outputs libcuflynx names as prediction features', () => {
    const w = mount(AnalysisPanel, {
      props: {
        indices: { S1: { 'x (Exp0, Sub0)': { a: 0.1 }, 'v_max (Exp0, Sub0)': { a: 0.2 } } },
        paramNames: ['a'],
        outputNames: ['x (Exp0, Sub0)', 'v_max (Exp0, Sub0)'],
        predictionOutputs: ['v_max (Exp0, Sub0)'],
      },
    })
    const heads = w.findAll('.col-head')
    expect(heads[0].find('[data-testid="sa-prediction-tag"]').exists()).toBe(false)
    expect(heads[1].find('[data-testid="sa-prediction-tag"]').text()).toBe('prediction')
  })

  it('tags the emulator features libcuflynx lists as prediction features', () => {
    const w = mount(AnalysisPanel, {
      props: {
        emulatorMetadata: {
          feature_labels: ['x_peak', 'v_max'], prediction_feature_labels: ['v_max'],
          feature_r2: [0.99, 0.95],
        },
      },
    })
    const rows = w.findAll('[data-testid="emulator-error-table"] tbody tr')
    expect(rows[0].find('[data-testid="emulator-prediction-tag"]').exists()).toBe(false)
    expect(rows[1].find('[data-testid="emulator-prediction-tag"]').exists()).toBe(true)
  })
})

describe('AnalysisPanel error bars of observables the cost does not score', () => {
  it('leaves out a weight-0 reference, so its error does not set the scale, and names it', () => {
    const w = mount(AnalysisPanel, {
      props: {
        percentError: [23455293.9, 5.3, -4.5], stdError: [234552.9, 0.05, -0.04],
        errorLabels: ['reference', 'ATP_dependence', 'ATP_dependence'],
        errorScored: [false, true, true],
      },
    })
    const chart = w.find('[data-testid="percent-error-chart"]')
    expect(chart.text()).not.toContain('23455293')
    expect(chart.text()).toContain('5.3%')
    expect(chart.findAll('.bar-row')).toHaveLength(2)
    expect(w.find('[data-testid="error-unscored"]').text()).toContain('reference')
    // the biggest scored error now sets the scale: its bar is half the track
    expect(chart.findAll('.bar-fill')[0].attributes('style')).toContain('width: 50%')
  })

  it('draws every row when the weights cannot be matched to the vectors', () => {
    const w = mount(AnalysisPanel, {
      props: { percentError: [1, 2], stdError: [1, 2], errorLabels: ['a', 'b'],
        errorScored: [true] },
    })
    expect(w.find('[data-testid="percent-error-chart"]').findAll('.bar-row')).toHaveLength(2)
    expect(w.find('[data-testid="error-unscored"]').exists()).toBe(false)
  })
})

describe('AnalysisPanel: a reopened local result that can be wrong (#747)', () => {
  it('says so above the heatmap', () => {
    const wrapper = mount(AnalysisPanel, { props: { ...SENS, mayBeWrong: true } })
    const note = wrapper.find('[data-testid="sa-may-be-wrong"]')
    expect(note.exists()).toBe(true)
    expect(note.text()).toBe('These numbers can be wrong: they were computed before a fix to local sensitivity. Run the analysis again.')
    expect(note.text()).toContain('Run the analysis again')
  })

  it('says nothing for a result that is right', () => {
    const wrapper = mount(AnalysisPanel, { props: { ...SENS } })
    expect(wrapper.find('[data-testid="sa-may-be-wrong"]').exists()).toBe(false)
  })
})
