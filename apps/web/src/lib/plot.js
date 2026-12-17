import {
  expandShape,
  normaliseShape,
  SEPARATE_VS_PARAMS_TO_CHANGE,
  SEPARATE_VS_SUBEXP,
  subexpInput,
} from '@physiomelinks/protocol-kit'
import { fmtSigFigs } from './format'

// The separate_vs_* plot types and the input their charts are drawn against are
// protocol-kit's, so the editor and the plots read a document alike.
export { SEPARATE_VS_PARAMS_TO_CHANGE, SEPARATE_VS_SUBEXP, subexpInput }

/** A protocol_shapes entry over a sub-experiment as a {t, values} trace; null if it is not one. */
function shapeTrace(shape, duration, name) {
  if (shape == null) return null
  try {
    return expandShape(normaliseShape(shape, name), duration, name)
  } catch {
    return null
  }
}

export const PALETTE = [
  '#5b9bd5',
  '#ed7d31',
  '#70ad47',
  '#ffc000',
  '#a142f4',
  '#e84a5f',
]

/**
 * Colours for saved-run overlays (#126), deliberately disjoint from PALETTE.
 *
 * Saved runs used to take a PALETTE colour at an offset, which meant they
 * collided with whatever obs/calc reference lines the same cell had drawn —
 * a saved trace came out the same green as a `max` measurement, so the colour
 * stopped identifying anything. These hues appear nowhere in PALETTE, so a
 * colour on a plot answers "live trace or obs?" vs "saved run?" on its own.
 *
 * Grey leads: the first saved run is the common case, and a neutral reads as
 * "an earlier version of this" rather than as another measurement.
 */
export const SAVED_PALETTE = [
  '#7f7f7f', // grey
  '#e377c2', // pink
  '#8c564b', // brown
  '#17becf', // cyan
  '#414487', // dark indigo
]

const TIME_NAMES = new Set(['time', 't'])

function color(i) {
  return PALETTE[i % PALETTE.length]
}

/** A #rrggbb colour as rgba with opacity `a`. */
export function withAlpha(hex, a) {
  const n = parseInt(hex.slice(1), 16)
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`
}

/** Blend a #rrggbb colour toward white by t in [0, 1] (0 = base, 1 = white). */
export function lighten(hex, t) {
  const c = String(hex).replace('#', '')
  const n = parseInt(c, 16)
  const r = (n >> 16) & 0xff
  const g = (n >> 8) & 0xff
  const b = n & 0xff
  const mix = (x) => Math.round(x + (255 - x) * t)
  const h = (x) => mix(x).toString(16).padStart(2, '0')
  return `#${h(r)}${h(g)}${h(b)}`
}

/**
 * A distinct shade of `hex` for start `s` of `n` starts: start 0 is the base
 * colour, later starts progressively lighter (up to 60% toward white), so a
 * family of multi-start lines reads as one hue in graduated shades.
 */
export function shadeForStart(hex, s, n) {
  if (n <= 1) return hex
  return lighten(hex, (s / (n - 1)) * 0.6)
}

function toXY(time, values) {
  if (!time || !values) return []
  const n = Math.min(time.length, values.length)
  const out = new Array(n)
  for (let i = 0; i < n; i++) out[i] = { x: time[i], y: values[i] }
  return out
}

function minOf(a) {
  let m = Infinity
  for (const v of a) if (v < m) m = v
  return m
}
function maxOf(a) {
  let m = -Infinity
  for (const v of a) if (v > m) m = v
  return m
}

/** The model variable a data_item attaches to (operands minus the time axis). */
export function obsModelVar(item) {
  if (Array.isArray(item.operands) && item.operands.length) {
    const v = item.operands.find(
      (o) => !TIME_NAMES.has(String(o).split('/').pop()),
    )
    if (v) return v
  }
  return item.data_item_name
}

/**
 * The emulator's prediction for one data_item, or null.
 *
 * Since CA #466 the emulator records each feature under the data_item's own
 * `data_item_name` — unique by construction, and stable when a plotting label is
 * reworded — so the usual case is a direct lookup. The composed forms below are kept
 * for a bundle trained before that, when the key was `name (operation operand)`,
 * disambiguated by experiment only when a study repeated one.
 */
export function emulatorFeatureFor(features, item) {
  if (!features || !item) return null
  const itemName = item.data_item_name ?? ''
  const name = item.trace_name_for_plotting ?? ''
  const op = item.operation
  const operand = (item.operands ?? [])[0] ?? ''
  const candidates = [
    itemName,
    item.item_name_for_plotting,
    `${name} (${op} ${operand})`,
    `${name} (${operand})`,
    name,
  ]
  for (const key of candidates) {
    if (key && features[key] != null) return features[key]
  }
  // Disambiguated form: CA appends "[exp e, sub s]" only when a label repeats.
  const prefix = `${name} (${op} ${operand}) [`
  for (const key of Object.keys(features)) {
    if (key.startsWith(prefix)) return features[key]
  }
  return null
}

/**
 * The `plot_type` libcuflynx draws a data_item with (its obs_data parser's rule):
 * a missing key takes the data_type's default -- `horizontal` for a constant --
 * while a key set to `""`, `null` or `"none"` means "draw no marker" (null here).
 */
export function overlayPlotType(item) {
  if (item && 'plot_type' in item) {
    const pt = item.plot_type
    if (pt == null || ['', 'none', 'null'].includes(String(pt).toLowerCase())) return null
    return String(pt)
  }
  const dt = item?.data_type
  if (dt === 'constant' || dt === 'plot_dist') return 'horizontal'
  if (dt === 'series' || dt === 'frequency') return dt
  return null
}

/** A data_item that renders as a reference line (horizontal or vertical). */
export function isPlottableOverlay(item) {
  if (item.data_type === 'frequency') return false // frequency overlays: future work
  // A recorded trace: the measurement *is* a series, and `buildChartData` draws it as
  // points against the model's own line. It reaches a cell only through here, so
  // excluding it made that drawing code unreachable from the panel -- a study carrying
  // a trace (typically at weight 0, purely so it can be seen behind the simulation)
  // showed nothing at all.
  if (item.data_type === 'series') return true
  const pt = overlayPlotType(item)
  // 'horizontal', 'horizontal_from_min', ..., 'vertical' and the separate_vs_* types.
  return (typeof pt === 'string' && pt.startsWith('horizontal')) || pt === 'vertical' || SEPARATE_PLOT_TYPES.has(pt)
}

/**
 * Compute a data_item's feature (its `operation`) from a simulated trace, so the
 * calculated value can be compared against the experimental `value`.
 * Returns { value, at } where `at` is the time of a max/min (or null), or null
 * if the operation is unsupported.
 */
