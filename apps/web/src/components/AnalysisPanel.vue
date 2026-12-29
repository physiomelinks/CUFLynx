<script setup>
import { vFold } from '../lib/vFold'
import ReductionResults from './ReductionResults.vue'
import { ref, computed, watch } from 'vue'
import { renderMath, renderLabel } from '../lib/math'
import { fmtSci, fmtSigFigs } from '../lib/format'
import { niceTicks, fmtTick } from '../lib/plot'
import ScatterChart from './ScatterChart.vue'
import PredictiveViolins from './PredictiveViolins.vue'
import { emulatorPredictionFlags } from '../lib/obsDataJson'

const props = defineProps({
  // The section of the workflow step selected (calibration, sensitivity, uq, emulator,
  // reduction, identifiability): only it is open by default; none: every section is.
  focus: { type: String, default: null },
  // A parameter reduction's results (the Identifiability tab runs it), or null.
  reduction: { type: Object, default: null },
  // Sensitivity: { S1: {outName: {param: val}}, ST: {...}, local: {...} }
  indices: { type: Object, default: null },
  paramNames: { type: Array, default: () => [] },
  outputNames: { type: Array, default: () => [] },
  // qname -> LaTeX/plotting name, for the heatmap row labels.
  paramLabels: { type: Object, default: () => ({}) },
  // Local SA only: the nominal (linearisation) parameter point (aligned with
  // paramNames) and a short description of where it came from.
  nominal: { type: Array, default: null },
  nominalSource: { type: String, default: null },
  // A reopened local result from before the fix of #741 that can be wrong (#747).
  mayBeWrong: { type: Boolean, default: false },
  // The outputs that are prediction features (include_prediction_items) -- named by
  // libcuflynx (Sobol's sobol_output_features.json, local SA's rows), never guessed
  // from the label. Tagged in the heatmap.
  predictionOutputs: { type: Array, default: () => [] },
  // Calibration: one error per observable, aligned with errorLabels.
  percentError: { type: Array, default: null },
  stdError: { type: Array, default: null },
  errorLabels: { type: Array, default: () => [] },
  // Whether the cost scores each of those observables (its data_item's weight is not 0),
  // aligned with errorLabels; null when unknown. CA's error vectors list a reference item
  // (weight 0, a denominator another item divides by) too, and its error -- often vast --
  // would set the scale every bar is drawn to.
  errorScored: { type: Array, default: null },
  // The best fit against the obs_data's held-out data (CA #535): CA's
  // validation_results.json, {items: [{data_item_name, operand, unit, data_type,
  // n_points, rmse, nrmse, mean_abs_z, within_2std, t, data, std, model}]}.
  // null when the obs_data held none, and then the section is not drawn at all.
  validation: { type: Object, default: null },
  // One line shown instead of the section when the study has held-out data but
  // the installed libcuflynx cannot validate against it (no param_id.validation).
  // CUFLynx scores nothing itself, so there is then no validation to show.
  validationNote: { type: String, default: '' },
  // Issue #159: the cost and per-observable errors of whatever the sliders
  // currently say, and a baseline to compare them against (the calibration best
  // fit, or a pinned parameter set). Both {cost, items:[{label, percent_error,
  // std_error, cost}]}; null when unknown, which is not the same as zero.
  currentCost: { type: Object, default: null },
  baselineCost: { type: Object, default: null },
  // UQ: per-parameter posteriors [{qname, mean, std, q05, q50, q95, bins, counts}]. A
  // Laplace marginal the data do not pin down has std null and says why in
  // `not_identifiable`; it is shown as that, never as a std of 0.
  uqParams: { type: Array, default: () => [] },
  uqMethod: { type: String, default: null },
  // A Laplace step's draws outside the params_for_id bounds, dropped from its
  // stored distribution: {count, of} (of may be null), or null when not counted.
  uqOutsideBounds: { type: Object, default: null },
  // How well the posterior reproduces the data it was fitted to. null means the
  // run was not scored -- an older engine, or the check turned off -- which is
  // not the same as scoring badly, so the panel says so rather than showing 0.
  coverage: { type: Object, default: null },
  posteriorPredictive: { type: Object, default: null },
  // {data_item_name: data_item} of the obs_data, for the violin plots.
  observableItems: { type: Object, default: () => ({}) },
  // Saved sensitivity runs for comparison: [{ id, label, at }]. The currently
  // shown run's matrix is in `indices`; this list lets the user switch between
  // saved runs (e.g. global Sobol vs local FD) without overwriting.
  savedResults: { type: Array, default: () => [] },
  selectedResultId: { type: [Number, String], default: null },
  // Emulator (CA #333): the trained emulator's metadata and the held-out points
  // it was scored on. Both come from circulatory_autogen's own files -- the
  // statistics say how wrong the emulator is, the points say where.
  emulatorMetadata: { type: Object, default: null },
  emulatorErrorPoints: { type: Object, default: null },
  emulatorInUse: { type: Boolean, default: false },
  // The calibration best fit scored twice (#333): by the solver and by the
  // emulator, at the *same* parameters and through the same cost path. Same
  // shape as `currentCost`, so the bars need no special case for either. Null
  // where that side could not be measured -- no emulator, or no calibration.
  bestFitModelCost: { type: Object, default: null },
  bestFitEmulatorCost: { type: Object, default: null },
  // Whether the last calibration ran on the emulator. It decides which side the
  // toggle starts on, so what is first on screen is what the calibration
  // actually minimised and its reported cost reconciles rather than puzzles.
  calibrationUsedEmulator: { type: Boolean, default: false },
  // The open workflow's figure steps that have drawn (lib/workflowFigures.workflowFigures):
  // [{step, function, files: [{name, url, image}]}]. None: the section is not shown.
  workflowFigures: { type: Array, default: () => [] },
  // A profile-likelihood run's profiles (ca_run_history.profile_likelihood): one
  // {param_name, best_val, best_cost, ci_95: {lower, upper, cost_threshold}, param_values,
  // costs} per entry. None: no such run.
  iaProfiles: { type: Array, default: null },
})

// `set-params`: a held-out emulator point was clicked; { labels, values, source }
// for App to put on the sliders (#272).
const emit = defineEmits([
  'adopt-reduction',
  'select-result',
  'remove-result',
  'clear-results',
  'set-params',
])

// ---- Validation ------------------------------------------------------------
// Read from CA's validation_results.json; nothing is recomputed here. The scores
// are CA's, and the chart plots the very points they were taken at.
const validationItems = computed(() =>
  Array.isArray(props.validation?.items) ? props.validation.items : [],
)
const hasValidation = computed(() => validationItems.value.length > 0)

/** A fraction as a percentage, or a dash when there was no std to judge by. */
function fmtFraction(value) {
  if (value == null || Number.isNaN(Number(value))) return '—'
  return `${Math.round(Number(value) * 100)}%`
}

/**
 * One chart per item: the held-out data with its ±std bars, and the model at the
 * same times. The y range covers the bars as well as the points, so a bar is
 * never clipped into looking tighter than it is.
 */
/** "x (max)" for a scalar feature (an item with an operation), else its name. */
function validationName(item) {
  return item.operation ? `${item.data_item_name} (${item.operation})` : item.data_item_name
}

/**
 * A scalar item: one number against one number -- a prediction feature (an item
 * with an operation, which libcuflynx scores as operation(model operands) at the end
 * of the run) or a plain constant. One chart per scalar would be a page of single
 * dots, so they share one parity chart instead; series keep a chart each.
 */
function isScalarItem(item) {
  return !!item.operation || item.data_type !== 'series'
}

/** One stdev per point, whether the item gave one for all or one each. */
function stdAt(item, i) {
  const std = Array.isArray(item.std) ? item.std.map(Number) : null
  return std ? (std.length === 1 ? std[0] : std[i]) : null
}

/**
 * The scalar items in one parity chart: x the model, y the held-out data ± std, and
 * the y = x line. A point's bar crosses the line exactly when the model is within
 * one std of the data, so agreement reads straight off it.
 */
const validationFeaturePlot = computed(() => {
  const items = validationItems.value.filter(isScalarItem)
  if (!items.length) return null
  const points = items.map((item) => {
    const data = Number(item.data?.[0])
    const model = Number(item.model?.[0])
    const err = stdAt(item, 0)
    return {
      x: model,
      y: data,
      err,
      title: `${validationName(item)}: data ${data}${err != null ? ` ± ${err}` : ''}, model ${model}${item.unit ? ` ${item.unit}` : ''}`,
    }
  })
  const vals = []
  for (const p of points) {
    const e = Number.isFinite(p.err) ? p.err : 0
    vals.push(p.x, p.y - e, p.y + e)
  }
  const finite = vals.filter(Number.isFinite)
  const domain = finite.length ? [Math.min(...finite), Math.max(...finite)] : [0, 1]
  return { points, domain }
})

const validationPlots = computed(() =>
  validationItems.value.filter((item) => !isScalarItem(item)).map((item) => {
    const t = (item.t ?? []).map(Number)
    const data = (item.data ?? []).map(Number)
    const model = (item.model ?? []).map(Number)
    const std = Array.isArray(item.std) ? item.std.map(Number) : null
    const err = (i) => (std ? (std.length === 1 ? std[0] : std[i]) : null)
    const ys = [...model]
    data.forEach((d, i) => {
      const e = Number.isFinite(err(i)) ? err(i) : 0
      ys.push(d - e, d + e)
    })
    const finite = ys.filter(Number.isFinite)
    return {
      name: validationName(item),
      unit: item.unit,
      xDomain: t.length ? [Math.min(...t), Math.max(...t)] : [0, 1],
      yDomain: finite.length ? [Math.min(...finite), Math.max(...finite)] : [0, 1],
      points: data.map((d, i) => ({
        x: t[i],
        y: d,
        err: err(i),
        title: `t = ${t[i]}: data ${d}${std ? ` ± ${err(i)}` : ''}, model ${model[i]}`,
      })),
      line: model.map((m, i) => ({ x: t[i], y: m })),
    }
  }),
)

