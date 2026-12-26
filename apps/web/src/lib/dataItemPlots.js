/**
 * Pooled figures of constants, as libcuflynx draws them (`utilities/pooled_plots.py`): every constant of one label
 * (item_name_for_plotting) whose plot_types hold a pooled type, in any experiment or sub-experiment, on one chart, such
 * as a peak current at each of five holding potentials. `pooled` draws them against the params_to_change value that
 * varies across them, `pooled_vs_exp_name` against each item's experiment.
 */
import { nameDataItemForPlotting } from '@physiomelinks/protocol-kit'
import { constantLineRange, modelFeatureFor, obsModelVar, POOLED_PLOT_TYPES, POOLED_VS_EXP_NAME, overlayPlotTypes, unitForVars } from './plot'

// A params_to_change value that is a trace or shape name: the key cannot be an x axis.
const TRACE = Symbol('trace')

/**
 * The pooled figures of data items carrying their plot_types: `[{ label, kind, items }]`, one per label and pooled
 * type, in order of first appearance.
 */
export function pooledGroups(items) {
  const groups = new Map()
  for (const item of items ?? []) {
    if (item?.data_type !== 'constant') continue
    const label = nameDataItemForPlotting(item)
    for (const kind of overlayPlotTypes(item).filter((type) => POOLED_PLOT_TYPES.has(type))) {
      const key = `${kind}:${label}`
      if (!groups.has(key)) groups.set(key, { label, kind, items: [] })
      groups.get(key).items.push(item)
    }
  }
  return [...groups.values()]
}

/** params_to_change[key] at a point: a number, null (null or absent: the model's value) or TRACE. */
function rawInput(paramsToChange, key, { exp, sub }) {
  let value = Array.isArray(paramsToChange[key]) ? paramsToChange[key][exp] : null
  if (Array.isArray(value)) value = value[sub]
  if (value == null || Number.isNaN(value)) return null
  return typeof value === 'number' ? value : TRACE
}

/**
 * The params_to_change keys with a null or absent value in some sub-experiment. A live run asks for them as outputs, so
 * `pooledCells` can read the value each had.
 */
export function nullInputs(protocol) {
  const inputs = protocol?.params_to_change ?? {}
  return Object.keys(inputs).filter((key) =>
    (protocol.sim_times ?? []).some((subs, exp) =>
      (Array.isArray(subs) ? subs : [subs]).some((_, sub) => rawInput(inputs, key, { exp, sub }) === null)))
}

/**
 * The value an input held through one sub-experiment of a run, or null when the run has no trace of it or it moved (a
 * state). The sample at a sub-experiment's start is the end of the one before.
 */
function heldValue(run, key, sub, subexpTimes) {
  const time = run?.time ?? []
  const values = run?.outputs?.[key]
  if (!time.length || values?.length !== time.length) return null
  const { lo, hi } = constantLineRange({ subexperiment_idx: sub },
    { xMin: time[0], xMax: time[time.length - 1], subexpTimes })
  const slack = 1e-6 * (hi - lo)
  const held = values.filter((_, i) => time[i] > lo + slack && time[i] <= hi + slack)
  return held.length && Number.isFinite(held[0]) && held.every((v) => v === held[0]) ? held[0] : null
}

/** The closest spacing of `xs`, 1 for a single x. */
function stepOf(xs) {
  const distinct = [...new Set(xs.filter((x) => x != null))].sort((a, b) => a - b)
  return distinct.length > 1 ? Math.min(...distinct.slice(1).map((x, i) => x - distinct[i])) : 1
}

/** One tick per experiment, or per (experiment, sub-experiment) in an experiment with several points. */
function experimentLayout(points, experimentLabels) {
  const perExperiment = new Map()
  for (const { exp } of points) perExperiment.set(exp, (perExperiment.get(exp) ?? 0) + 1)
  const subOf = ({ exp, sub }) => (perExperiment.get(exp) > 1 ? sub : -1)
  const ticks = new Map(points.map((p) => [`${p.exp}:${subOf(p)}`, { exp: p.exp, sub: subOf(p) }]))
  const ordered = [...ticks].sort(([, a], [, b]) => a.exp - b.exp || a.sub - b.sub)
  const place = new Map(ordered.map(([key], n) => [key, n]))
  const name = (exp) => experimentLabels?.[exp] || `experiment ${exp}`
  return {
    xs: points.map((p) => place.get(`${p.exp}:${subOf(p)}`)),
    xLabel: 'experiment',
    ticks: ordered.map(([, { exp, sub }], n) => ({ value: n, label: sub < 0 ? name(exp) : `${name(exp)} / sub ${sub}` })),
    series: null,
    seriesOrder: null,
    fromModel: points.map(() => false),
    step: 1,
    note: '',
  }
}

/**
 * Where each of a pooled figure's `points` (`{ exp, sub }`) goes, by libcuflynx's rule (`pooled_layout`).
 *
 * For `pooled`, x is `plotVs`, else the first params_to_change entry that is a number or null (the model's value,
 * `modelValue(key, point)`) at every point and differs between them, else the experiment. The other entries that vary and are
 * not fixed by x make the series, labelled `k = v, ...`.
 *
 * @returns {{xs: Array<number|null>, xLabel: string, ticks: Array<{value: number, label: string}>|null,
 *   series: string[]|null, seriesOrder: string[]|null, fromModel: boolean[], step: number, note: string}} An x of null
 *   leaves its point out, `ticks` are a categorical axis's, `seriesOrder` the series in order of their values,
 *   `fromModel` whether an x is the model's value, and `note` what the reader should know.
 */