export function computeFeature(operation, time, values) {
  if (!values || !values.length) return null
  const n = values.length
  switch (operation) {
    case 'max': {
      let m = values[0]
      let idx = 0
      for (let i = 1; i < n; i++) if (values[i] > m) ((m = values[i]), (idx = i))
      return { value: m, at: time?.[idx] ?? null }
    }
    case 'min': {
      let m = values[0]
      let idx = 0
      for (let i = 1; i < n; i++) if (values[i] < m) ((m = values[i]), (idx = i))
      return { value: m, at: time?.[idx] ?? null }
    }
    case 'mean': {
      let s = 0
      for (const v of values) s += v
      return { value: s / n, at: null }
    }
    case 'max_minus_min':
      return { value: maxOf(values) - minOf(values), at: null }
    case 'first_peak_time': {
      for (let i = 1; i < n - 1; i++) {
        if (values[i] > values[i - 1] && values[i] >= values[i + 1]) {
          return { value: time?.[i] ?? null, at: time?.[i] ?? null }
        }
      }
      return null
    }
    default:
      return null
  }
}

/**
 * Variables worth plotting, derived from an obs_data response: every
 * prediction_item variable plus every model variable referenced by a plottable
 * (horizontal/vertical) data_item. Returns [{ qname, label }] de-duplicated;
 * a data_item's trace_name_for_plotting wins over a prediction_item's.
 */
export function derivePlotVariables(obsData) {
  if (!obsData) return []
  // Keyed by *label*, not by qname (#347). One trace can be named by more than
  // one qname -- CA's flat models connect an instance component to its module
  // component, so `aortic_root/u` and `aortic_root_module/u` are the same
  // variable under two spellings, and a study that uses both got two plots with
  // the same title, its features split arbitrarily between them. That is the
  // "labelled and extracted incorrectly" half of #347.
  //
  // `qname` stays the representative (the first seen) so every caller that reads
  // one still works; `qnames` carries the rest, for matching a data_item to the
  // plot it belongs on.
  const byLabel = new Map()
  // A qname is placed once, under the first label that claimed it -- the rule
  // this has always followed. Without it a variable named once with a label and
  // once without would land in two groups and be drawn twice, which is the
  // failure this whole function exists to avoid.
  const placed = new Map()
  const add = (qname, label) => {
    if (!qname || placed.has(qname)) return
    const key = label || qname
    let group = byLabel.get(key)
    if (!group) {
      group = { qname, label: key, qnames: [] }
      byLabel.set(key, group)
    }
    group.qnames.push(qname)
    placed.set(qname, group)
  }
  // A scored item's own label wins over a prediction item's on the same
  // variable; predictions still come first in the plot order.
  const plotted = (obsData.data_items ?? []).filter(isPlottableOverlay)
  const scoredLabel = new Map()
  for (const d of plotted) {
    const qname = obsModelVar(d)
    if (d.trace_name_for_plotting && !scoredLabel.has(qname)) scoredLabel.set(qname, d.trace_name_for_plotting)
  }
  for (const p of obsData.prediction_items ?? []) {
    const qname = Array.isArray(p.operands) ? p.operands[0] : undefined
    add(qname, scoredLabel.get(qname) ?? p.trace_name_for_plotting)
  }
  for (const d of plotted) add(obsModelVar(d), d.trace_name_for_plotting)
  return [...byLabel.values()]
}

/**
 * Build a time series for each controlled parameter (protocol_info
 * params_to_change) in an experiment. Numeric sub-values render as a step held
 * over each sub-experiment; a string sub-value names either a protocol_traces
 * point table or a protocol_shapes declaration, and is plotted as that
 * waveform, offset to the sub-experiment start.
 * Returns [{ qname, label, time, values }].
 */
export function controlledSeries(protocolInfo, expIdx, x0 = 0) {
  if (!protocolInfo) return []
  const ptc = protocolInfo.params_to_change ?? {}
  const traces = protocolInfo.protocol_traces ?? {}
  const shapes = protocolInfo.protocol_shapes ?? {}
  const durations = (protocolInfo.sim_times ?? [])[expIdx] ?? []

  const starts = []
  let acc = x0
  for (const d of durations) {
    starts.push(acc)
    acc += d
  }

  const out = []
  for (const qname of Object.keys(ptc)) {
    const matrix = ptc[qname]
    const subVals = Array.isArray(matrix) ? matrix[expIdx] : undefined
    if (!Array.isArray(subVals)) continue

    const time = []
    const values = []
    for (let k = 0; k < subVals.length; k++) {
      const start = starts[k] ?? 0
      const dur = durations[k] ?? 0
      const val = subVals[k]
      if (typeof val === 'string') {
        // A name resolves to a point table (protocol_traces) or to a declared
        // shape (protocol_shapes), which is expanded to the same thing here so
        // the plot draws either without caring which the file used.
        const tr = traces[val] ?? shapeTrace(shapes[val], dur, val)
        if (tr && Array.isArray(tr.t) && Array.isArray(tr.values)) {
          const m = Math.min(tr.t.length, tr.values.length)
          for (let i = 0; i < m; i++) {
            time.push(start + tr.t[i])
            values.push(tr.values[i])
          }
        }
      } else {
        // held constant over the sub-experiment -> a step
        time.push(start, start + dur)
        values.push(val, val)
      }
    }
    if (time.length) out.push({ qname, label: qname, time, values })
  }
  return out
}

// --- slide-35 trace plots (T-1065). The same rules as libcuflynx's static trace
// plots (param_id/plot_outputs.py, T-1070), so the app, the paper and the tutorial
// show one picture. Change them together.

/** A std at or above this is a placeholder (e.g. sigma 1e15): the target is not fitted. */
export const PLACEHOLDER_STD = 1e10

/** Whether `item`'s std is a placeholder: then no band and no measurement is drawn. */
export function isPlaceholderStd(item) {
  return Number(item?.std) >= PLACEHOLDER_STD
}

/** Whether `item` is fitted: not when its weight is 0 or its std a placeholder. */
export function isFitted(item) {
  return Number(item?.weight ?? 1) !== 0 && !isPlaceholderStd(item)
}

/** A target's source: its `data_reference` before ';', or ''. */
export function targetSource(item) {
  return String(item?.data_reference ?? '').split(';')[0].trim()
}

/** "<experiment label> against <sources>", the label alone when no target has a source. */
export function dataTitle(label, items) {
  const sources = [...new Set((items ?? []).map(targetSource).filter(Boolean))]
  return sources.length ? `${label} against ${sources.join('; ')}` : label
}

const varName = (qname) => String(qname).split('/').pop()
const unitOf = (units, qname) => {
  const u = (units?.[qname] ?? '').trim()
  return u && u !== 'dimensionless' ? ` ${u}` : ''
}
const valueText = (v) => (typeof v === 'string' ? v : fmtSigFigs(v, 3))

/** Experiment `expIdx`'s sub-experiment start times from `x0`, and its end. */
function subexpStarts(protocolInfo, expIdx, x0) {
  const durations = ((protocolInfo?.sim_times ?? [])[expIdx] ?? []).map(Number)
  const starts = []
  let acc = x0
  for (const d of durations) {
    starts.push(acc)
    acc += d
  }
  return { durations, starts, end: acc }
}

/** The params_to_change rows of experiment `expIdx`: `[[qname, values per sub-experiment]]`. */
function inputRows(protocolInfo, expIdx) {
  return Object.entries(protocolInfo?.params_to_change ?? {})
    .map(([qname, m]) => [qname, Array.isArray(m) ? m[expIdx] : undefined])
    .filter(([, v]) => Array.isArray(v) && v.length)
}