// ---- Emulator error --------------------------------------------------------
// Everything here is read from CA's emulator_metadata.json / emulator_validation.npz;
// nothing is recomputed. R2 alone cannot rank features -- one can score well and
// still read systematically high -- so the table carries the statistics that can.
const hasEmulator = computed(() => !!props.emulatorMetadata)

const emulatorRows = computed(() => {
  const meta = props.emulatorMetadata
  if (!meta) return []
  const prediction = emulatorPredictionFlags(meta)
  return (meta.feature_labels ?? []).map((label, i) => ({
    label,
    prediction: prediction[i],
    r2: meta.feature_r2?.[i] ?? null,
    rmse: meta.feature_rmse?.[i] ?? null,
    mae: meta.feature_mae?.[i] ?? null,
    bias: meta.feature_bias?.[i] ?? null,
    maxAbs: meta.feature_max_abs_error?.[i] ?? null,
    nrmse: meta.feature_nrmse?.[i] ?? null,
  }))
})

/** Which feature the parity/residual plots show. */
const emulatorFeature = ref(0)
watch(emulatorRows, (rows) => {
  if (emulatorFeature.value >= rows.length) emulatorFeature.value = 0
})

const emulatorFeatureOptions = computed(() =>
  emulatorRows.value.map((r, i) => ({ label: r.label, value: i })),
)

function fmtStat(value, digits = 4) {
  if (value == null || Number.isNaN(Number(value))) return '—'
  const n = Number(value)
  // Small numbers in a table of R2s are unreadable in fixed notation.
  if (n !== 0 && Math.abs(n) < 1e-3) return n.toExponential(1)
  return n.toFixed(digits)
}

/**
 * Parity plot: predicted against true, in *data* units. ScatterChart does the
 * scaling, so the 1:1 line is drawn in the same space as the points it is judged
 * against — as a CSS-rotated div it was only a true diagonal when the box
 * happened to be square. Both axes share one range; a parity plot with
 * independent axes makes any emulator look perfect.
 */
const parityPoints = computed(() => {
  const pts = props.emulatorErrorPoints
  const col = emulatorFeature.value
  if (!pts?.y_true?.length) return null
  const truth = pts.y_true.map((row) => Number(row[col]))
  const pred = pts.y_pred.map((row) => Number(row[col]))
  const lo = Math.min(...truth, ...pred)
  const hi = Math.max(...truth, ...pred)
  return {
    lo,
    hi,
    points: truth.map((t, i) => ({
      x: t,
      y: pred[i],
      title: `simulated ${t}, emulated ${pred[i]}`,
    })),
  }
})

/**
 * Residual against each parameter: where in the space the emulator goes wrong,
 * which is the question a single score cannot answer.
 */
/**
 * Residuals, normalised by the ground truth, so the axis carries a size and not
 * just a zero line: 0.05 is "5% out", which is readable without knowing what
 * this feature's units are or how large it usually is. A raw residual of 3e-4
 * says nothing on its own.
 *
 * Where a truth value is zero the fraction is undefined, so that feature falls
 * back to normalising by the spread of its own truths (what CA's nRMSE does) and
 * the caption says so. Silently plotting Infinity, or quietly dropping those
 * points, would both misreport the error.
 */
const normalisedResiduals = computed(() => {
  const pts = props.emulatorErrorPoints
  const col = emulatorFeature.value
  if (!pts?.residual?.length) return null
  const residuals = pts.residual.map((row) => Number(row[col]))
  const truths = (pts.y_true ?? []).map((row) => Number(row[col]))

  const usable = truths.length === residuals.length && truths.every((t) => t !== 0)
  if (usable) {
    return { basis: 'truth', values: residuals.map((r, i) => r / truths[i]) }
  }
  const spread = truths.length ? Math.max(...truths) - Math.min(...truths) : 0
  if (spread > 0) {
    return { basis: 'spread', values: residuals.map((r) => r / spread) }
  }
  // Nothing to normalise against: show the residual itself rather than invent a scale.
  return { basis: 'raw', values: residuals }
})

const residualByParam = computed(() => {
  const pts = props.emulatorErrorPoints
  const norm = normalisedResiduals.value
  if (!norm) return []
  const worst = Math.max(...norm.values.map((r) => Math.abs(r))) || 1
  return (pts.param_entry_labels ?? []).map((label, p) => {
    const values = pts.theta.map((row) => Number(row[p]))
    return {
      label,
      worst,
      basis: norm.basis,
      // Symmetric about zero, so a systematic offset reads as an offset rather
      // than being re-centred away by the axis.
      lo: Math.min(...values),
      hi: Math.max(...values),
      points: values.map((v, i) => ({
        x: v,
        y: norm.values[i],
        title: `${label} = ${v}, normalised residual ${norm.values[i]}`,
      })),
    }
  })
})

/** Set the sliders to held-out point `i`'s parameters (real units, CA's labels). */
function setParamsToEmulatorPoint(i) {
  const pts = props.emulatorErrorPoints
  const theta = pts?.theta?.[i]
  if (!Array.isArray(theta)) return
  emit('set-params', {
    labels: pts.param_entry_labels ?? [],
    values: theta,
    source: `emulator held-out point ${i + 1}`,
  })
}

/** What the residual axis is divided by, for the axis label and the caption. */
const RESIDUAL_BASIS = {
  truth: { axis: 'residual / truth', note: 'each residual divided by its own ground-truth value, so 0.05 is 5% out' },
  spread: { axis: 'residual / range', note: 'divided by the spread of this feature’s truths, because at least one of them is zero' },
  raw: { axis: 'residual', note: 'left unnormalised: every truth for this feature is the same value' },
}
const residualBasis = computed(
  () => RESIDUAL_BASIS[normalisedResiduals.value?.basis ?? 'raw'],
)

// ---- Sensitivity heatmap ---------------------------------------------------
const predictionOutputSet = computed(() => new Set(props.predictionOutputs ?? []))
function isPredictionOutput(out) {
  return predictionOutputSet.value.has(out)
}
// Sobol runs carry S1/ST; a local (finite-difference) run carries a single
// 'local' matrix of relative sensitivities. Offer whichever kinds are present.
const TYPE_LABELS = {
  S1: 'First-order (S₁)',
  ST: 'Total-order (Sₜ)',
  local: 'Local (∂lnY/∂lnP)',
}
const TYPE_ORDER = ['S1', 'ST', 'local']
const availableTypes = computed(() =>
  TYPE_ORDER.filter((t) => props.indices?.[t]),
)
const indexType = ref('ST')
watch(
  availableTypes,
  (types) => {
    if (!types.length || types.includes(indexType.value)) return
    // Keep the long-standing default of total-order for Sobol runs.
    indexType.value = types.includes('ST') ? 'ST' : types[0]
  },
  { immediate: true },
)
const isLocal = computed(() => indexType.value === 'local')

// A local SA run carries a 'local' matrix (Sobol runs carry S1/ST instead). Only
// for such a run do we show the nominal parameter point it was linearised about.
const isLocalRun = computed(() => !!props.indices?.local)
const nominalPairs = computed(() => {
  if (!isLocalRun.value || !Array.isArray(props.nominal)) return []
  return props.paramNames.map((qname, i) => ({
    qname,
    label: renderMath(props.paramLabels[qname] ?? qname),
    value: fmtSci(props.nominal[i]),
  }))
})

const hasSensitivity = computed(
  () =>
    props.indices &&
    props.paramNames.length > 0 &&
    props.outputNames.length > 0,
)