export function pooledLayout(kind, points, paramsToChange, modelValue, { experimentLabels, plotVs } = {}) {
  if (kind === POOLED_VS_EXP_NAME) return experimentLayout(points, experimentLabels)
  const candidates = new Map()
  for (const key of Object.keys(paramsToChange ?? {})) {
    const raw = points.map((point) => rawInput(paramsToChange, key, point))
    if (raw.includes(TRACE)) continue
    candidates.set(key, {
      values: raw.map((v, i) => {
        const value = v ?? modelValue(key, points[i])
        return Number.isFinite(value) ? value : null
      }),
      fromModel: raw.map((v) => v == null),
    })
  }
  const varies = ({ values }) => new Set(values.filter((v) => v != null)).size > 1
  const isUnusable = !!plotVs && !candidates.has(plotVs)
  const xKey = plotVs && !isUnusable ? plotVs : [...candidates.keys()].find((key) => varies(candidates.get(key)))
  const notes = isUnusable ? [`${plotVs} (plot_vs) is a trace in some of these items, so it cannot be the x axis.`] : []
  if (xKey == null) return { ...experimentLayout(points, experimentLabels), note: notes.join(' ') }

  const { values: xs, fromModel } = candidates.get(xKey)
  const missing = xs.filter((x) => x == null).length
  if (missing) notes.push(`${missing} point(s) left out: the model's value of ${xKey} is not known.`)
  const isFixedByX = (values) => {
    const seen = new Map()
    return values.every((v, i) => {
      if (!seen.has(xs[i])) seen.set(xs[i], v)
      return seen.get(xs[i]) === v
    })
  }
  const seriesKeys = [...candidates.keys()].filter((key) => {
    const candidate = candidates.get(key)
    return key !== xKey && varies(candidate) && !isFixedByX(candidate.values)
  })
  let series = null
  let seriesOrder = null
  if (seriesKeys.length) {
    const valuesOf = points.map((_, i) => seriesKeys.map((key) => candidates.get(key).values[i]))
    series = valuesOf.map((values) =>
      seriesKeys.map((key, k) => `${key} = ${values[k] == null ? '?' : Number(values[k].toPrecision(6))}`).join(', '))
    // In order of value, an unknown value last.
    const byLabel = [...new Map(series.map((label, i) => [label, valuesOf[i]]))]
    const compare = (a, b) => (a == null) - (b == null) || (a ?? 0) - (b ?? 0)
    byLabel.sort(([, a], [, b]) => a.reduce((order, v, k) => order || compare(v, b[k]), 0))
    seriesOrder = byLabel.map(([label]) => label)
  }
  return { xs, xLabel: xKey, ticks: null, series, seriesOrder, fromModel, step: stepOf(xs), note: notes.join(' ') }
}

/**
 * The cells of `items`' pooled figures. `items` are the data_items as the plots draw them, carrying their plot_types
 * and the backend's `model_value`; one the backend gave none is computed from its experiment's trace in `experiments`,
 * as its time course would be. A cell's `featureLayout` places its `featureItems` (`buildFeatureChartData`).
 *
 * @param {Object} obsData
 * @param {Object[]} items
 * @param {Array<{time: number[], outputs: Object}>} experiments
 * @param {Object} [options]
 * @param {Object} [options.units] - Units by variable.
 * @param {function(string): number} [options.modelValue] - The model's value of a parameter, for a null input whose
 *   value in its sub-experiment `experiments` does not give.
 */
export function pooledCells(obsData, items, experiments, { units = {}, modelValue = () => null } = {}) {
  const protocol = obsData?.protocol_info ?? {}
  return pooledGroups(items).map(({ label, kind, items: members }) => {
    const points = members.map((item) => ({
      exp: Number(item.experiment_idx ?? 0),
      sub: Number(item.subexperiment_idx ?? 0),
    }))
    const inputValue = (key, { exp, sub }) =>
      heldValue(experiments?.[exp], key, sub, protocol.sim_times?.[exp] ?? []) ?? modelValue(key)
    const featureLayout = pooledLayout(kind, points, protocol.params_to_change, inputValue, {
      experimentLabels: protocol.experiment_labels,
      plotVs: members.find((item) => item.plot_vs)?.plot_vs,
    })
    const featureItems = members.map((item, i) => {
      const run = experiments?.[points[i].exp]
      const feature = run && modelFeatureFor(item, {
        time: run.time ?? [],
        values: run.outputs?.[obsModelVar(item)] ?? [],
        subexpTimes: protocol.sim_times?.[points[i].exp] ?? [],
      })
      return Number.isFinite(feature?.value) ? { ...item, model_value: feature.value } : item
    })
    return {
      key: `${kind}:${label}`,
      title: label,
      varLabel: label,
      yUnit: members[0].unit ?? '',
      xLabel: featureLayout.xLabel,
      xUnit: featureLayout.ticks ? '' : unitForVars(units, [featureLayout.xLabel]),
      simResult: { time: [], outputs: {} },
      featureItems,
      featureLayout,
      dataItems: [],
    }
  })
}

/**
 * Whether an experiment's time course of a variable still earns its place: it does unless every item it would draw is
 * drawn on pooled figures only, as libcuflynx leaves that page out. A variable with no items in the experiment keeps
 * its plot, as does a prediction variable, which is drawn for its trace.
 *
 * @param {number} items - The variable's items in the experiment.
 * @param {number} onTrace - Those drawn over the trace.
 * @param {boolean} isPrediction
 */
export const keepsTimeCourse = (items, onTrace, isPrediction) => isPrediction || items === 0 || onTrace > 0