const varies = (values) => values.some((v) => v !== values[0])

/**
 * The label of sub-experiment `k`: `protocol_info.subexperiment_labels[expIdx][k]`
 * when given; else the inputs that vary over the experiment and are not 0 in `k`
 * ("<var> <value> <unit>", a named trace or shape as "<var>: <name>"), else "rest".
 */
export function phaseLabel(protocolInfo, expIdx, k, units = {}) {
  const given = (protocolInfo?.subexperiment_labels ?? [])[expIdx]?.[k]
  if (typeof given === 'string' && given.trim()) return given.trim()
  const parts = []
  for (const [qname, values] of inputRows(protocolInfo, expIdx)) {
    const v = values[k]
    if (!varies(values) || v === 0 || v == null) continue
    parts.push(typeof v === 'string' ? `${varName(qname)}: ${v}` : `${varName(qname)} ${valueText(v)}${unitOf(units, qname)}`)
  }
  return parts.length ? parts.join(', ') : 'rest'
}

/**
 * Experiment `expIdx`'s phases on a time axis starting at `x0`: one per
 * sub-experiment, neighbours with the same label merged, every other one shaded
 * from the first. `[{ lo, hi, label, shaded }]`; none for a single sub-experiment.
 */
export function phaseSpans(protocolInfo, expIdx, { units = {}, x0 = 0 } = {}) {
  const { durations, starts } = subexpStarts(protocolInfo, expIdx, x0)
  if (durations.length < 2 || !durations.every((d) => Number.isFinite(d) && d > 0)) return []
  const spans = []
  durations.forEach((d, k) => {
    const label = phaseLabel(protocolInfo, expIdx, k, units)
    const last = spans[spans.length - 1]
    if (last && last.label === label) last.hi = starts[k] + d
    else spans.push({ lo: starts[k], hi: starts[k] + d, label })
  })
  return spans.length < 2 ? [] : spans.map((s, i) => ({ ...s, shaded: i % 2 === 0 }))
}

/** Phase labels are drawn only on phases at least this fraction of the axis wide. */
export const PHASE_LABEL_MIN_FRAC = 0.08

/** Whether a phase `phasePx` wide on an axis `axisPx` wide shows a label `textPx` wide: when the phase is wide enough and the whole label fits. */
export function phaseLabelShown(phasePx, axisPx, textPx) {
  return phasePx >= PHASE_LABEL_MIN_FRAC * axisPx && textPx <= phasePx - 4
}

/**
 * One line naming experiment `expIdx`'s controlled inputs, those that change
 * first: "<var> a → b <unit> at t = x" for up to three values in turn, "<var>
 * N steps, min–max <unit>" beyond (N changes), "<var> v <unit>" when held, and
 * "<var>: a → b" for a named trace or shape.
 */
export function controlledSummary(protocolInfo, expIdx, { units = {}, x0 = 0 } = {}) {
  const { starts } = subexpStarts(protocolInfo, expIdx, x0)
  const rows = inputRows(protocolInfo, expIdx)
  const held = ([qname, values]) => {
    const unit = unitOf(units, qname)
    return typeof values[0] === 'string' ? `${varName(qname)}: ${values[0]}` : `${varName(qname)} ${valueText(values[0])}${unit}`
  }
  const changing = ([qname, values]) => {
    const name = varName(qname)
    const unit = unitOf(units, qname)
    if (values.some((v) => typeof v === 'string')) return `${name}: ${[...new Set(values.map(String))].join(' → ')}`
    const changes = values.map((v, k) => [v, starts[k] ?? x0]).filter(([v], k) => k === 0 || v !== values[k - 1])
    if (changes.length <= 3) {
      const times = changes.slice(1).map(([, t]) => fmtSigFigs(t, 3)).join(', ')
      return `${name} ${changes.map(([v]) => valueText(v)).join(' → ')}${unit} at t = ${times}`
    }
    const nums = values.filter((v) => typeof v === 'number')
    const range = nums.length ? `, ${valueText(Math.min(...nums))}–${valueText(Math.max(...nums))}${unit}` : ''
    return `${name} ${changes.length - 1} steps${range}`
  }
  const heldRows = rows.filter(([, v]) => !varies(v))
  const parts = rows.filter(([, v]) => varies(v)).map(changing)
  if (heldRows.length) parts.push(`held: ${heldRows.map(held).join(', ')}`)
  return parts.join('; ')
}

/**
 * Plot cells for user-added ("Add plot") outputs scoped to one experiment
 * group. Each entry of `extraPlots` is { id, groupKey, qname, xqname, label };
 * only those whose `groupKey` matches build a single-variable cell from this
 * group's own `outputs`/`time`.
 *
 * `xqname` (issue #124) makes the cell a phase-plane plot: the named variable's
 * series becomes the x axis instead of time (e.g. a PV loop). Unset (the
 * default) keeps the plain time-series cell.
 */
export function buildExtraPlotCells(extraPlots, groupKey, time, outputs, units) {
  return (extraPlots ?? [])
    .filter((p) => p.groupKey === groupKey)
    .map((p) => ({
      key: `extra:${p.id}`,
      title: p.label,
      varLabel: p.label,
      // The model variables this cell draws, so callers can look up per-variable
      // extras (saved-run overlays, #126) without parsing the label back.
      qname: p.qname,
      // The x variable of a phase-plane cell, so a saved run can be overlaid
      // against its own x rather than dropped (#150).
      xqname: p.xqname ?? null,
      yUnit: unitForVars(units, [p.qname]),
      removeId: p.id,
      simResult: {
        time,
        outputs: { [p.qname]: outputs?.[p.qname] ?? [] },
        ...(p.xqname ? { xValues: outputs?.[p.xqname] ?? [] } : {}),
      },
      // A phase-plane cell's x axis is a model variable, so it takes that
      // variable's unit (#125) rather than the caller's time unit.
      ...(p.xqname ? { xLabel: p.xqname, xUnit: unitForVars(units, [p.xqname]) } : {}),
      dataItems: [],
    }))
}

/**
 * The units to annotate a plot's y-axis with, given the model's qname -> units
 * map and the model variables drawn in that cell (#125).
 *
 * The first variable is the primary one. A cell showing several variables is
 * only annotated when they all share the same units — mixing (say) mM and kPa
 * under one axis label would be worse than no label at all. Returns '' when the
 * units are unknown, so the caller can fall back to an unlabelled axis.
 */
export function unitForVars(units, qnames) {
  const names = (qnames ?? []).filter(Boolean)
  if (!units || !names.length) return ''
  const first = units[names[0]] ?? ''
  if (!first) return ''
  for (const n of names.slice(1)) if ((units[n] ?? '') !== first) return ''
  return first
}

/**
 * Do these variables disagree about their units (#196)?
 *
 * `unitForVars` already refuses to label a mixed-unit axis, but silence is
 * indistinguishable from "the model declares no units" — and a plot that
 * overlays mmHg on mL with no annotation is a trap. This says which of the two
 * it is, so the plot can say so out loud. Variables whose unit is unknown or
 * `dimensionless` are ignored: they contradict nothing.
 */