// indices[type][outName][param] -> value (may be missing / non-finite)
function valueAt(outName, param) {
  const v = props.indices?.[indexType.value]?.[outName]?.[param]
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

// Local coefficients are signed and unbounded; scale colours by the largest
// magnitude in the current matrix so the diverging ramp uses its full range.
const maxAbsLocal = computed(() => {
  if (!isLocal.value) return 1
  let m = 0
  for (const out of props.outputNames) {
    for (const p of props.paramNames) {
      const v = valueAt(out, p)
      if (v != null) m = Math.max(m, Math.abs(v))
    }
  }
  return m || 1
})

// Viridis-ish ramp for Sobol indices (∈ [0,1]); blue–white–red diverging ramp
// for signed local sensitivities.
const RAMP = [
  [68, 1, 84],
  [59, 82, 139],
  [33, 145, 140],
  [94, 201, 98],
  [253, 231, 37],
]
const DIVERGING = [
  [33, 102, 172],
  [247, 247, 247],
  [178, 24, 43],
]

function lerpRamp(ramp, t) {
  t = Math.max(0, Math.min(1, t))
  const seg = t * (ramp.length - 1)
  const i = Math.min(ramp.length - 2, Math.floor(seg))
  const f = seg - i
  const [r1, g1, b1] = ramp[i]
  const [r2, g2, b2] = ramp[i + 1]
  const r = Math.round(r1 + (r2 - r1) * f)
  const g = Math.round(g1 + (g2 - g1) * f)
  const b = Math.round(b1 + (b2 - b1) * f)
  return `rgb(${r}, ${g}, ${b})`
}

function colorFor(value) {
  if (value == null) return 'transparent'
  if (isLocal.value) {
    // Map [-maxAbs, +maxAbs] -> [0, 1] across the diverging ramp (0 -> centre).
    const t = Math.max(-1, Math.min(1, value / maxAbsLocal.value))
    return lerpRamp(DIVERGING, (t + 1) / 2)
  }
  return lerpRamp(RAMP, value) // Sobol indices clamp to [0, 1]
}

// Light text on the dark (high-magnitude) cells, dark text on the light centre.
function textColorFor(value) {
  if (value == null) return 'inherit'
  if (isLocal.value) {
    return Math.abs(value) / maxAbsLocal.value > 0.5 ? '#eee' : '#111'
  }
  return Math.max(0, Math.min(1, value)) > 0.55 ? '#111' : '#eee'
}

// Compact cell label: exponential for very large/small magnitudes.
function fmtCell(value) {
  if (value == null) return '–'
  const a = Math.abs(value)
  return a !== 0 && (a >= 100 || a < 0.01) ? value.toExponential(1) : value.toFixed(2)
}

// ---- Calibration error bars ------------------------------------------------
// ---- ...measured against the model or against the emulator (#333) ----------
// A calibration run with "use the emulator" on fits the *surrogate*, so the
// error vectors it writes describe the emulator's features and its best cost is
// an em cost. The same best fit run through the solver is the other half of the
// answer, and until now there was no way to ask for it. Both sides arrive
// already computed (one request, one point), so this switches between two
// payloads and never triggers a run.
const bothSourcesAvailable = computed(
  () =>
    !!props.bestFitModelCost?.items?.length && !!props.bestFitEmulatorCost?.items?.length,
)
// Off by default, like `compare` below and for the same reason: a second set of
// bars on every chart is a comparison when you asked for one and clutter when you
// did not. It is a *comparison* toggle, not a source switch -- the single-source
// bars stay on the forward model, and ticking this adds the emulator beside it.
const compareEmulator = ref(false)
const calibrationSource = computed(() => {
  if (!bothSourcesAvailable.value) return null
  return props.bestFitModelCost
})
// Said in words, not only by a checked box: the two can differ a lot, and a
// screenshot of the bars has to say which model produced them.
const calibrationSourceLabel = computed(() => 'the forward model')

/** One side's rows for a field, with the observables it could not score dropped. */
function sourceSeries(field) {
  const items = (calibrationSource.value?.items ?? []).filter((i) => i[field] != null)
  return { values: items.map((i) => i[field]), labels: items.map((i) => i.label) }
}

const hasCalibration = computed(
  () =>
    !!calibrationSource.value ||
    (Array.isArray(props.percentError) &&
      props.percentError.length > 0 &&
      Array.isArray(props.stdError) &&
      props.stdError.length > 0),
)

// Green where the fit is good, red where the error is large (so problem
// observables stand out at a glance). |value| beyond `hi` is fully red.
function barColors(values, hi) {
  return (values ?? []).map((v) => {
    const t = Math.max(0, Math.min(1, Math.abs(v) / hi))
    const r = Math.round(112 + (232 - 112) * t)
    const g = Math.round(173 + (74 - 173) * t)
    const b = Math.round(71 + (95 - 71) * t)
    return `rgb(${r}, ${g}, ${b})`
  })
}

// One zero-centered HTML bar per observable. Widths are normalised to the
// largest |error| in that chart; positive errors extend right of centre,
// negative left. `hi` sets the green->red colour scale; `fmt` the value label.
function errorBars(values, hi, fmt, labels = null) {
  const vals = values ?? []
  const names = labels ?? props.errorLabels
  const maxAbs = Math.max(1e-9, ...vals.filter((v) => v != null).map((v) => Math.abs(v)))
  const colors = barColors(vals, hi)
  return vals.map((v, i) => {
    // no error to draw (a percent error against a reference value of 0): the row stays,
    // so labels keep their places, with a dash and no bar
    if (v == null) {
      return { label: names[i] ?? `obs ${i}`, color: 'transparent', width: '0%', left: '50%', text: '—' }
    }
    const halfPct = (Math.min(1, Math.abs(v) / maxAbs) * 50).toFixed(2)
    return {
      label: names[i] ?? `obs ${i}`,
      color: colors[i],
      width: `${halfPct}%`,
      left: v >= 0 ? '50%' : `${(50 - Number(halfPct)).toFixed(2)}%`,
      text: fmt(v),
    }
  })
}

// The selected source's rows where there is a choice, and the calibration's own
// vectors where there is not -- the same bars either way, only the numbers
// behind them change.
/** The calibration's own error vector with the observables the cost does not score left
 * out (errorScored), and their labels. */
function scoredSeries(values) {
  const vals = values ?? []
  const scored = props.errorScored
  if (!Array.isArray(scored) || scored.length !== vals.length) {
    return { values: vals, labels: props.errorLabels }
  }
  const keep = vals.map((_, i) => scored[i] !== false)
  return {
    values: vals.filter((_, i) => keep[i]),
    labels: props.errorLabels.filter((_, i) => keep[i]),
  }
}
// The observables left out of the error charts, named under them.
const unscoredLabels = computed(() => {
  const scored = props.errorScored
  if (calibrationSource.value || !Array.isArray(scored)
      || scored.length !== (props.percentError ?? []).length) return []
  return [...new Set(props.errorLabels.filter((_, i) => scored[i] === false))]
})

const percentBars = computed(() => {
  const fmt = (v) => `${v.toFixed(1)}%`
  if (!calibrationSource.value) {
    const { values, labels } = scoredSeries(props.percentError)
    return errorBars(values, 20, fmt, labels)
  }
  const { values, labels } = sourceSeries('percent_error')
  return errorBars(values, 20, fmt, labels)
})
const stdBars = computed(() => {
  const fmt = (v) => `${v.toFixed(2)}σ`
  if (!calibrationSource.value) {
    const { values, labels } = scoredSeries(props.stdError)
    return errorBars(values, 3, fmt, labels)
  }
  const { values, labels } = sourceSeries('std_error')
  return errorBars(values, 3, fmt, labels)
})

// ---- Current parameters vs the best fit (#159) -----------------------------
// Off by default: a second set of bars on every chart is a comparison when you
// asked for one and clutter when you did not.
const compare = ref(false)

// One comparison at a time: both draw a second fill into the same bar rows, so
// having both on would put four fills in three colours on every observable, two
// of them the same series. Ticking one clears the other.
watch(compare, (on) => {
  if (on) compareEmulator.value = false
})
watch(compareEmulator, (on) => {
  if (on) compare.value = false
})

const hasCurrentCost = computed(() => !!props.currentCost?.items?.length)
const comparable = computed(() => hasCurrentCost.value || !!props.baselineCost?.items?.length)

function formatCost(value) {
  if (value == null || !Number.isFinite(value)) return '—'
  const abs = Math.abs(value)
  if (abs !== 0 && (abs < 1e-3 || abs >= 1e5)) return value.toExponential(3)
  return value.toPrecision(4).replace(/\.?0+$/, '')
}

/**
 * Bars for a cost payload's errors, in one flat colour.
 *
 * Deliberately not the green->red scale the calibration bars use: those encode
 * *how bad* an error is, and reusing them here would make two series that must
 * be told apart look like one series in two moods. A comparison needs identity,
 * so each set gets a colour of its own.
 */
function costBars(payload, field, fmt, color) {
  const items = payload?.items ?? []
  const values = items.map((i) => i[field]).filter((v) => v != null)
  const maxAbs = Math.max(1e-9, ...values.map((v) => Math.abs(v)))
  return items
    .filter((i) => i[field] != null)
    .map((i) => {
      const halfPct = (Math.min(1, Math.abs(i[field]) / maxAbs) * 50).toFixed(2)
      return {
        label: i.label,
        color,
        width: `${halfPct}%`,
        left: i[field] >= 0 ? '50%' : `${(50 - Number(halfPct)).toFixed(2)}%`,
        text: fmt(i[field]),
      }
    })
}

const CURRENT_COLOUR = '#5b9bd5'
const BASELINE_COLOUR = '#a142f4'
// Distinct from both, since an emulator comparison can be on screen beside a
// current-vs-baseline one.
const EMULATOR_COLOUR = '#e8710a'

const currentPercentBars = computed(() =>
  costBars(props.currentCost, 'percent_error', (v) => `${v.toFixed(1)}%`, CURRENT_COLOUR),
)
const currentStdBars = computed(() =>
  costBars(props.currentCost, 'std_error', (v) => `${v.toFixed(2)}σ`, CURRENT_COLOUR),
)
const baselinePercentBars = computed(() =>
  costBars(props.baselineCost, 'percent_error', (v) => `${v.toFixed(1)}%`, BASELINE_COLOUR),
)
// Forward model vs emulator at the SAME best fit -- the gap between the pairs is
// the surrogate's error there, drawn the way the current-vs-baseline pairs are.
const modelPercentBars = computed(() =>
  costBars(props.bestFitModelCost, 'percent_error', (v) => `${v.toFixed(1)}%`, CURRENT_COLOUR),
)
const modelStdBars = computed(() =>
  costBars(props.bestFitModelCost, 'std_error', (v) => `${v.toFixed(2)}σ`, CURRENT_COLOUR),
)
const emulatorPercentBars = computed(() =>
  costBars(props.bestFitEmulatorCost, 'percent_error', (v) => `${v.toFixed(1)}%`, EMULATOR_COLOUR),
)
const emulatorStdBars = computed(() =>
  costBars(props.bestFitEmulatorCost, 'std_error', (v) => `${v.toFixed(2)}σ`, EMULATOR_COLOUR),
)

const baselineStdBars = computed(() =>
  costBars(props.baselineCost, 'std_error', (v) => `${v.toFixed(2)}σ`, BASELINE_COLOUR),
)

// ---- UQ posterior densities ------------------------------------------------
const PLOT_W = 260
const PLOT_H = 60

const hasUQ = computed(() => Array.isArray(props.uqParams) && props.uqParams.length > 0)

// Build the SVG geometry for one parameter's posterior: a histogram silhouette
// (area polygon from bins/counts), a shaded q05–q95 band and a mean line.
function densityGeometry(p) {
  const bins = p.bins ?? []
  const counts = p.counts ?? []
  const xmin = bins[0]
  const xmax = bins[bins.length - 1]
  const xspan = xmax - xmin || 1
  const maxCount = Math.max(1, ...counts)
  const xOf = (v) => ((v - xmin) / xspan) * PLOT_W
  const yOf = (c) => PLOT_H - (c / maxCount) * PLOT_H

  const pts = [`0,${PLOT_H}`]
  for (let i = 0; i < counts.length; i++) {
    const y = yOf(counts[i]).toFixed(2)
    pts.push(`${xOf(bins[i]).toFixed(2)},${y}`, `${xOf(bins[i + 1]).toFixed(2)},${y}`)
  }
  pts.push(`${PLOT_W},${PLOT_H}`)

  const bandX = xOf(p.q05)
  return {
    points: pts.join(' '),
    meanX: xOf(p.mean).toFixed(2),
    bandX: bandX.toFixed(2),
    bandW: Math.max(0, xOf(p.q95) - bandX).toFixed(2),
    // The parameter scale. The plot is deliberately stretched to the row width,
    // which would distort text drawn inside it, so the tick *marks* live in the
    // SVG and their labels are HTML positioned by percentage.
    ticks: niceTicks(xmin, xmax).map((v) => ({
      at: xOf(v).toFixed(2),
      pct: (((v - xmin) / xspan) * 100).toFixed(3),
      text: fmtTick(v),
    })),
  }
}

const uqPlots = computed(() =>
  props.uqParams.map((p) => ({
    ...p,
    geom: p.not_identifiable || p.std == null ? null : densityGeometry(p),
  })),
)

const uqOutsideBoundsText = computed(() => {
  const ob = props.uqOutsideBounds
  if (!ob || typeof ob.count !== 'number') return ''
  const of = typeof ob.of === 'number' ? ` of ${ob.of}` : ''
  return `${ob.count}${of} draws fell outside the params_for_id bounds and were dropped`
    + ' from the stored distribution.'
})

const uqMethodLabel = computed(() =>
  props.uqMethod === 'laplace' ? 'Laplace' : props.uqMethod === 'mcmc' ? 'MCMC' : '',
)

// --- posterior predictive -------------------------------------------------
// A chain says what the parameters could be. It does not say whether the model
// at those parameters reproduces what was measured, and a bad fit can still
// produce a tidy posterior.
const coverageRows = computed(() => {
  const levels = props.coverage?.coverage?.levels
  if (!levels) return []
  return Object.keys(levels)
    .map(Number)
    .sort((a, b) => a - b)
    .map((level) => {
      const row = levels[String(level)]
      return {
        level,
        label: `${Math.round(level * 100)}%`,
        nominal: level,
        predictive: row.predictive_coverage,
        // Over draws, not over medians: a median can sit dead centre while
        // most of the posterior is nowhere near the data.
        sampleInterval: row.sample_interval_coverage ?? row.data_interval_coverage,
      }
    })
})

const coverageUsedEmulator = computed(() => props.coverage?.used_emulator === true)

const coverageObservables = computed(
  () => props.coverage?.coverage?.num_observables ?? null,
)

// Everything arrives already scaled to each measurement's own std, so the axis
// is shared and "inside the error bar" is the same distance for every row.
const PREDICTIVE_LIMIT = 10

const predictiveBars = computed(() => {
  const pp = props.posteriorPredictive
  if (!pp?.available || !Array.isArray(pp.labels) || !pp.labels.length) return []

  const clamp = (v) => Math.max(-PREDICTIVE_LIMIT, Math.min(PREDICTIVE_LIMIT, v))
  const pct = (v) => ((clamp(v) + PREDICTIVE_LIMIT) / (2 * PREDICTIVE_LIMIT)) * 100

  return pp.labels.map((label, i) => {
    const lo = pp.lo[i]
    const hi = pp.hi[i]
    const median = pp.median[i]
    const left = pct(lo)
    const width = Math.max(pct(hi) - left, 0.6)
    return {
      label,
      left: `${left}%`,
      width: `${width}%`,
      medianLeft: `${pct(median)}%`,
      // One std either side of the measurement, the band a fit should land in.
      text: `${median >= 0 ? '+' : ''}${median.toFixed(1)}σ`,
      offScale: Math.abs(median) > PREDICTIVE_LIMIT,
    }
  })
})

/** The parameters a Laplace run's check held at their best fit (qnames). */
const predictiveHeld = computed(() => props.posteriorPredictive?.held ?? [])

const hasPredictive = computed(() => predictiveBars.value.length > 0)
const predictiveBandLeft = computed(
  () => `${((PREDICTIVE_LIMIT - 1) / (2 * PREDICTIVE_LIMIT)) * 100}%`,
)
const predictiveBandWidth = computed(() => `${(2 / (2 * PREDICTIVE_LIMIT)) * 100}%`)

/**
 * Each profile as a plot: cost against the profiled value, CA's 95% cost threshold across
 * it, and the interval where the profile stays under it. A side with no bound (the
 * profile never crossed the threshold there) is reported as unbounded: on that side the
 * data do not pin the parameter down.
 */
const profilePlots = computed(() =>
  (props.iaProfiles ?? []).map((p) => {
    const xs = (p.param_values ?? []).map(Number)
    const ys = (p.costs ?? []).map(Number)
    const pairs = xs.map((x, i) => ({ x, y: ys[i] }))
      .filter((q) => Number.isFinite(q.x) && Number.isFinite(q.y))
    const ci = p.ci_95 ?? {}
    const threshold = Number.isFinite(ci.cost_threshold) ? ci.cost_threshold : null
    const yValues = [...pairs.map((q) => q.y), ...(threshold === null ? [] : [threshold])]
    const bound = (v) => (v === null || v === undefined ? 'unbounded' : fmtSigFigs(v, 3))
    return {
      name: p.param_name,
      best: fmtSigFigs(p.best_val, 3),
      interval: `[${bound(ci.lower)}, ${bound(ci.upper)}]`,
      identifiable: ci.lower != null && ci.upper != null,
      points: pairs,
      threshold,
      xDomain: [Math.min(...pairs.map((q) => q.x)), Math.max(...pairs.map((q) => q.x))],
      yDomain: [Math.min(...yValues), Math.max(...yValues)],
    }
  }),
)

/** Whether a section starts open: all of them, or only the selected step's. */
function sectionOpen(key) {
  return !props.focus || props.focus === key
}
</script>

<template>
  <div class="analysis-panel" data-testid="analysis-panel">
    <!-- Sensitivity --------------------------------------------------------->
    <section class="analysis-section" v-fold="sectionOpen('emulator')">
      <h2>
        Emulator
        <span v-if="emulatorInUse" class="uq-method"> · in use for analyses</span>
      </h2>
      <p v-if="!hasEmulator" class="empty-hint">
        Train an emulator in the Surrogate tab to see how well it reproduces the
        model.
      </p>
      <template v-else>
        <table class="emu-error-table" data-testid="emulator-error-table">
          <thead>
            <tr>
              <th>Feature</th><th>R²</th><th>nRMSE</th><th>RMSE</th>
              <th>MAE</th><th>Bias</th><th>Max |err|</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, i) in emulatorRows" :key="row.label">
              <td class="emu-error-label">
                <span v-html="renderLabel(row.label)" />
                <span
                  v-if="row.prediction"
                  class="pred-tag"
                  data-testid="emulator-prediction-tag"
                >prediction</span>
              </td>
              <td>{{ fmtStat(row.r2) }}</td>
              <td>{{ fmtStat(row.nrmse) }}</td>
              <td>{{ fmtStat(row.rmse, 3) }}</td>
              <td>{{ fmtStat(row.mae, 3) }}</td>
              <td>{{ fmtStat(row.bias, 3) }}</td>
              <td>{{ fmtStat(row.maxAbs, 3) }}</td>
            </tr>
          </tbody>
        </table>
        <p class="emu-error-note">
          Measured on held-out points the emulator was never fitted to. Bias is
          signed (prediction − truth), so a systematically high emulator is
          distinguishable from a merely noisy one; nRMSE is relative to each
          feature's own spread, so features in different units can be compared.
        </p>

        <p v-if="!emulatorErrorPoints" class="empty-hint" data-testid="emu-no-points">
          This emulator was trained before circulatory_autogen saved its held-out
          points, so only the summary above is available. Retrain it to see where
          the error falls.
        </p>
        <template v-else>
          <label class="field emu-feature-pick">
            <span>Feature</span>
            <!-- A native select: this panel mounts without the PrimeVue plugin
                 in tests, and one dropdown is not worth changing that. -->
            <select
              v-model="emulatorFeature"
              class="emu-feature-select"
              data-testid="emu-feature-select"
            >
              <option v-for="o in emulatorFeatureOptions" :key="o.value" :value="o.value">
                {{ o.label }}
              </option>
            </select>
          </label>

          <p class="emu-error-note" data-testid="emu-click-hint">
            Click a point to set the parameters to the ones it was simulated at.
          </p>
          <section v-fold class="error-chart">
            <h3>Predicted vs simulated</h3>
            <ScatterChart
              data-testid="emu-parity"
              :points="parityPoints?.points ?? []"
              :x-domain="[parityPoints?.lo ?? 0, parityPoints?.hi ?? 1]"
              :y-domain="[parityPoints?.lo ?? 0, parityPoints?.hi ?? 1]"
              x-label="simulated"
              y-label="emulated"
              guide="diagonal"
              square
              clickable
              @point-click="setParamsToEmulatorPoint"
            />
            <small class="emu-error-note">
              Points on the diagonal are exact. Both axes share one range — a
              parity plot with independent axes makes any emulator look perfect.
            </small>
          </section>

          <section v-fold
            v-for="param in residualByParam"
            :key="param.label"
            class="error-chart"
          >
            <h3>Normalised residual vs {{ param.label }}</h3>
            <ScatterChart
              data-testid="emu-residual"
              :points="param.points"
              :x-domain="[param.lo, param.hi]"
              :y-domain="[-param.worst, param.worst]"
              :x-label="param.label"
              :y-label="residualBasis.axis"
              guide="zero"
              clickable
              @point-click="setParamsToEmulatorPoint"
            />
            <small class="emu-error-note">
              Structure here — a trend, or a cluster far from the line — means the
              emulator is wrong in a particular part of the parameter space, not
              uniformly. The axis is {{ residualBasis.note }}.
            </small>
          </section>
        </template>
      </template>
    </section>

    <section class="analysis-section" v-fold="sectionOpen('reduction')" data-testid="reduction-section">
      <h2>Parameter reduction</h2>
      <p v-if="!reduction" class="empty-hint">
        Run a parameter reduction in the Identifiability tab to see the parameters it keeps.
      </p>
      <ReductionResults v-else :reduction="reduction" @adopt="(dir) => emit('adopt-reduction', dir)" />
    </section>

    <section class="analysis-section" v-fold="sectionOpen('identifiability')"
             data-testid="identifiability-section">
      <h2>Identifiability<span v-if="profilePlots.length" class="uq-method"> · profile likelihood</span></h2>
      <p v-if="!profilePlots.length" class="empty-hint">
        Run a profile likelihood to see how well the data pin down each parameter
        (a Laplace analysis is shown under UQ).
      </p>
      <template v-else>
        <p class="empty-hint">
          Each parameter is moved through a range and the others refitted at every value.
          Where the cost stays under the dashed line is its 95% interval.
        </p>
        <section v-for="plot in profilePlots" :key="plot.name" v-fold class="error-chart"
                 data-testid="profile-plot">
          <h3>
            {{ plot.name }}
            <span class="empty-hint" data-testid="profile-interval">
              · best {{ plot.best }} · 95% {{ plot.interval }}<template
                v-if="!plot.identifiable"> · not bounded on both sides</template>
            </span>
          </h3>
          <ScatterChart
            :points="plot.points"
            :line="plot.points"
            :x-domain="plot.xDomain"
            :y-domain="plot.yDomain"
            :x-label="plot.name"
            y-label="cost"
            :guide-y="plot.threshold"
          />
        </section>
      </template>
    </section>

    <section class="analysis-section" v-fold="sectionOpen('sensitivity')">
      <h2>Sensitivity</h2>
      <p v-if="!hasSensitivity" class="empty-hint">
        Run a sensitivity analysis to see the heatmap.
      </p>
      <template v-else>
        <div v-if="savedResults.length" class="saved-runs" data-testid="saved-runs">
          <span class="toolbar-label">Runs</span>
          <div class="run-chips">
            <span
              v-for="r in savedResults"
              :key="r.id"
              class="run-chip"
              :class="{ active: r.id === selectedResultId }"
              :data-testid="`run-chip-${r.id}`"
              :title="r.at ? `saved ${r.at}` : ''"
              @click="emit('select-result', r.id)"
            >
              {{ r.label }}
              <button
                class="run-x"
                title="remove this saved run"
                :data-testid="`run-remove-${r.id}`"
                @click.stop="emit('remove-result', r.id)"
              >
                ×
              </button>
            </span>
          </div>
          <button
            v-if="savedResults.length > 1"
            class="run-clear"
            data-testid="clear-runs"
            @click="emit('clear-results')"
          >
            Clear all
          </button>
        </div>

        <div
          v-if="nominalPairs.length"
          class="nominal-row"
          data-testid="nominal-row"
        >
          <span class="toolbar-label">Nominal</span>
          <div class="nominal-chips">
            <span v-for="p in nominalPairs" :key="p.qname" class="nominal-chip">
              <span class="nominal-name" v-html="p.label" />
              <span class="nominal-val">{{ p.value }}</span>
            </span>
          </div>
          <span v-if="nominalSource" class="nominal-source">from {{ nominalSource }}</span>
        </div>

        <div class="analysis-toolbar">
          <span class="toolbar-label">Index</span>
          <div class="type-toggle">
            <button
              v-for="t in availableTypes"
              :key="t"
              class="toggle-btn"
              :class="{ active: indexType === t }"
              :data-testid="`index-${t.toLowerCase()}`"
              @click="indexType = t"
            >
              {{ TYPE_LABELS[t] }}
            </button>
          </div>
        </div>

        <p v-if="mayBeWrong" class="may-be-wrong" role="note" data-testid="sa-may-be-wrong">
          These numbers can be wrong: they were computed before a fix to local sensitivity.
          Run the analysis again.
        </p>

        <div class="table-wrap">
          <table class="heatmap" data-testid="heatmap-table">
            <thead>
              <tr>
                <th class="corner">parameter \ output</th>
                <th
                  v-for="out in outputNames"
                  :key="out"
                  class="col-head"
                  :title="isPredictionOutput(out) ? `${out} (prediction item)` : out"
                >
                  <span v-html="renderLabel(out)" />
                  <span
                    v-if="isPredictionOutput(out)"
                    class="pred-tag"
                    data-testid="sa-prediction-tag"
                  >prediction</span>
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="param in paramNames" :key="param">
                <th
                  class="row-head"
                  :title="param"
                  v-html="renderMath(paramLabels[param] ?? param)"
                />
                <td
                  v-for="out in outputNames"
                  :key="out"
                  class="cell"
                  :style="{
                    backgroundColor: colorFor(valueAt(out, param)),
                    color: textColorFor(valueAt(out, param)),
                  }"
                  :title="`${param} → ${out}`"
                >
                  {{ fmtCell(valueAt(out, param)) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </section>

    <!-- Calibration --------------------------------------------------------->
    <section class="analysis-section" v-fold="sectionOpen('calibration')">
      <h2>Calibration</h2>

      <!--
        The cost of the current parameters, in the tab where fit is judged
        (#159). Shown whether or not a calibration has run: a manual
        perturbation has a cost too, and that was the whole gap.
      -->
      <!--
        Each figure carries its own series colour (#221), the same one its bars
        and legend swatch use below. The two numbers sat in body text, so which
        cost belonged to which series had to be read from the caption alone.
        CURRENT_COLOUR / BASELINE_COLOUR stay the single definition.
      -->
      <div
        v-if="comparable || bothSourcesAvailable"
        class="cost-summary"
        data-testid="analysis-cost"
      >
        <!--
          The first figure is whichever series the charts are drawing against the
          best fit: the current sliders normally, the emulator when that is what
          is being compared. Showing "current parameters" beside emulator bars
          would put a number on screen that no chart refers to.
        -->
        <div v-if="compareEmulator" class="cost-figure">
          <span class="cost-caption">EM calibration best fit</span>
          <strong
            class="cost-number"
            :style="{ color: EMULATOR_COLOUR }"
            data-testid="analysis-cost-emulator"
          >
            {{ formatCost(bestFitEmulatorCost?.cost) }}
          </strong>
        </div>
        <div v-else class="cost-figure">
          <span class="cost-caption">current parameters</span>
          <strong
            class="cost-number"
            :style="{ color: CURRENT_COLOUR }"
            data-testid="analysis-cost-current"
          >
            {{ formatCost(currentCost?.cost) }}
          </strong>
        </div>
        <div v-if="compareEmulator" class="cost-figure">
          <span class="cost-caption">calibration best fit</span>
          <strong
            class="cost-number"
            :style="{ color: CURRENT_COLOUR }"
            data-testid="analysis-cost-model"
          >
            {{ formatCost(bestFitModelCost?.cost) }}
          </strong>
        </div>
        <div v-else-if="baselineCost" class="cost-figure">
          <span class="cost-caption">{{ baselineCost.label ?? 'baseline' }}</span>
          <strong
            class="cost-number"
            :style="{ color: BASELINE_COLOUR }"
            data-testid="analysis-cost-baseline"
          >
            {{ formatCost(baselineCost.cost) }}
          </strong>
        </div>
        <!--
          One comparison at a time. Both sets of bars share the chart, so ticking
          both would draw four fills per observable in three colours, two of which
          are the same series -- unreadable, and not a comparison of anything.
        -->
        <label v-if="baselineCost" class="cost-compare">
          <input v-model="compare" type="checkbox" data-testid="compare-costs" />
          compare current on the charts
        </label>
        <label v-if="bothSourcesAvailable" class="cost-compare" data-testid="calibration-source">
          <input
            v-model="compareEmulator"
            type="checkbox"
            data-testid="compare-with-emulator"
          />
          compare with the emulator
        </label>
      </div>

      <!--
        Which model the errors below describe (#333). A calibration on the
        emulator fits the surrogate, so its errors and its cost are the
        emulator's; the forward model's, at the same best fit, are the other
        half of the answer. Both were measured once, when the calibration
        finished -- ticking this switches payloads, it does not run anything.
      -->
      <div v-if="bothSourcesAvailable" class="source-toggle">
        <span class="cost-caption" data-testid="calibration-source-label">
          errors and cost from <strong>{{ calibrationSourceLabel }}</strong> at the
          calibration best fit —
          <span data-testid="calibration-source-cost">{{
            formatCost(calibrationSource?.cost)
          }}</span>
          <template v-if="compareEmulator">
            · emulator
            <span data-testid="calibration-emulator-cost">{{
              formatCost(bestFitEmulatorCost?.cost)
            }}</span>
          </template>
        </span>
      </div>

      <p v-if="!hasCalibration && !comparable" class="empty-hint">
        Run a calibration to see per-observable fit errors.
      </p>

      <!--
        One chain, so a comparison *replaces* the plain charts instead of appearing beside
        them. `compare` was already an else-if against the plain charts below; this block
        was a separate v-if, so ticking "compare with the emulator" left the plain charts
        up and added a second pair underneath -- two sets of bars for the same observables,
        one of which nothing on screen said was superseded.
      -->
      <template v-if="bothSourcesAvailable && compareEmulator">
        <section v-fold class="error-chart">
          <h3>Percentage error — forward model vs emulator</h3>
          <div class="chart-legend" data-testid="emulator-compare-legend">
            <span class="legend-item">
              <span class="legend-swatch" :style="{ background: CURRENT_COLOUR }" />
              forward model
            </span>
            <span class="legend-item">
              <span class="legend-swatch" :style="{ background: EMULATOR_COLOUR }" />
              emulator
            </span>
          </div>
          <div class="bar-list" data-testid="emulator-percent-chart">
            <div v-for="(b, i) in modelPercentBars" :key="`em-p${i}`" class="bar-row">
              <span class="bar-label" v-html="renderLabel(b.label)" />
              <div class="bar-track">
                <span class="bar-zero" />
                <span class="bar-fill" :style="{ left: b.left, width: b.width, background: b.color }" />
                <span
                  v-if="emulatorPercentBars[i]"
                  class="bar-fill bar-fill-baseline"
                  :style="{
                    left: emulatorPercentBars[i].left,
                    width: emulatorPercentBars[i].width,
                    background: emulatorPercentBars[i].color,
                  }"
                />
              </div>
              <span class="bar-value">{{ b.text }}</span>
            </div>
          </div>
        </section>
        <section v-fold class="error-chart">
          <h3>Error in standard deviations — forward model vs emulator</h3>
          <div class="bar-list" data-testid="emulator-std-chart">
            <div v-for="(b, i) in modelStdBars" :key="`em-s${i}`" class="bar-row">
              <span class="bar-label" v-html="renderLabel(b.label)" />
              <div class="bar-track">
                <span class="bar-zero" />
                <span class="bar-fill" :style="{ left: b.left, width: b.width, background: b.color }" />
                <span
                  v-if="emulatorStdBars[i]"
                  class="bar-fill bar-fill-baseline"
                  :style="{
                    left: emulatorStdBars[i].left,
                    width: emulatorStdBars[i].width,
                    background: emulatorStdBars[i].color,
                  }"
                />
              </div>
              <span class="bar-value">{{ b.text }}</span>
            </div>
          </div>
        </section>
      </template>

      <template v-else-if="comparable && compare">
        <section v-fold class="error-chart">
          <h3>Percentage error — current vs {{ baselineCost?.label ?? 'baseline' }}</h3>
          <div class="chart-legend" data-testid="compare-legend">
            <span class="legend-item">
              <span class="legend-swatch" :style="{ background: CURRENT_COLOUR }" />
              current parameters
            </span>
            <span class="legend-item">
              <span class="legend-swatch" :style="{ background: BASELINE_COLOUR }" />
              {{ baselineCost?.label ?? 'baseline' }}
            </span>
          </div>
          <div class="bar-list" data-testid="compare-percent-chart">
            <div v-for="(b, i) in currentPercentBars" :key="`c${i}`" class="bar-row">
              <span class="bar-label" v-html="renderLabel(b.label)" />
              <div class="bar-track">
                <span class="bar-zero" />
                <span class="bar-fill" :style="{ left: b.left, width: b.width, background: b.color }" />
                <span
                  v-if="baselinePercentBars[i]"
                  class="bar-fill bar-fill-baseline"
                  :style="{
                    left: baselinePercentBars[i].left,
                    width: baselinePercentBars[i].width,
                    background: baselinePercentBars[i].color,
                  }"
                />
              </div>
              <span class="bar-value">{{ b.text }}</span>
            </div>
          </div>
        </section>
        <section v-fold class="error-chart">
          <h3>Error in standard deviations — current vs {{ baselineCost?.label ?? 'baseline' }}</h3>
          <div class="chart-legend" data-testid="compare-legend">
            <span class="legend-item">
              <span class="legend-swatch" :style="{ background: CURRENT_COLOUR }" />
              current parameters
            </span>
            <span class="legend-item">
              <span class="legend-swatch" :style="{ background: BASELINE_COLOUR }" />
              {{ baselineCost?.label ?? 'baseline' }}
            </span>
          </div>
          <div class="bar-list" data-testid="compare-std-chart">
            <div v-for="(b, i) in currentStdBars" :key="`s${i}`" class="bar-row">
              <span class="bar-label" v-html="renderLabel(b.label)" />
              <div class="bar-track">
                <span class="bar-zero" />
                <span class="bar-fill" :style="{ left: b.left, width: b.width, background: b.color }" />
                <span
                  v-if="baselineStdBars[i]"
                  class="bar-fill bar-fill-baseline"
                  :style="{
                    left: baselineStdBars[i].left,
                    width: baselineStdBars[i].width,
                    background: baselineStdBars[i].color,
                  }"
                />
              </div>
              <span class="bar-value">{{ b.text }}</span>
            </div>
          </div>
        </section>
      </template>
      <!--
        v-else-if: the comparison *replaces* these rather than adding to them.
        Ticked, the comparison charts already carry the best fit as their second
        series, so leaving these below would plot the same numbers twice.
      -->
      <template v-else-if="hasCalibration">
        <section v-fold class="error-chart">
          <h3>Percentage error per observable</h3>
          <p v-if="unscoredLabels.length" class="hint" data-testid="error-unscored">
            Not shown, as the cost does not score them (weight 0):
            <span v-html="unscoredLabels.map(renderLabel).join(', ')" />
          </p>
          <div class="bar-list" data-testid="percent-error-chart">
            <div v-for="(b, i) in percentBars" :key="i" class="bar-row">
              <span class="bar-label" v-html="renderLabel(b.label)" />
              <div class="bar-track">
                <span class="bar-zero" />
                <span
                  class="bar-fill"
                  :style="{ left: b.left, width: b.width, background: b.color }"
                />
              </div>
              <span class="bar-value">{{ b.text }}</span>
            </div>
          </div>
        </section>
        <section v-fold class="error-chart">
          <h3>Error in standard deviations per observable</h3>
          <div class="bar-list" data-testid="std-error-chart">
            <div v-for="(b, i) in stdBars" :key="i" class="bar-row">
              <span class="bar-label" v-html="renderLabel(b.label)" />
              <div class="bar-track">
                <span class="bar-zero" />
                <span
                  class="bar-fill"
                  :style="{ left: b.left, width: b.width, background: b.color }"
                />
              </div>
              <span class="bar-value">{{ b.text }}</span>
            </div>
          </div>
        </section>
      </template>
    </section>

    <!-- Validation ----------------------------------------------------------
         Only when the obs_data carries held-out data (CA #535): an empty
         section here would read as "validated, nothing to say". -->
    <p
      v-if="!hasValidation && validationNote"
      class="emu-error-note"
      data-testid="validation-needs-newer"
    >{{ validationNote }}</p>
    <section v-if="hasValidation" class="analysis-section" v-fold="sectionOpen('calibration')" data-testid="validation-section">
      <h2>Validation</h2>
      <table class="emu-error-table" data-testid="validation-table">
        <thead>
          <tr>
            <th>Item</th><th>Operand</th><th>Unit</th><th>Points</th>
            <th>RMSE</th><th>nRMSE</th><th>Mean |z|</th><th>Within 2σ</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in validationItems"
            :key="item.data_item_name"
            data-testid="validation-row"
          >
            <td class="emu-error-label">{{ validationName(item) }}</td>
            <td>{{ item.operand }}</td>
            <td>{{ item.unit }}</td>
            <td>{{ item.n_points }}</td>
            <td>{{ fmtStat(item.rmse, 3) }}</td>
            <td>{{ fmtStat(item.nrmse) }}</td>
            <td>{{ fmtStat(item.mean_abs_z, 3) }}</td>
            <td>{{ fmtFraction(item.within_2std) }}</td>
          </tr>
        </tbody>
      </table>
      <p class="emu-error-note">
        The calibrated model's prediction of data it was never fitted to. A series
        is compared at its own sample times, a constant at the end of its
        experiment, and an item with an operation as that operation of the
        model's run (e.g. its max). Mean |z| and within 2σ need a std; nRMSE is relative to the
        data's range, so items in different units can be compared.
      </p>

      <section v-fold
        v-if="validationFeaturePlot"
        class="error-chart"
        data-testid="validation-features-chart"
      >
        <h3>Scalar items</h3>
        <div class="chart-legend">
          <span class="legend-item">
            <span class="legend-swatch validation-data" /> held-out data ± std, at the model's value
          </span>
          <span class="legend-item">model = data</span>
        </div>
        <ScatterChart
          :points="validationFeaturePlot.points"
          :x-domain="validationFeaturePlot.domain"
          :y-domain="validationFeaturePlot.domain"
          guide="diagonal"
          square
          x-label="model"
          y-label="held-out data"
        />
      </section>

      <section v-fold
        v-for="plot in validationPlots"
        :key="plot.name"
        class="error-chart"
        data-testid="validation-chart"
      >
        <h3>{{ plot.name }}</h3>
        <div class="chart-legend">
          <span class="legend-item">
            <span class="legend-swatch validation-model" /> model
          </span>
          <span class="legend-item">
            <span class="legend-swatch validation-data" /> held-out data ± std
          </span>
        </div>
        <ScatterChart
          :points="plot.points"
          :line="plot.line"
          :x-domain="plot.xDomain"
          :y-domain="plot.yDomain"
          x-label="time"
          :y-label="plot.unit"
        />
      </section>
    </section>

    <!-- Emulator ------------------------------------------------------------>

    <!-- UQ ------------------------------------------------------------------>
    <section class="analysis-section" v-fold="sectionOpen('uq')">
      <h2>UQ<span v-if="uqMethodLabel" class="uq-method"> · {{ uqMethodLabel }}</span></h2>
      <p v-if="!hasUQ" class="empty-hint">
        Run a UQ analysis to see parameter posteriors.
      </p>
      <div v-else class="uq-list">
        <p v-if="uqOutsideBoundsText" class="empty-hint" data-testid="uq-outside-bounds">
          {{ uqOutsideBoundsText }}
        </p>
        <div v-for="(p, i) in uqPlots" :key="i" class="uq-row" data-testid="uq-row">
          <div class="uq-head">
            <span class="uq-label" v-html="renderMath(paramLabels[p.qname] ?? p.qname)" />
            <span v-if="!p.geom" class="uq-stats" data-testid="uq-not-identifiable">
              {{ p.mean.toPrecision(3) }}:
              {{ p.not_identifiable || 'not identifiable (no finite std)' }}
            </span>
            <span v-else class="uq-stats">
              {{ p.mean.toPrecision(3) }} ± {{ p.std.toPrecision(2) }}
              <span class="uq-ci">
                90% CI [{{ p.q05.toPrecision(3) }}, {{ p.q95.toPrecision(3) }}]
              </span>
            </span>
          </div>
          <svg
            v-if="p.geom"
            class="uq-plot"
            viewBox="0 0 260 60"
            preserveAspectRatio="none"
            data-testid="uq-density"
          >
            <rect :x="p.geom.bandX" y="0" :width="p.geom.bandW" height="60" class="uq-band" />
            <polygon :points="p.geom.points" class="uq-area" />
            <line :x1="p.geom.meanX" y1="0" :x2="p.geom.meanX" y2="60" class="uq-mean" />
            <line
              v-for="t in p.geom.ticks"
              :key="'t' + t.at"
              class="uq-tick"
              :x1="t.at"
              y1="54"
              :x2="t.at"
              y2="60"
            />
          </svg>
          <div v-if="p.geom" class="uq-axis" data-testid="uq-axis">
            <span v-for="t in p.geom.ticks" :key="'l' + t.at" :style="{ left: t.pct + '%' }">
              {{ t.text }}
            </span>
          </div>
        </div>
      </div>

      <!-- Does the posterior reproduce the data it was fitted to? ----------->
      <template v-if="hasUQ">
        <section v-fold v-if="coverageRows.length" class="error-chart" data-testid="coverage">
          <h3>
            Coverage
            <span v-if="coverageObservables" class="uq-method">
              · {{ coverageObservables }} observables
            </span>
            <span v-if="coverageUsedEmulator" class="uq-method">
              · emulator, not solver
            </span>
          </h3>
          <p class="empty-hint">
            An 80% interval that contains 80% of the measurements is calibrated.
            Far below and the posterior is too narrow or biased; far above and it
            is too wide to be saying much.
          </p>
          <p v-if="predictiveHeld.length" class="held-note" data-testid="coverage-held">
            Leaves out the uncertainty of
            <template v-for="(q, i) in predictiveHeld" :key="q"
              ><template v-if="i">, </template
              ><span v-html="renderMath(paramLabels[q] ?? q)"
            /></template>
            (not identifiable): held at the best fit, so the model's intervals can be too narrow.
          </p>
          <table class="coverage-table" data-testid="coverage-table">
            <thead>
              <tr>
                <th>level</th>
                <th>nominal</th>
                <th>data inside model interval</th>
                <th>posterior draws inside data interval</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in coverageRows" :key="row.level">
                <td>{{ row.label }}</td>
                <td>{{ Math.round(row.nominal * 100) }}%</td>
                <td :class="{ 'coverage-low': row.predictive < row.nominal - 0.15 }">
                  {{ Math.round(row.predictive * 100) }}%
                </td>
                <td :class="{ 'coverage-low': row.sampleInterval < row.nominal - 0.15 }">
                  {{ Math.round(row.sampleInterval * 100) }}%
                </td>
              </tr>
            </tbody>
          </table>
        </section>


        <section v-fold v-if="hasPredictive" class="error-chart" data-testid="posterior-predictive">
          <h3>Posterior predictive against the data</h3>
          <p class="empty-hint">
            Each bar is the model's 95% interval over posterior draws, in units of
            that measurement's own standard deviation. The shaded band is the
            measurement ± 1 std, so a bar that misses it is an observable the fit
            does not reproduce.
          </p>
          <p v-if="predictiveHeld.length" class="held-note" data-testid="predictive-held">
            Leaves out the uncertainty of
            <template v-for="(q, i) in predictiveHeld" :key="q"
              ><template v-if="i">, </template
              ><span v-html="renderMath(paramLabels[q] ?? q)"
            /></template>
            (not identifiable): held at the best fit, so the model's intervals can be too narrow.
          </p>
          <div class="bar-list" data-testid="predictive-chart">
            <div v-for="(b, i) in predictiveBars" :key="`pp${i}`" class="bar-row">
              <span class="bar-label">{{ b.label }}</span>
              <div class="bar-track">
                <span
                  class="predictive-band"
                  :style="{ left: predictiveBandLeft, width: predictiveBandWidth }"
                />
                <span class="bar-zero" />
                <span
                  class="bar-fill predictive-interval"
                  :style="{ left: b.left, width: b.width }"
                />
                <span class="predictive-median" :style="{ left: b.medianLeft }" />
              </div>
              <span class="bar-value" :class="{ 'coverage-low': b.offScale }">
                {{ b.text }}
              </span>
            </div>
          </div>
          <template v-if="posteriorPredictive.outputs?.length">
            <h4>Predictions per output</h4>
            <p class="empty-hint">
              The model's value at each posterior draw, in the data's own units, for every
              condition the output was measured in, beside the measurement. Measurement noise is not
              added to the draws, so the model's violin is often the narrower one.
            </p>
            <PredictiveViolins :outputs="posteriorPredictive.outputs" :items="observableItems" />
          </template>
        </section>

        <p
          v-else-if="!coverageRows.length"
          class="empty-hint"
          data-testid="no-coverage"
        >
          <template v-if="uqPlots.some((p) => !p.geom)">
            This run was not scored against its data: the parameters that are not
            identifiable have no spread to draw from.
          </template>
          <template v-else>
            This run was not scored against its data — the engine it ran on has no
            posterior predictive check, or it was turned off for the run.
          </template>
        </p>
      </template>
    </section>

    <section v-if="workflowFigures.length" class="analysis-section" v-fold="sectionOpen('figures')"
             data-testid="figures-section">
      <h2>Figures</h2>
      <p class="empty-hint">Drawn by the workflow's figure steps from the results of other steps.</p>
      <section v-for="fig in workflowFigures" :key="fig.step" v-fold class="error-chart"
               :data-testid="`figures-${fig.step}`">
        <h3>{{ fig.step }} <span class="empty-hint">· {{ fig.function }}</span></h3>
        <div class="workflow-figures">
          <a v-for="f in fig.files" :key="f.url" :href="f.url" target="_blank" rel="noopener" :title="f.name">
            <img v-if="f.image" :src="f.url" :alt="`${fig.step}: ${f.name}`" />
            <code v-else>{{ f.name }}</code>
          </a>
        </div>
      </section>
    </section>
  </div>
</template>

<style scoped>
.error-chart .hint {
  margin: 0 0 0.3rem;
  font-size: 0.8em;
  opacity: 0.7;
}
.workflow-figures {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: flex-start;
}
.workflow-figures img {
  max-width: 100%;
  width: 420px;
  border: 1px solid var(--p-content-border-color, #ccc);
}
/* v-fold: a heading folds its section; a folded section shows its heading alone */
.fold-head {
  cursor: pointer;
  user-select: none;
}
.fold-head::before {
  content: '▾ ';
  opacity: 0.6;
}
[data-folded] > .fold-head::before {
  content: '▸ ';
}
[data-folded] > :not(.fold-head) {
  display: none !important;
}
.emu-error-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.75rem;
}
.emu-error-table th,
.emu-error-table td {
  text-align: right;
  padding: 0.15rem 0.3rem;
  border-bottom: 1px solid var(--p-content-border-color, #eee);
}
.emu-error-table th:first-child,
.emu-error-table td:first-child {
  text-align: left;
}
.emu-error-label {
  max-width: 16rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pred-tag {
  display: inline-block;
  margin-left: 0.25rem;
  padding: 0 0.3rem;
  border-radius: 3px;
  font-size: 0.6rem;
  font-weight: normal;
  background: var(--p-orange-500, #e08a2c);
  color: #111;
  vertical-align: middle;
}
.legend-swatch.validation-model {
  background: var(--p-orange-500, #e08a2c);
}
.legend-swatch.validation-data {
  background: var(--p-primary-color, #5b9bd5);
}
.emu-error-note {
  font-size: 0.7rem;
  opacity: 0.75;
}
.emu-feature-select {
  font-size: 0.75rem;
  max-width: 18rem;
}
.emu-feature-pick {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.8rem;
  margin: 0.4rem 0;
}
/* The plots themselves are ScatterChart; only their headings are styled here. */
.analysis-panel {
  display: flex;
  flex-direction: column;
  gap: 1.25rem;
  padding: 0.5rem;
}
.analysis-section > h2 {
  margin: 0 0 0.5rem;
  font-size: 1.05rem;
  font-weight: 600;
  border-bottom: 1px solid var(--p-content-border-color, #333);
  padding-bottom: 0.25rem;
}
.empty-hint {
  opacity: 0.6;
  padding: 1rem;
}
.analysis-toolbar {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.5rem;
}
.toolbar-label {
  font-size: 0.8rem;
  opacity: 0.7;
}
.saved-runs {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
  margin-bottom: 0.4rem;
}
/* Nominal (linearisation) point for a local SA run — label left, values right. */
.nominal-row {
  display: flex;
  align-items: baseline;
  gap: 0.5rem;
  flex-wrap: wrap;
  margin-bottom: 0.4rem;
}
.nominal-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 0.3rem;
}
.nominal-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 0.3rem;
  font-size: 0.74rem;
  padding: 0.15rem 0.45rem;
  border: 1px solid var(--p-content-border-color, #333);
  border-radius: 6px;
  white-space: nowrap;
}
.nominal-name {
  opacity: 0.8;
}
.nominal-val {
  font-variant-numeric: tabular-nums;
}
.nominal-source {
  font-size: 0.72rem;
  opacity: 0.55;
}
.may-be-wrong {
  margin: 0.4rem 0;
  font-size: 0.8rem;
  color: var(--p-orange-400, #d97706);
}
.run-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 0.3rem;
}
.run-chip {
  display: inline-flex;
  align-items: center;
  gap: 0.25rem;
  font-size: 0.74rem;
  padding: 0.15rem 0.45rem;
  border: 1px solid var(--p-content-border-color, #333);
  border-radius: 999px;
  cursor: pointer;
  opacity: 0.65;
  white-space: nowrap;
}
.run-chip.active {
  opacity: 1;
  border-color: #5b9bd5;
  background: rgba(91, 155, 213, 0.15);
}
.run-x {
  background: transparent;
  border: none;
  color: inherit;
  cursor: pointer;
  opacity: 0.6;
  font-size: 0.9rem;
  line-height: 1;
  padding: 0;
}
.run-x:hover {
  opacity: 1;
  color: #e84a5f;
}
.run-clear {
  background: transparent;
  border: none;
  color: inherit;
  opacity: 0.6;
  cursor: pointer;
  font-size: 0.74rem;
  text-decoration: underline;
}
.type-toggle {
  display: inline-flex;
  border: 1px solid var(--p-content-border-color, #333);
  border-radius: 4px;
  overflow: hidden;
}
.toggle-btn {
  background: transparent;
  border: none;
  color: inherit;
  opacity: 0.6;
  padding: 0.3rem 0.6rem;
  cursor: pointer;
  font-size: 0.8rem;
}
.toggle-btn + .toggle-btn {
  border-left: 1px solid var(--p-content-border-color, #333);
}
.toggle-btn.active {
  opacity: 1;
  background: var(--p-primary-color, #5b9bd5);
  color: #fff;
}
.table-wrap {
  overflow: auto;
}
.heatmap {
  border-collapse: collapse;
  font-size: 0.75rem;
}
.heatmap th,
.heatmap td {
  border: 1px solid var(--p-content-border-color, #333);
  padding: 0.3rem 0.5rem;
  white-space: nowrap;
}
.corner {
  text-align: left;
  font-weight: 600;
  opacity: 0.7;
}
.heatmap .col-head {
  max-width: 160px;
  white-space: normal;
  overflow-wrap: anywhere;
  font-weight: 600;
}
/* The (operation) and (Exp, Sub) of a label are plain text, not math: upright, each kept
   on one line (`:deep`, as the label is `v-html`). */
:deep(.op-label) {
  font-weight: 400;
  font-style: normal;
  white-space: nowrap;
}
.row-head {
  text-align: left;
  font-family: monospace;
  position: sticky;
  left: 0;
  background: var(--p-content-background, #1e1e1e);
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.cell {
  text-align: center;
  font-variant-numeric: tabular-nums;
}
.error-chart + .error-chart {
  margin-top: 1rem;
}
.error-chart h3 {
  margin: 0 0 0.5rem;
  font-size: 0.9rem;
  font-weight: 600;
}
.bar-list {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
  padding: 0.25rem 0;
}
.bar-row {
  display: grid;
  grid-template-columns: 9em 1fr 4.5em;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.8rem;
}
.bar-label {
  overflow: hidden;
  text-overflow: ellipsis;
}
.bar-track {
  position: relative;
  height: 16px;
  background: var(--p-content-hover-background, rgba(127, 127, 127, 0.12));
  border-radius: 3px;
}
.bar-zero {
  position: absolute;
  left: 50%;
  top: 0;
  bottom: 0;
  width: 1px;
  background: var(--p-content-border-color, #555);
}
.bar-fill {
  position: absolute;
  top: 2px;
  bottom: 2px;
  min-width: 1px;
  border-radius: 2px;
}
.bar-value {
  text-align: right;
  font-variant-numeric: tabular-nums;
  opacity: 0.85;
}
.uq-method {
  font-size: 0.8rem;
  font-weight: 400;
  opacity: 0.6;
}
.uq-list {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.uq-row {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}
.uq-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 0.5rem;
  font-size: 0.8rem;
}
.uq-label {
  font-weight: 600;
}
.uq-stats {
  font-variant-numeric: tabular-nums;
  opacity: 0.8;
}
.uq-ci {
  opacity: 0.65;
  margin-left: 0.35rem;
}
.uq-plot {
  width: 100%;
  height: 60px;
  border: 1px solid var(--p-content-border-color, #333);
  border-radius: 4px;
  background: var(--p-content-hover-background, rgba(127, 127, 127, 0.06));
}
.uq-area {
  fill: rgba(91, 155, 213, 0.45);
  stroke: var(--p-primary-color, #5b9bd5);
  stroke-width: 1;
  vector-effect: non-scaling-stroke;
}
.uq-band {
  fill: rgba(112, 173, 71, 0.18);
}
.uq-mean {
  stroke: #ffc000;
  stroke-width: 1.5;
  vector-effect: non-scaling-stroke;
}
.uq-tick {
  stroke: var(--p-content-border-color, #888);
  stroke-width: 1;
  vector-effect: non-scaling-stroke;
}
.uq-axis {
  position: relative;
  height: 0.95rem;
  font-size: 0.65rem;
  opacity: 0.7;
}
.uq-axis span {
  position: absolute;
  transform: translateX(-50%);
  white-space: nowrap;
}

/* Cost summary and the current-vs-baseline comparison (#159). */
.cost-summary {
  display: flex;
  align-items: flex-end;
  gap: 1.5rem;
  margin-bottom: 0.75rem;
  padding: 0.45rem 0.6rem;
  border: 1px solid var(--p-content-border-color, #d5d5d5);
  border-radius: 4px;
}
.cost-figure {
  display: flex;
  flex-direction: column;
  gap: 0.1rem;
}
.cost-caption {
  font-size: 0.68rem;
  text-transform: uppercase;
  letter-spacing: 0.07em;
  opacity: 0.7;
}
.cost-number {
  font-variant-numeric: tabular-nums;
  font-size: 1.05rem;
}
.chart-legend {
  display: flex;
  gap: 1rem;
  align-items: center;
  margin: 0 0 0.35rem 0;
  font-size: 0.78rem;
  color: var(--text-color-secondary, #666);
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
}
.legend-swatch {
  width: 0.85rem;
  height: 0.55rem;
  border-radius: 2px;
  display: inline-block;
  flex: none;
}
.cost-compare {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 0.35rem;
  font-size: 0.78rem;
  cursor: pointer;
}
/* Which model the calibration errors describe (#333). The tick box comes first
   and the answer in words beside it: a checked box alone says nothing in a
   screenshot, and the two sides can differ by a lot. */
.source-toggle {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  margin-bottom: 0.6rem;
}
.source-toggle .cost-compare {
  margin-left: 0;
}
/* The baseline bar sits over the current one, half height, so both are readable
   where they overlap. */
.bar-fill-baseline {
  height: 45%;
  top: 27%;
  opacity: 0.95;
}
/* Posterior predictive ---------------------------------------------------- */
.coverage-table {
  border-collapse: collapse;
  font-size: 0.82rem;
  margin-top: 0.4rem;
}
.coverage-table th,
.coverage-table td {
  padding: 0.2rem 0.7rem 0.2rem 0;
  text-align: left;
  white-space: nowrap;
}
.coverage-table th {
  font-weight: 500;
  opacity: 0.7;
}
/* Well under nominal is the finding, so it is marked rather than left to be
   spotted by comparing two columns of small numbers. */
.coverage-low {
  color: #c0392b;
  font-weight: 600;
}
.held-note {
  margin: 0.25rem 0;
  font-size: 0.8rem;
  color: var(--p-orange-400, #d97706);
}
.predictive-band {
  position: absolute;
  top: 0;
  bottom: 0;
  background: rgba(0, 0, 0, 0.08);
}
.predictive-interval {
  background: #2a78d6;
  opacity: 0.55;
}
.predictive-median {
  position: absolute;
  top: 50%;
  width: 7px;
  height: 7px;
  margin-left: -3.5px;
  margin-top: -3.5px;
  border-radius: 50%;
  background: #2a78d6;
}

</style>