export function hasMixedUnits(units, qnames) {
  if (!units) return false
  const seen = new Set()
  for (const q of qnames ?? []) {
    const u = units[q]
    if (u && u !== 'dimensionless') seen.add(u)
  }
  return seen.size > 1
}

/**
 * Overlay further model variables on an existing plot cell (issue #196).
 *
 * The cell keeps whatever it was built from — an obs-derived variable, the
 * combined manual run, a user-added "Add plot" cell — and simply gains series;
 * buildChartData already colours each output from PALETTE by position and the
 * HTML legend already names them, so overlaying costs nothing beyond the merge.
 *
 * `qnames` are appended in the order the user added them, after the cell's own
 * variables, because the *first* series is the one `varLabel` names and the one
 * a saved-run comparison reads as primary. A variable the cell already draws is
 * skipped rather than duplicated.
 *
 * One y axis, deliberately: the unit conversion (#125) and the shared-axis
 * alignment (#145) are both per-axis state, and a second axis would double
 * them while making "which axis is this line on?" a question the legend cannot
 * answer. Mixed units are flagged (`mixedUnits`) instead of forbidden — the
 * user can bring the two onto a common scale with the unit converter.
 */
export function withOverlayVars(cell, qnames, outputs, units) {
  const own = cell.simResult?.outputs ?? {}
  const added = (qnames ?? []).filter((q) => q && !(q in own))
  if (!added.length) return cell
  const merged = { ...own }
  for (const q of added) merged[q] = outputs?.[q] ?? []
  const all = Object.keys(merged)
  return {
    ...cell,
    simResult: { ...cell.simResult, outputs: merged },
    qnames: all,
    overlayVars: added,
    yUnit: unitForVars(units, all),
    mixedUnits: hasMixedUnits(units, all),
  }
}

/** The model's time units, looked up from whichever variable is named time/t. */
export function timeUnit(units) {
  if (!units) return ''
  for (const [qname, u] of Object.entries(units)) {
    // `dimensionless` is what a model that never declares a time unit reports
    // (a Myokit .mmt with a bare `time = 0 bind time`, for instance). It is not
    // a unit, so treat it as "unknown" and let the caller supply one rather than
    // labelling the axis with it.
    if (u && u !== 'dimensionless' && TIME_NAMES.has(String(qname).split('/').pop())) {
      return u
    }
  }
  return ''
}

/** data_items overlaying a given (experiment, variable) plot cell. */
export function overlayItemsFor(obsData, expIdx, qname) {
  if (!obsData) return []
  // Accepts the plot's whole set of qnames, not only its representative, so a
  // data_item naming the same variable by another spelling lands on the plot it
  // belongs to rather than on one of its own (#347). A bare string still works.
  const wanted = new Set(Array.isArray(qname) ? qname : [qname])
  return (obsData.data_items ?? []).filter(
    (d) =>
      isPlottableOverlay(d) &&
      (d.experiment_idx ?? 0) === expIdx &&
      wanted.has(obsModelVar(d)),
  )
}

/**
 * Attach each overlay item's backend-computed series_output (transformed) series,
 * so buildChartData plots the operation's result instead of the raw operand
 * (issue #111). `seriesByIndex` maps a global data_item index (as returned by the
 * simulate / protocol response `output_series`) to the transformed series; items
 * are matched by their position in `allItems`. Items with no transformed series
 * are returned unchanged.
 */
export function attachOutputSeries(items, seriesByIndex, allItems) {
  if (!seriesByIndex || !allItems) return items
  return items.map((it) => {
    const idx = allItems.indexOf(it)
    const s = idx >= 0 ? seriesByIndex[idx] : undefined
    return Array.isArray(s) && s.length ? { ...it, output_series: s } : it
  })
}

/**
 * Attach the backend's model value of each data_item -- the number the cost
 * actually scores -- as `model_value`, so the plot shows it rather than a value
 * recomputed here. The browser only knows a handful of CA's operations; a custom
 * one (a ratio of two observables, say) has no model value at all without this.
 *
 * `cost.items` is one row per data_item in `allItems` order, so items are matched
 * by their position in `allItems`, as in `attachOutputSeries`. A row count that
 * differs, or a row whose experiment/sub-experiment is not the item's, means the
 * cost is of some other obs_data: nothing is attached rather than mislabelled.
 */
export function attachModelValues(items, cost, allItems) {
  const rows = cost?.items
  if (!Array.isArray(rows) || !Array.isArray(allItems) || rows.length !== allItems.length) {
    return items
  }
  return items.map((it) => {
    const row = rows[allItems.indexOf(it)]
    if (!row) return it
    const sameItem =
      Number(row.experiment_idx ?? 0) === Number(it.experiment_idx ?? 0) &&
      Number(row.subexperiment_idx ?? 0) === Number(it.subexperiment_idx ?? 0)
    const v = row.model
    return sameItem && typeof v === 'number' && Number.isFinite(v) ? { ...it, model_value: v } : it
  })
}

/**
 * The model's value of an item's feature: the backend's (`model_value`), which
 * is what the cost scores and covers operations this file cannot compute, else
 * `computeFeature` over the window its operation reduces (#347) -- `window`, or
 * its sub-experiment of `subexpTimes` narrowed by any start_frac/end_frac.
 *
 * @returns {{value: number, at: number|null}|null}
 */
export function modelFeatureFor(item, { time = [], values = [], subexpTimes = [], window = null } = {}) {
  const model = modelValueOf(item)
  if (model != null) return { value: model, at: null }
  const { lo, hi } = window ?? constantLineRange(item, {
    xMin: time.length ? time[0] : 0,
    xMax: time.length ? time[time.length - 1] : 1,
    subexpTimes,
  })
  const windowed = sliceByTime(time, values, lo, hi)
  return computeFeature(item.operation, windowed.time, windowed.values)
}

/** An item's backend model value (`attachModelValues`), or null. */
function modelValueOf(item) {
  const v = item?.model_value
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

const SEPARATE_PLOT_TYPES = new Set([SEPARATE_VS_SUBEXP, SEPARATE_VS_PARAMS_TO_CHANGE])

/**
 * The input a separate chart of `plotType` (a group's, `offScaleGroups`) is drawn
 * against: `subexpInput`'s, unless the plot_type asks for the index.
 */
export function featureInput(plotType, paramsToChange, experiment = 0) {
  return plotType === SEPARATE_VS_SUBEXP ? null : subexpInput(paramsToChange, experiment)
}

/**
 * CA's built-in operations whose result is in the operand's own units, so it can
 * be read against the operand's trace. Only consulted when the item's or the
 * operand's unit is unknown: otherwise the units themselves decide.
 */
const SAME_SCALE_OPERATIONS = new Set([
  'max', 'min', 'mean', 'max_in_range', 'min_in_range', 'mean_in_range',
  'max_first_half', 'steady_state_avg', 'steady_state_min', 'max_minus_min',
  'max_minus_min_in_range', 'max_minus_mean_in_range', 'mean_in_range_minus_initial',
  'abs_diff_start_to_last_quarter', 'addition', 'subtraction', 'V_plateau',
  'mean_AP_threshold', 'calc_min_peak', 'min_between_first_two_spikes',
  'AHP_minus_steady_state_min',
])

/**
 * Whether a constant's unit differs from its operand's model unit (`units`,
 * qname -> unit): true or false, or null when either is unknown.
 */
export function unitDiffersFromOperand(item, units) {
  const own = String(item?.unit ?? '').trim()
  const operand = String(units?.[obsModelVar(item ?? {})] ?? '').trim()
  if (!own || !operand) return null
  return own !== operand
}

/**
 * Whether a data_item can be drawn over its operand's trace. A constant cannot
 * when its plot_type is a separate_vs_* one, or, with no plot_type, when its
 * unit differs from its operand's (`units`, qname -> unit); with either unit
 * unknown, when its operation is outside `SAME_SCALE_OPERATIONS`. Those get a
 * chart of their own (`buildFeatureChartData`). Series items are drawn as before.
 */
export function isSameScaleItem(item, units = null) {
  if (item?.data_type !== 'constant') return true
  if ('plot_type' in item) return !SEPARATE_PLOT_TYPES.has(overlayPlotType(item))
  const differs = unitDiffersFromOperand(item, units)
  if (differs != null) return !differs
  return !item.operation || SAME_SCALE_OPERATIONS.has(item.operation)
}

/**
 * The obs_data document with a separate plot_type written into each constant
 * data_item that has no plot_type and whose unit differs from its operand's:
 * `separate_vs_params_to_change` when its experiment has an input to be drawn
 * against (`subexpInput`), else `separate_vs_subexp`, each only when `plotTypes`
 * (the vocabulary offered) has it. So the editor's plot_type box shows what the
 * plots draw and a saved copy tells CA the same. Unchanged when nothing needs filling.
 */
export function fillSeparatePlotTypes(doc, units, plotTypes) {
  const items = doc?.data_items
  if (!Array.isArray(items)) return doc
  const offered = plotTypes ?? []
  const paramsToChange = doc.protocol_info?.params_to_change
  const typeFor = (d) => {
    if (d?.data_type !== 'constant' || 'plot_type' in d || unitDiffersFromOperand(d, units) !== true) return null
    const e = Number(d.experiment_idx ?? 0)
    if (offered.includes(SEPARATE_VS_PARAMS_TO_CHANGE) && subexpInput(paramsToChange, e)) {
      return SEPARATE_VS_PARAMS_TO_CHANGE
    }
    return offered.includes(SEPARATE_VS_SUBEXP) ? SEPARATE_VS_SUBEXP : null
  }
  const types = items.map(typeFor)
  if (!types.some(Boolean)) return doc
  return { ...doc, data_items: items.map((d, i) => (types[i] ? { ...d, plot_type: types[i] } : d)) }
}

/**
 * The constants of `items` that `isSameScaleItem` keeps off their operand's
 * trace, grouped one chart each: `[{ key, name, unit, plotType, items }]` in
 * first-appearance order. A group is named by `item_name_for_plotting`, else by
 * its trace (or first operand) and operation, so the same feature measured on
 * several sub-experiments shares one chart. `plotType` is the first separate_vs_*
 * plot_type its items name, else null (`featureInput` decides the axis).
 */
export function offScaleGroups(items, units = null) {
  const groups = new Map()
  for (const item of items ?? []) {
    if (isSameScaleItem(item, units) || !isPlottableOverlay(item)) continue
    const subject = item.trace_name_for_plotting ?? (item.operands ?? [])[0] ?? item.data_item_name ?? 'obs'
    const name = item.item_name_for_plotting || `${subject} (${item.operation})`
    if (!groups.has(name)) groups.set(name, { key: name, name, unit: item.unit ?? '', plotType: null, items: [] })
    const group = groups.get(name)
    const pt = 'plot_type' in item ? overlayPlotType(item) : null
    if (!group.plotType && SEPARATE_PLOT_TYPES.has(pt)) group.plotType = pt
    group.items.push(item)
  }
  return [...groups.values()]
}

/**
 * The x-range a constant data_item's reference line describes (#347).
 *
 * Two narrowings, in this order:
 *
 *  1. **The sub-experiment it was measured on.** An experiment's trace is its
 *     sub-experiments laid end to end, and `subexperiment_idx` says which one an
 *     item belongs to. A line drawn across the whole experiment claims the value
 *     describes segments the operation never looked at -- and with one item per
 *     sub-experiment they land on top of each other, which is how a max measured
 *     on the second one reads as though it were the first's.
 *  2. **The `[start_frac, end_frac]` slice within it.** An `*_in_range`
 *     operation reduces only part of its window, so the line spans only that
 *     part. Fractions are of the sub-experiment span, matching how the operation
 *     funcs resolve them (and CA's own `constant_line_times`).
 *
 * Degenerate input keeps the full axis rather than guessing: no protocol, an
 * index outside it, non-numeric durations, unusable fractions. Drawing too wide
 * is the old behaviour; drawing somewhere wrong would be worse.
 *
 * @param {object} item        the data_item
 * @param {object} bounds      `{ xMin, xMax, subexpTimes }` -- durations for this
 *                             cell's experiment, in order.
 * @returns {{lo: number, hi: number}}
 */
export function constantLineRange(item, { xMin, xMax, subexpTimes }) {
  let lo = xMin
  let hi = xMax

  const durations = Array.isArray(subexpTimes) ? subexpTimes.map(Number) : []
  const idx = Number(item?.subexperiment_idx ?? 0)
  if (
    durations.length > 1 &&
    Number.isInteger(idx) &&
    idx >= 0 &&
    idx < durations.length &&
    durations.every((d) => Number.isFinite(d) && d > 0)
  ) {
    const start = durations.slice(0, idx).reduce((a, b) => a + b, 0)
    lo = xMin + start
    hi = lo + durations[idx]
  }

  const kwargs = item?.operation_kwargs
  if (kwargs && typeof kwargs === 'object') {
    const startFrac = Number(kwargs.start_frac ?? 0)
    const endFrac = Number(kwargs.end_frac ?? 1)
    if (
      Number.isFinite(startFrac) &&
      Number.isFinite(endFrac) &&
      endFrac > startFrac &&
      // Anything outside [0, 1] is not a fraction of this window; leave it alone
      // rather than project the line off the end of the trace.
      startFrac >= 0 &&
      endFrac <= 1
    ) {
      const span = hi - lo
      lo += startFrac * span
      hi -= (1 - endFrac) * span
    }
  }

  return { lo, hi }
}

/**
 * The samples whose time falls in `[lo, hi]`, so a feature is computed over the
 * window the operation actually uses rather than the whole experiment (#347) --
 * which is what made a max measured on one sub-experiment report the other's.
 *
 * Time and values are sliced *together*, and that is not incidental:
 * `computeFeature` reports `at` as `time[i]` for the index it found in `values`,
 * so slicing one without the other would label a peak with another sample's
 * time.
 *
 * Returns both series unchanged when the window covers everything or the slice
 * would be empty: a feature computed from nothing is worse than one computed
 * from too much.
 */
export function sliceByTime(time, values, lo, hi) {
  if (!Array.isArray(time) || !Array.isArray(values) || time.length !== values.length) {
    return { time, values }
  }
  const t = []
  const v = []
  for (let i = 0; i < time.length; i += 1) {
    if (time[i] >= lo && time[i] <= hi) {
      t.push(time[i])
      v.push(values[i])
    }
  }
  return v.length ? { time: t, values: v } : { time, values }
}

/**
 * How many constants of one dataset, each on its own sub-experiment, are drawn as
 * points rather than as reference lines. A steady-state study measures one value
 * per sub-experiment (one per pO2, say): as lines that is two short segments and two
 * legend entries per measurement, which nobody can read past a handful.
 */
export const POINTS_FROM = 6

/** The dataset a data_item comes from: its citation (`data_reference` before ';'). */
function datasetOf(item, name) {
  const ref = String(item.data_reference ?? '').split(';')[0].trim()
  return ref || name
}

/**
 * Constants to draw as points, grouped by dataset and operation: `Map<key, items>`
 * of the groups with at least `POINTS_FROM` members. Only plain `horizontal`
 * constants on an experiment with several sub-experiments qualify: a point stands
 * at its sub-experiment's window, which a single-window experiment does not give.
 */
function pointGroups(dataItems, subexpTimes) {
  const groups = new Map()
  if (!(Array.isArray(subexpTimes) && subexpTimes.length > 1)) return groups
  for (const item of dataItems) {
    if (item.data_type !== 'constant' || overlayPlotType(item) !== 'horizontal') continue
    if (item.operation === 'max_minus_min') continue
    const name = item.trace_name_for_plotting ?? item.name_for_plotting ?? item.variable ?? 'obs'
    const key = `${datasetOf(item, name)}\u0000${item.operation ?? ''}`
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(item)
  }
  for (const [key, items] of groups) if (items.length < POINTS_FROM) groups.delete(key)
  return groups
}

function points({ label, op, role, kind, color: c, data, style }) {
  return {
    label: `${label} (${role}${op ? ' ' + op : ''})`,
    mathLabel: label,
    suffix: `${role}${op ? ' ' + op : ''}`,
    // filled = the measurement, ring = the model, cross = the emulator.
    legendStyle: style,
    kind,
    data,
    type: 'scatter',
    showLine: false,
    pointStyle: style === 'cross' ? 'crossRot' : 'circle',
    pointRadius: style === 'point' ? 3 : 4,
    borderColor: c,
    backgroundColor: style === 'point' ? c : 'transparent',
    borderWidth: 1.5,
  }
}

function refLine({ name, op, role, dashed, dotted, kind, color: c, data, note = '', band = false }) {
  return {
    label: `${name} (${role}${op ? ' ' + op : ''})`,
    mathLabel: name,
    suffix: `${role}${op ? ' ' + op : ''}${note ? ', ' + note : ''}`,
    // Three distinguishable styles for the three things a feature can be:
    // solid = the model, dashed = the measurement, dotted = the emulator;
    // a measurement drawn with its ±1 std band shows the band.
    legendStyle: band ? 'band' : dotted ? 'dot' : dashed ? 'dash' : 'line',
    kind,
    data,
    borderColor: c,
    borderDash: dotted ? [2, 3] : dashed ? [6, 4] : undefined,
    borderWidth: 1.5,
    pointRadius: 0,
  }
}

/**
 * Build Chart.js datasets from a simulation result and obs_data items.
 *
 * Simulation outputs render as solid lines. Each obs_data `data_item` overlays:
 *  - the experimental `value` as a dashed reference line,
 *  - the calculated feature (its `operation` applied to the sim trace) as a
 *    solid reference line in the same colour, so the two can be compared, and
 *  - when an emulator is in use, its prediction of the same feature as a dotted
 *    line in that colour (`emulatorFeatures`). Three lines in one colour is the
 *    whole point: ground truth, what the model says, and what the surrogate says
 *    it says — read together, while a parameter moves, they show whether the
 *    emulator is still telling the truth at this point in the space (CA #333).
 * `series` items render as a scatter overlay.
 *
 * Datasets carry `mathLabel` (LaTeX), `suffix` and `legendStyle` for the HTML
 * legend in PlotPanel.
 */
export function buildChartData(simResult, options = {}) {
  const time = simResult?.time ?? []
  const outputs = simResult?.outputs ?? {}
  // Phase-plane plots (issue #124): an explicit x series — another variable's
  // trace — replaces the time axis (e.g. a PV loop). Samples keep their time
  // ordering, which is what makes the loop close.
  const xSource = options.xSource ?? simResult?.xValues ?? null
  const xAxis = xSource ?? time
  const phasePlane = !!xSource
  // Obs overlays are reference lines spanning/crossing the *time* axis, so they
  // mean nothing against another variable's axis: drop them rather than draw
  // them in the wrong place. (Extra plots pass dataItems: [] anyway.)
  const dataItems = phasePlane ? [] : (options.dataItems ?? [])
  // { [feature label]: predicted value } from a trained emulator, keyed by the
  // emulator's own labels — matched here by label rather than by position,
  // because the emulator carries only the scalar (constant) features and the
  // obs_data may hold others in between.
  const emulatorFeatures = phasePlane ? null : (options.emulatorFeatures ?? null)
  const varLabel = options.varLabel ?? ''
  // Sub-experiment durations for the experiment this cell shows, in order, so a
  // constant's reference line can be confined to the one it was measured on
  // (#347). Absent (a data-only study, or an older caller) leaves the lines
  // spanning the full axis, which is what they did before.
  const subexpTimes = options.subexpTimes ?? []
  // Step series (e.g. controlled params_to_change inputs) must not be smoothed,
  // otherwise the bezier overshoots the risers. A phase-plane trace loops back
  // on itself, where the same smoothing overshoots the turns — so also 0.
  const tension = options.stepped || phasePlane ? 0 : 0.15
  const datasets = []

  // A data_item whose operation defines a series_output branch supplies a
  // transformed model series (e.g. 60/x) that replaces the raw operand as the
  // plotted waveform — matching CA's saved figures (issue #111).
  const overrideByVar = new Map()
  for (const item of dataItems) {
    if (Array.isArray(item.output_series) && item.output_series.length) {
      const v = obsModelVar(item)
      if (!overrideByVar.has(v)) overrideByVar.set(v, [])
      overrideByVar.get(v).push(item)
    }
  }

  let colorIdx = 0
  let yMin = Infinity
  let yMax = -Infinity
  const accumulate = (values) => {
    for (const v of values) {
      if (v < yMin) yMin = v
      if (v > yMax) yMax = v
    }
  }
  const pushLine = (labelName, mathName, values) => {
    accumulate(values)
    datasets.push({
      label: labelName,
      mathLabel: mathName,
      suffix: '',
      legendStyle: 'line',
      kind: 'simulation',
      data: toXY(xAxis, values),
      borderColor: color(colorIdx),
      backgroundColor: color(colorIdx),
      borderWidth: 1.5,
      pointRadius: 0,
      tension,
    })
    colorIdx += 1
  }
  // `varLabel` names the cell's *primary* variable — it doubles as the y-axis
  // label — so it can only stand in for the first trace. Once a user overlays
  // further variables on the same plot (#196) the rest must be named by their
  // own qname, or every line in the legend would read as the primary one.
  let first = true
  for (const qname of Object.keys(outputs)) {
    const nameFor = (fallback) => (first ? varLabel || fallback : fallback)
    const overrides = overrideByVar.get(qname)
    if (overrides && overrides.length) {
      // Plot the operation's transformed series instead of the raw operand.
      for (const item of overrides) {
        const name = item.trace_name_for_plotting ?? item.name_for_plotting ?? item.variable ?? qname
        pushLine(name, nameFor(name), item.output_series)
        first = false
      }
      continue
    }
    pushLine(qname, nameFor(qname), outputs[qname] ?? [])
    first = false
  }

  // Saved runs shown for comparison (issue #126). Each carries its own colour —
  // the same one its tick box and slider markers use — and its own time base,
  // since it was recorded from a different run whose sampling need not match.
  // Dashed and thinner so the live trace stays the one being read; a saved run
  // is a backdrop, not a peer.
  // On a phase-plane cell a saved run is plotted against *its own* x series, not
  // this run's: pairing one run's y with another's x would draw a curve neither
  // of them followed. A saved run that has no x series for this cell contributes
  // nothing rather than being pinned to the wrong axis.
  for (const saved of options.savedSeries ?? []) {
    const values = saved.values ?? []
    if (!values.length) continue
    const savedX = phasePlane ? (saved.xValues ?? []) : (saved.time ?? [])
    if (phasePlane && !savedX.length) continue
    accumulate(values)
    datasets.push({
      label: saved.prefix,
      mathLabel: saved.prefix,
      suffix: 'saved',
      legendStyle: 'dash',
      kind: 'saved',
      // Against its own x: a saved run's samples are its own, recorded from a
      // run whose sampling need not match this one's.
      data: toXY(savedX.length ? savedX : xAxis, values),
      borderColor: saved.color,
      backgroundColor: saved.color,
      borderWidth: 1,
      borderDash: [5, 3],
      pointRadius: 0,
      tension,
    })
  }

  const xMin = xAxis.length ? xAxis[0] : 0
  const xMax = xAxis.length ? xAxis[xAxis.length - 1] : 1
  if (!Number.isFinite(yMin)) {
    yMin = 0
    yMax = 1
  }

  // The model's value of an item's feature over the window its operation reduces
  // (#347): its sub-experiment, narrowed by any start_frac/end_frac.
  const windowOf = (item) => constantLineRange(item, { xMin, xMax, subexpTimes })
  const featureOf = (item, lo, hi) =>
    modelFeatureFor(item, {
      time,
      values: outputs[obsModelVar(item)] ?? Object.values(outputs)[0] ?? [],
      window: { lo, hi },
    })

  const grouped = pointGroups(dataItems, subexpTimes)
  const inGroup = new Set([...grouped.values()].flat())

  for (const item of dataItems) {
    if (inGroup.has(item)) continue
    const c = color(colorIdx)
    colorIdx += 1
    const name = item.trace_name_for_plotting ?? item.name_for_plotting ?? item.variable ?? item.data_item_name ?? 'obs'
    const op = item.operation

    if (item.data_type === 'series') {
      const dt = item.obs_dt ?? 1
      const values = item.value ?? item.values ?? []
      // a recorded series starts where its sub-experiment does, as CA compares it (#376)
      const { lo: start } = constantLineRange({ subexperiment_idx: item.subexperiment_idx },
        { xMin, xMax, subexpTimes })
      datasets.push({
        label: name,
        mathLabel: name,
        suffix: 'obs',
        legendStyle: 'point',
        kind: 'obs-series',
        data: values.map((y, i) => ({ x: start + i * dt, y })),
        type: 'scatter',
        showLine: false,
        pointRadius: 3,
        borderColor: c,
        backgroundColor: c,
      })
      continue
    }

    const fullSeries = outputs[obsModelVar(item)] ?? Object.values(outputs)[0] ?? []
    // Both the value and the line drawn for it come from this window, so they
    // cannot disagree; a time-of-peak item is searched for in it too, as CA does (#376).
    const { lo: lineLo, hi: lineHi } = windowOf(item)
    const windowed = sliceByTime(time, fullSeries, lineLo, lineHi)
    const series = windowed.values
    const model = modelValueOf(item)
    const feature = model != null ? { value: model, at: null } : computeFeature(op, windowed.time, series)
    // A placeholder std (sigma 1e15) marks a value nobody measured: no band, no line.
    const measured = !isPlaceholderStd(item)
    const note = [targetSource(item), isFitted(item) ? 'fitted' : 'not fitted']
      .filter(Boolean)
      .join(', ')

    if (overlayPlotType(item) === 'vertical') {
      const vline = (x) => [
        { x, y: yMin },
        { x, y: yMax },
      ]
      if (measured) {
        datasets.push(
          refLine({ name, op, role: 'obs', dashed: true, kind: 'obs-vertical', color: c, data: vline(item.value), note }),
        )
      }
      if (feature) {
        datasets.push(
          refLine({ name, op, role: 'calc', dashed: false, kind: 'calc-vertical', color: c, data: vline(feature.value) }),
        )
      }
    } else {
      // horizontal family (incl. horizontal_from_min). Spans the window the
      // operation reduced, not the whole axis (#347).
      const hline = (y) => [
        { x: lineLo, y },
        { x: lineHi, y },
      ]
      let expY = item.value
      let calcY = feature ? feature.value : null
      if (op === 'max_minus_min') {
        const base = series.length ? minOf(series) : 0
        expY = base + item.value
        calcY = feature ? base + feature.value : null
      }
      const std = Number(item.std)
      const band = measured && Number.isFinite(std) && std > 0
      if (band) {
        // ±1 std over the target's window: a lower edge, then the upper filled down to it.
        const edge = (y, fill) => ({
          label: '',
          kind: 'obs-band',
          decoration: true,
          data: hline(y),
          borderWidth: 0,
          borderColor: 'transparent',
          backgroundColor: withAlpha(c, isFitted(item) ? 0.2 : 0.08),
          pointRadius: 0,
          ...(fill ? { fill: '-1' } : {}),
        })
        datasets.push(edge(expY - std, false), edge(expY + std, true))
      }
      if (measured) {
        datasets.push(
          refLine({ name, op, role: 'obs', dashed: true, kind: 'obs-constant', color: c, data: hline(expY), note, band }),
        )
      }
      if (calcY != null) {
        datasets.push(
          refLine({ name, op, role: 'calc', dashed: false, kind: 'calc-constant', color: c, data: hline(calcY) }),
        )
      }
      const emuValue = emulatorFeatureFor(emulatorFeatures, item)
      if (emuValue != null) {
        // Same base shift as the calc line for max_minus_min, so the emulator's
        // value is read against the same zero as the model's rather than
        // floating somewhere the eye cannot compare it.
        const emuY = op === 'max_minus_min' && series.length ? minOf(series) + emuValue : emuValue
        datasets.push(
          refLine({ name, op, role: 'emu', dotted: true, kind: 'emu-constant', color: c, data: hline(emuY) }),
        )
      }
    }
  }

  // One colour per dataset; each point stands at the middle of its item's window,
  // carrying the item's name (and the measurement its std) for the tooltip.
  for (const items of grouped.values()) {
    const c = color(colorIdx)
    colorIdx += 1
    const first = items[0]
    const name = first.trace_name_for_plotting ?? first.name_for_plotting ?? first.variable ?? 'obs'
    const label = datasetOf(first, name)
    const op = first.operation
    const obs = []
    const calc = []
    const emu = []
    for (const item of items) {
      const { lo, hi } = windowOf(item)
      const x = (lo + hi) / 2
      const id = item.data_item_name ?? label
      if (Number.isFinite(Number(item.value))) {
        const std = Number(item.std)
        obs.push({ x, y: Number(item.value), name: id, ...(Number.isFinite(std) ? { std } : {}) })
      }
      const feature = featureOf(item, lo, hi)
      if (feature) calc.push({ x, y: feature.value, name: id })
      const emuValue = emulatorFeatureFor(emulatorFeatures, item)
      if (emuValue != null) emu.push({ x, y: emuValue, name: id })
    }
    datasets.push(points({ label, op, role: 'obs', kind: 'obs-points', color: c, data: obs, style: 'point' }))
    if (calc.length) {
      datasets.push(points({ label, op, role: 'calc', kind: 'calc-points', color: c, data: calc, style: 'ring' }))
    }
    if (emu.length) {
      datasets.push(points({ label, op, role: 'emu', kind: 'emu-points', color: c, data: emu, style: 'cross' }))
    }
  }

  return { datasets }
}

// Half the width of an error bar's caps, in steps between neighbouring x values.
const ERROR_CAP = 0.08

/**
 * Chart.js datasets for off-scale features (`offScaleGroups`): one point per item
 * against its sub-experiment index, or against `input`'s value in that
 * sub-experiment (`featureInput`), the measurement filled with its std as an
 * error bar, and the model's value (`model_value`) as a ring on it. Same shape as
 * `buildChartData`, plus `xTicks` (a tick on each sub-experiment's x), `xRange`
 * (half the closest spacing beyond the outer ticks) and `yRange` (obs +- std and
 * the model, which Chart.js would not cover on its own: it scales to the points,
 * not to their std).
 *
 * Items that all carry a numeric `input_x` (a group measured across experiments,
 * `groupedItemCells`) are plotted at it instead, a tick on each.
 */
export function buildFeatureChartData(items, { input = null } = {}) {
  const obs = []
  const calc = []
  const bars = []
  let yMin = Infinity
  let yMax = -Infinity
  const byItem = !!items?.length && items.every((item) => Number.isFinite(item.input_x))
  const xOf = (s) => (input ? Number(input.values[s]) : s)
  const xTicks = byItem
    ? [...new Set(items.map((item) => item.input_x))].sort((a, b) => a - b)
    : input
      ? [...new Set(input.values.map(Number))].sort((a, b) => a - b)
      : [...Array(Math.max(0, ...(items ?? []).map((d) => Number(d.subexperiment_idx ?? 0))) + 1).keys()]
  const gaps = xTicks.slice(1).map((x, i) => x - xTicks[i])
  const spacing = gaps.length ? Math.min(...gaps) : 1
  const cover = (...ys) => {
    for (const y of ys) {
      if (y < yMin) yMin = y
      if (y > yMax) yMax = y
    }
  }
  const gap = () => ({ x: NaN, y: NaN })
  for (const item of items ?? []) {
    const x = byItem ? item.input_x : xOf(Number(item.subexperiment_idx ?? 0))
    if (!Number.isFinite(x)) continue
    const name = item.data_item_name ?? item.item_name_for_plotting ?? 'obs'
    const value = Number(item.value)
    if (Number.isFinite(value)) {
      const std = Math.abs(Number(item.std))
      if (Number.isFinite(std)) {
        obs.push({ x, y: value, name, std })
        // The bar and its two caps, as segments a NaN apart (Chart.js breaks a line there).
        const [lo, hi] = [value - std, value + std]
        const cap = ERROR_CAP * spacing
        bars.push(
          { x, y: lo }, { x, y: hi }, gap(),
          { x: x - cap, y: lo }, { x: x + cap, y: lo }, gap(),
          { x: x - cap, y: hi }, { x: x + cap, y: hi }, gap(),
        )
        cover(lo, hi)
      } else {
        obs.push({ x, y: value, name })
        cover(value)
      }
    }
    const model = modelValueOf(item)
    if (model != null) {
      calc.push({ x, y: model, name })
      cover(model)
    }
  }
  const first = items?.[0] ?? {}
  const label = first.item_name_for_plotting ?? first.trace_name_for_plotting ?? first.data_item_name ?? 'obs'
  const op = first.item_name_for_plotting ? '' : first.operation
  const c = color(0)
  const datasets = [points({ label, op, role: 'obs', kind: 'obs-points', color: c, data: obs, style: 'point' })]
  if (bars.length) {
    datasets.push({
      label: `${label} (obs std)`,
      kind: 'obs-error-bars',
      // Part of the measurement's marker: no legend row and no tooltip of its own.
      decoration: true,
      data: bars,
      type: 'line',
      showLine: true,
      spanGaps: false,
      pointRadius: 0,
      pointHitRadius: 0,
      borderColor: c,
      borderWidth: 1.5,
    })
  }
  if (calc.length) {
    datasets.push(points({ label, op, role: 'calc', kind: 'calc-points', color: c, data: calc, style: 'ring' }))
  }
  let yRange = null
  if (Number.isFinite(yMin)) {
    // A little headroom, so a point on the bound is not drawn on the frame.
    const pad = (yMax - yMin) * 0.05 || Math.abs(yMax) * 0.05 || 1
    yRange = { min: yMin - pad, max: yMax + pad }
  }
  const xRange = { min: xTicks[0] - spacing / 2, max: xTicks[xTicks.length - 1] + spacing / 2 }
  return { datasets, xRange, xTicks, yRange }
}

/**
 * Axis ticks on 1/2/5 x 10^n — the steps a reader converts without arithmetic.
 *
 * Returns values in data units; the caller scales them. `count` is a target,
 * not a promise: the nice step wins, so the result is usually count ± 1.
 */
export function niceTicks(lo, hi, count = 4) {
  const raw = (hi - lo) / count
  if (!(raw > 0) || !Number.isFinite(raw)) return [lo]
  const mag = 10 ** Math.floor(Math.log10(raw))
  const norm = raw / mag
  const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag
  const ticks = []
  // The slack keeps a tick landing exactly on `hi` from being lost to the drift
  // in the accumulating sum.
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) {
    // -0 prints as "-0"; it is the same tick as 0.
    ticks.push(v === 0 ? 0 : v)
  }
  return ticks
}

/** Tick text: short enough for an axis, without lying about the magnitude. */
export function fmtTick(v) {
  if (v === 0) return '0'
  const a = Math.abs(v)
  if (a >= 1e5 || a < 1e-3) return v.toExponential(0)
  return String(Number(v.toPrecision(3)))
}
