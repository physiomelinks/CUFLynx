<script setup>
/**
 * The workflow as a chart: the model on the left, one box per step in columns by what it
 * takes from (so every arrow points right), elbow arrows for result_from, start_from,
 * fixed_from, ..., and the target the calibrated values are merged into on the right. Each
 * box is coloured by what set its values, as CA's provenance diagram is: calibrated (an
 * optimiser fitted it), set by hand, an analysis, a surrogate.
 *
 * Click a box to change that step's settings in its panel; double-click it to inspect it;
 * drag it to move it (to another row, or further right: never left of what it takes from,
 * so every arrow still points right); drag from the handle on its right edge onto another
 * box to draw an arrow (`connect`), and double-click an arrow to change what it passes
 * (`edit-edge`); the bin deletes it. New steps not yet run (`drafts`) are dashed boxes,
 * and arrows to or from them dashed until a run makes them steps. The step the next run
 * changes or makes is outlined, and the steps a delete would take with it (`doomed`) are
 * marked until it is confirmed or cancelled.
 */
import { computed, ref, watch } from 'vue'
import { SOURCE_WORDS, cellmlFile, externalFile, modelLabel } from '../stores/useWorkflow'
import { figureFunction } from '../lib/workflowFigures'

import { figureInputs, figureReads, layoutSteps, modelShort, referencesOf, stepsAfterTarget } from '../lib/workflowTarget'
import { routeEdges } from '../lib/workflowRoutes'

const props = defineProps({
  // The workflow file's steps ({id, kind, result_from, settings, ...}), in order.
  steps: { type: Array, default: () => [] },
  // The tabs' words for each step (workflowTabs): id -> {detail, calibrates, ...}.
  details: { type: Object, default: () => ({}) },
  // id -> 'done' | 'stale' | 'not_run' | 'queued' | 'running' | 'failed' | 'cancelled'
  states: { type: Object, default: () => ({}) },
  // CA's status of each step ({best_cost, duration_s, ...}), by id.
  results: { type: Object, default: () => ({}) },
  // The workflow's target model (the file's `target`), for the model and target boxes.
  target: { type: Object, default: null },
  // The workflow's external figures (`external_figures`: {id, from, command, reads, writes}).
  figures: { type: Array, default: () => [] },
  // The step the next run changes, or null.
  editing: { type: String, default: null },
  // The arrow whose detail is open ({source, target, key}), lit until it closes.
  active: { type: Object, default: null },
  // Where the model's values come from, as CA's provenance graph boxes them
  // (describe's value_origins): {boxes: [{id, title, mark, values, to}], model_counts}.
  origins: { type: Object, default: null },
  // Steps a delete would take with it, waiting for a confirmation.
  doomed: { type: Array, default: () => [] },
  // The chart as arranged (describe's layout): {positions: {id: {col, row}}, drafts: [{id}],
  // links: [{source, target, key, options}] (arrows with a new step at an end)}.
  layout: { type: Object, default: null },
  busy: { type: Boolean, default: false },
  // What the open workflow is (its file's path): the columns folded are remembered under it,
  // in this browser. None: not remembered.
  storageKey: { type: String, default: null },
})
const emit = defineEmits(['select', 'inspect', 'delete', 'place', 'place-many', 'add-draft',
  'connect', 'edit-edge', 'select-draft', 'delete-draft', 'setup-sweep', 'open-target', 'edge',
  'figure', 'origin', 'refused', 'notice'])

const W = 250
const H = 78
const COL_GAP = 96
const ROW_GAP = 16
const PAD = 8
// room above and below the boxes for the corridors of arrows that skip columns
const PAD_Y = 28
// the header row above the columns (what each column is), above the arrows' top corridor
const HEAD_H = 24

// An arrow's label: short, as it sits in the gap between two columns (the full words are in
// its tooltip and the step's detail).
const KEY_WORDS = { result_from: 'at fit', start_from: 'start', fixed_from: 'fixed',
  priors_from: 'prior', scale_from: 'scale', emulator_from: 'emulator', emulator_dir: 'emulator',
  sensitivity_from: 'ranks', params_for_id_from: 'params', on_target: 'merged', reads: 'reads',
  given: 'given', combine_from: 'combined' }
// the keys an arrow drawn on the chart can be, so the ones that can be changed there
const DRAWN = ['fixed_from', 'priors_from', 'start_from', 'result_from', 'emulator_from',
  'sensitivity_from', 'params_for_id_from', 'combine_from']
const LONG_WORDS = { ...SOURCE_WORDS, start_from: 'starts at', fixed_from: 'fixed from',
  priors_from: 'priors from', scale_from: 'scales', emulator_dir: 'on the emulator of',
  combine_from: 'combined into' }

/** A reduction chosen by hand (CA's manual method): its parameters are named, not ranked. */
function byHand(step) {
  return kindOf(step) === 'reduction'
    && step.settings?.param_reduction_options?.method === 'manual'
}

function kindOf(step) {
  if (step?.draft) return 'draft'
  return step?.kind ?? 'calibration'
}

/** What set a box's values, for its colour and tag: as CA's provenance names them. */
function classOf(step) {
  const kind = kindOf(step)
  if (kind === 'calibration' || kind === 'combine') return 'cal'
  if (kind === 'set') return 'hand'
  if (byHand(step)) return 'chosen'
  if (kind === 'emulation') return 'surrogate'
  if (['sweep', 'simulate', 'figure'].includes(kind)) return 'sim'
  if (kind === 'draft') return 'draft'
  return 'analysis'
}

function method(step) {
  const s = step.settings ?? {}
  const kind = kindOf(step)
  if (kind === 'calibration') return s.param_id_method ?? ''
  if (kind === 'sensitivity') return s.sa_options?.method ?? ''
  if (kind === 'uq') return s.UQ_options?.method ?? ''
  if (kind === 'identifiability') return s.ia_options?.method ?? ''
  if (kind === 'emulation') {
    const models = s.emulator_settings?.models
    return Array.isArray(models) ? models.join(', ') : (models ?? '')
  }
  if (kind === 'reduction') return s.param_reduction_options?.method ?? step.reduction?.method ?? ''
  if (kind === 'combine') return COMBINE_WORDS[step.combine?.method ?? 'best_fit'] ?? step.combine?.method
  if (kind === 'figure') return figureFunction(step)
  return ''
}

// a combine step's method (CA's combine.method), as its box says it
const COMBINE_WORDS = { best_fit: 'lowest cost', mean: 'mean' }

const TAGS = { calibration: 'calibrated', set: 'set by hand', sensitivity: 'sensitivity',
  uq: 'uq', identifiability: 'identifiability', emulation: 'surrogate', reduction: 'reduction',
  sweep: 'sweep', simulate: 'simulation', figure: 'figures', combine: 'chosen by cost' }

/** How many points CA's sweep_range gives (`[min, max]` and `{min, max}` default to 5). */
function rangePoints(r) {
  if (Array.isArray(r)) return 5
  if (r?.values || r?.factors) return (r.values ?? []).length + (r.factors ?? []).length
  return r?.points ?? 5
}

/** A sweep's runs: every combination (grid), or each parameter's points in turn. */
function sweepRuns(sweep) {
  const counts = Object.values(sweep?.parameters ?? {}).map(rangePoints)
  if (!counts.length) return 1
  return sweep.design === 'one_at_a_time' ? counts.reduce((a, b) => a + b, 0)
    : counts.reduce((a, b) => a * b, 1)
}
const STATE_WORDS = { stale: 'stale', not_run: 'not run', queued: 'queued', running: 'running',
  failed: 'failed', cancelled: 'cancelled' }

function tag(step) {
  const kind = kindOf(step)
  const n = (props.details[step.id]?.calibrates ?? []).length
  if (byHand(step)) {
    const n = (step.settings.param_reduction_options.parameters ?? []).length
    return `chosen by hand · ${n} parameter${n === 1 ? '' : 's'}`
  }
  const parts = [TAGS[kind] ?? kind]
  if (kind === 'set') parts.push(step.point ? 'point only' : `${(step.set ?? []).length} values`)
  else if (kind === 'sweep') {
    const runs = sweepRuns(step.sweep)
    parts.push(`${runs} run${runs === 1 ? '' : 's'}`)
  } else if (kind === 'figure' && props.results[step.id]?.figures) {
    const files = props.results[step.id].figures.length
    parts.push(`${files} file${files === 1 ? '' : 's'}`)
  } else if (n) parts.push(`${n} parameter${n === 1 ? '' : 's'}`)
  const m = method(step)
  if (m && kind !== 'calibration') parts.push(m)
  return parts.join(' · ')
}

/** A box's second line: its model when it is not the workflow's own, its method, its data. */
function line2(step) {
  const kind = kindOf(step)
  if (kind === 'set') {
    return (step.set ?? []).map((e) => `${e.parameter?.split('/').pop()} = ${e.value}`).join(', ')
  }
  if (byHand(step)) {
    return (step.settings.param_reduction_options.parameters ?? []).map((p) => p.split('/').pop()).join(', ')
  }
  if (kind === 'sweep' && Object.keys(step.sweep?.parameters ?? {}).length) {
    return `varies ${Object.keys(step.sweep.parameters).map((p) => p.split('/').pop()).join(', ')}`
  }
  if (kind === 'figure') {
    return Object.entries(figureInputs(step)).map(([name, s]) => `${name} ← ${s.step}`).join(', ')
  }
  if (kind === 'combine') {
    const chosen = props.results[step.id]?.chosen_from
    return chosen ? `chose ${chosen}` : `from ${(step.combine_from ?? []).join(', ')}`
  }
  const model = props.details[step.id]?.detail
  const own = !step.model || model === modelName.value
  const m = kind === 'calibration' ? method(step) : ''
  const obs = typeof step.obs_data === 'string' ? fileName(step.obs_data).replace(/\.json$/, '') : ''
  return [own ? '' : model, m, obs].filter(Boolean).join(' · ')
}

function cost(step) {
  const c = props.results[step.id]?.best_cost
  return typeof c === 'number' ? `cost ${c.toPrecision(3)}` : ''
}

function time(step) {
  const s = props.results[step.id]?.duration_s
  if (typeof s !== 'number') return ''
  return s >= 90 ? `${(s / 60).toPrecision(2)} min` : `${s.toPrecision(2)} s`
}

function fileName(path) {
  return typeof path === 'string' ? path.split(/[\\/]/).pop() : ''
}

/** What a box is fitted to or run with, for its tooltip. */
function data(step) {
  const out = [`${step.id} (${kindOf(step)})`]
  if (step.obs_data) out.push(`obs_data: ${typeof step.obs_data === 'string' ? fileName(step.obs_data) : 'inline'}`)
  if (step.params_for_id) out.push(`params_for_id: ${typeof step.params_for_id === 'string' ? fileName(step.params_for_id) : 'inline'}`)
  if (step.description) out.push(step.description)
  out.push('Click: change its settings. Double-click: inspect it. Drag onto another step: move it there.')
  return out.join('\n')
}

// -- layout ----------------------------------------------------------------------------
// Columns, left to right: the model; the steps merged into the target and what they take
// from, by what they take from (layoutSteps); the target the calibrated values merge into;
// the sweeps, simulations and figure steps (stepsAfterTarget); the external figures, each
// after what it reads.
const positions = computed(() => props.layout?.positions ?? {})
const pendingLinks = computed(() => props.layout?.links ?? [])
const drafts = computed(() => (props.layout?.drafts ?? []).map((d) =>
  ({ id: d.id, draft: true, ...(d.on_target ? { on_target: true } : {}),
     ...(d.model ? { draftModel: d.model } : {}), ...(d.action ? { action: d.action } : {}) })))

/** A new step's second line and tag, by what it came from: a model box, an action box,
 * after the target, or a plain new step. */
function draftWords(step) {
  if (step.action === 'figure') return ['Draw figures: click to choose them', 'not set up · figure']
  if (step.action === 'simulate') return ['Simulate: click, then give its obs_data', 'not set up · runs on the merged target']
  if (step.action === 'sweep') return ['Sweep: click to choose what varies', 'not set up · runs on the merged target']
  if (step.on_target) return ['Simulation: click, then give its obs_data', 'not set up · runs on the merged target']
  if (step.draftModel) return [modelShort(step.draftModel), 'model box · click: choose what it does']
  if (step.action === 'set') return ['Set values by hand: click to give them', 'not set up · set by hand']
  if (step.action === 'combine') return ['Choose a parameter set by cost', 'not set up · draw calibrations to it']
  return ['New step: run a panel to make it', 'not run · its kind is what you run']
}
// the steps right of the target: run on it, or run after a fit and not merged (stepsAfterTarget)
const afterTarget = computed(() => stepsAfterTarget([...props.steps, ...drafts.value], pendingLinks.value))
const onTarget = computed(() => [...props.steps, ...drafts.value].filter((s) => afterTarget.value.has(s.id)))
const mainSteps = computed(() => [...props.steps, ...drafts.value].filter((s) => !afterTarget.value.has(s.id)))
const placed = computed(() => layoutSteps(mainSteps.value, positions.value, pendingLinks.value))
const hasModel = computed(() => props.steps.length > 0)
// CA ends the given-values edges at the model source (CA #692): those boxes then stand in a
// column of their own before the model's, and the steps one column further on
const originsToModel = computed(() =>
  (props.origins?.boxes ?? []).some((b) => (b.to ?? []).includes('model')))
const colOffset = computed(() => (hasModel.value ? (originsToModel.value ? 2 : 1) : 0))
const stepCols = computed(() => Math.max(0, ...Object.values(placed.value).map((p) => p.col + 1)))
// the calibrated, combined and hand-set values that are merged into the target
const merged = computed(() =>
  mainSteps.value.filter((s) => ['calibration', 'combine'].includes(kindOf(s))
    || (kindOf(s) === 'set' && !s.point)),
)
/**
 * Whether every value step `s` gives the target reaches it through later steps, which then
 * carry it on: a step merged into the target that fixes s's values (all of them, or the
 * parameters it names) or refits them from s's prior. Then s needs no arrow of its own to the
 * target (kir -> whole_cell -> target); it keeps one only for values no later step carries.
 */
function carriedOn(s) {
  const mine = (props.details[s.id]?.calibrates ?? []).map((c) => c.model_name).filter(Boolean)
  const carried = new Set()
  let all = false
  for (const d of merged.value) {
    if (d.id === s.id) continue
    // a combine step's values replace its inputs' in the target
    if ((d.combine_from ?? []).includes(s.id)) return true
    for (const e of [...(d.fixed_from ?? []), ...(d.priors_from ?? [])]) {
      const from = typeof e === 'string' ? e : (e?.step ?? e?.from_step)
      if (from !== s.id) continue
      if (typeof e === 'string' || !Array.isArray(e.parameters)) all = true
      else e.parameters.forEach((p) => carried.add(p))
    }
  }
  return all || (mine.length > 0 && mine.every((p) => carried.has(p)))
}

const figureSources = computed(() =>
  Object.fromEntries(props.figures.map((f) => [f.id, figureReads(f, props.steps, props.figures)])),
)
const hasTarget = computed(
  () => merged.value.length > 0 || onTarget.value.length > 0 || props.figures.length > 0,
)
const targetCol = computed(() => stepCols.value + colOffset.value)

/** Every box's column and row: `{id: {col, row, kind}}` (`model`, a step id, `target`, or
 * `figure:<id>`). A column holds its boxes in that order. */
const cells = computed(() => {
  const col = {}
  const boxesOf = props.origins?.boxes ?? []
  if (hasModel.value) {
    for (const o of boxesOf.filter((b) => b.mark === 'set_by_hand')) col[`origin:${o.id}`] = { col: 0, kind: 'origin' }
    // values given to the model source (CA #692) come into its box from a column of their own
    col.model = { col: originsToModel.value ? 1 : 0, kind: 'model' }
    for (const o of boxesOf.filter((b) => b.mark !== 'set_by_hand')) col[`origin:${o.id}`] = { col: 0, kind: 'origin' }
  }
  // in each column in the order laid out (where a box was moved to, else the file's)
  const ordered = [...mainSteps.value].sort((a, b) => placed.value[a.id].row - placed.value[b.id].row)
  for (const s of ordered) col[s.id] = { col: placed.value[s.id].col + colOffset.value, kind: 'step' }
  if (hasTarget.value) col.target = { col: targetCol.value, kind: 'target' }
  // right of the target: one column right of the furthest box a step takes from
  const sourcesOf = (s) => [...(s.draft ? [] : referencesOf(s, props.steps).map(([, id]) => id)),
    ...pendingLinks.value.filter((l) => l.target === s.id).map((l) => l.source)]
  for (let pass = 0; pass <= onTarget.value.length; pass += 1) {
    for (const s of onTarget.value) {
      const after = sourcesOf(s).map((id) => col[id]?.col ?? targetCol.value)
      col[s.id] = { col: Math.max(targetCol.value, ...after) + 1, kind: 'step' }
    }
  }
  // a figure is one column right of the furthest thing it reads
  const figCol = {}
  for (let pass = 0; pass <= props.figures.length; pass += 1) {
    for (const f of props.figures) {
      const after = figureSources.value[f.id].map(({ from }) =>
        from.startsWith('figure:') ? (figCol[from] ?? targetCol.value + 1) : (col[from]?.col ?? targetCol.value))
      figCol[`figure:${f.id}`] = Math.max(targetCol.value, ...after) + 1
    }
  }
  for (const f of props.figures) col[`figure:${f.id}`] = { col: figCol[`figure:${f.id}`], kind: 'figure' }
  const rows = {}
  for (const c of Object.values(col)) {
    c.row = rows[c.col] ?? 0
    rows[c.col] = c.row + 1
  }
  return col
})

// -- folding a column: its boxes drawn as one summary box ------------------------------------
// Stage columns and the outputs columns right of the target fold; the inputs, model and target
// columns do not, nor does a column of one box. A stage's fold is kept by its column in the
// layout's own numbering (`raw`), so it stays on the same steps when the chart closes up an
// emptied column; an outputs column has no layout number and is kept as `out:<n>`, its n-th
// column after the target.
const FOLD_STORE = 'cuflynx-workflow-folds:'
const folded = ref(new Set()) // fold keys
const isFoldKey = (k) => Number.isFinite(k) || (typeof k === 'string' && /^out:\d+$/.test(k))

/** Each column that can fold (two boxes or more), by its fold key: `{drawn: key}`. */
const foldKeys = computed(() => {
  const out = {}
  for (const s of mainSteps.value) {
    const p = placed.value[s.id]
    if (p) out[p.col + colOffset.value] = p.raw
  }
  const boxesIn = {}
  for (const c of Object.values(cells.value)) {
    boxesIn[c.col] = (boxesIn[c.col] ?? 0) + 1
    if (hasTarget.value && c.col > targetCol.value) out[c.col] = `out:${c.col - targetCol.value}`
  }
  for (const col of Object.keys(out)) if ((boxesIn[col] ?? 0) < 2) delete out[col]
  return out
})
/** The drawn columns folded: `{drawn: [box ids, top to bottom]}` (step ids, `figure:<id>`). */
const foldedCols = computed(() => {
  const out = {}
  for (const [col, key] of Object.entries(foldKeys.value)) {
    if (folded.value.has(key)) out[col] = []
  }
  for (const [id, c] of Object.entries(cells.value)) {
    if ((c.kind === 'step' || c.kind === 'figure') && out[c.col]) out[c.col].push(id)
  }
  return out
})

function loadFolds(key) {
  if (!key) return new Set()
  try {
    const raw = JSON.parse(globalThis.localStorage?.getItem(FOLD_STORE + key) ?? '[]')
    return new Set(Array.isArray(raw) ? raw.filter(isFoldKey) : [])
  } catch {
    return new Set()
  }
}
function saveFolds(next) {
  folded.value = next
  if (!props.storageKey) return
  try {
    if (next.size) globalThis.localStorage?.setItem(FOLD_STORE + props.storageKey, JSON.stringify([...next]))
    else globalThis.localStorage?.removeItem(FOLD_STORE + props.storageKey)
  } catch {
    // storage full or off: the fold holds for this view only
  }
}
watch(() => props.storageKey, (key) => { folded.value = loadFolds(key) }, { immediate: true })
// a folded column emptied or left with one box (its steps moved or deleted) is unfolded and
// forgotten; not while the workflow switches, when the steps are still the last one's
watch([foldKeys, () => props.storageKey], ([cols, key], [before, keyBefore]) => {
  if (key !== keyBefore || !before) return
  const now = new Set(Object.values(cols))
  const gone = [...folded.value].filter((raw) => !now.has(raw) && Object.values(before).includes(raw))
  if (gone.length) saveFolds(new Set([...folded.value].filter((raw) => !gone.includes(raw))))
})

function toggleFold(col) {
  const key = foldKeys.value[col]
  if (key == null) return
  const next = new Set(folded.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  saveFolds(next)
}
function foldAll() {
  saveFolds(new Set(Object.values(foldKeys.value)))
}
function unfoldAll() {
  saveFolds(new Set())
}

const rowsIn = computed(() => {
  const out = {}
  for (const c of Object.values(cells.value)) out[c.col] = Math.max(out[c.col] ?? 0, c.row + 1)
  // a folded column is its one summary box
  for (const col of Object.keys(foldedCols.value)) out[col] = 1
  return out
})
const height = computed(() => {
  const most = Math.max(1, ...Object.values(rowsIn.value))
  return HEAD_H + PAD_Y * 2 + most * H + (most - 1) * ROW_GAP
})

function colX(col) {
  return PAD + col * (W + COL_GAP)
}

/** A column's boxes are centred on the chart's middle, as the deck's charts are. */
function colY(col, row) {
  const n = rowsIn.value[col] ?? 1
  const block = n * H + (n - 1) * ROW_GAP
  return HEAD_H + (height.value - HEAD_H - block) / 2 + row * (H + ROW_GAP)
}

const HEAD_TIPS = {
  inputs: "Where the model's values come from, before any step runs.",
  model: "The workflow's model, as its file gives it.",
  stage: "Runs after the stages to its left. Steps in one stage don't depend on each other.",
  target: 'The model with the calibrated and hand-set values merged in.',
  outputs: 'Runs on the merged target: simulations, sweeps and figures.',
}

/** One header per occupied column, saying what it holds: `[{col, text, tip}]`. */
const heads = computed(() => {
  const byCol = {}
  for (const [id, c] of Object.entries(cells.value)) (byCol[c.col] ??= []).push({ id, ...c })
  const stepById = Object.fromEntries([...props.steps, ...drafts.value].map((s) => [s.id, s]))
  return Object.keys(byCol).map(Number).sort((a, b) => a - b).map((col) => {
    const kinds = new Set(byCol[col].map((c) => c.kind))
    if (kinds.has('model')) {
      return kinds.has('origin')
        ? { col, text: 'Inputs · Model', tip: `${HEAD_TIPS.inputs} ${HEAD_TIPS.model}` }
        : { col, text: 'Model', tip: HEAD_TIPS.model }
    }
    if (kinds.has('origin')) return { col, text: 'Inputs', tip: HEAD_TIPS.inputs }
    if (kinds.has('target')) return { col, text: 'Target', tip: HEAD_TIPS.target }
    if (hasTarget.value && col > targetCol.value) return { col, text: 'Outputs', tip: HEAD_TIPS.outputs }
    const words = [...new Set(byCol[col].map((c) => {
      const k = kindOf(stepById[c.id])
      return k === 'draft' ? 'new step' : k
    }))]
    return { col, text: `Stage ${col - colOffset.value + 1} · ${words.join(', ')}`, tip: HEAD_TIPS.stage }
  })
})

function at(id) {
  const c = cells.value[id]
  return c ? { x: colX(c.col), y: colY(c.col, c.row) } : null
}

const boxes = computed(() => [...props.steps, ...drafts.value].map((s) => ({ step: s, ...at(s.id) })))
// the boxes drawn: none of a folded column's
const shownBoxes = computed(() => boxes.value.filter((b) => !foldOf(b.step.id)))

// a folded column's state: its worst step's (failed, then running, stale, not run, done)
const WORST = { failed: 5, running: 4, queued: 4, stale: 3, not_run: 2, cancelled: 2, done: 1 }
const WORST_AS = { queued: 'running', cancelled: 'not_run' }
const COUNT_ORDER = ['done', 'failed', 'running', 'queued', 'stale', 'cancelled', 'not_run']

/** The summary box id a step is folded into, or null. */
function foldOf(id) {
  const c = cells.value[id]
  return c && foldedCols.value[c.col]?.includes(id) ? `fold-${c.col}` : null
}

/** One box per folded column: what it holds, its steps' states counted, their worst state
 * (an external figure has no state: a column of them only is `none`). */
const summaries = computed(() => Object.entries(foldedCols.value).map(([key, ids]) => {
  const col = Number(key)
  const stateOf = (id) => props.states[id] ?? 'not_run'
  const steps = ids.filter((id) => cells.value[id]?.kind === 'step')
  const figures = ids.length - steps.length
  const counts = {}
  for (const id of steps) counts[stateOf(id)] = (counts[stateOf(id)] ?? 0) + 1
  const worst = !steps.length ? 'none'
    : steps.map(stateOf).reduce((a, b) => ((WORST[b] ?? 0) > (WORST[a] ?? 0) ? b : a), 'done')
  const order = [...COUNT_ORDER, ...Object.keys(counts).filter((k) => !COUNT_ORDER.includes(k))]
  const noun = !figures ? 'step' : !steps.length ? 'figure' : 'item'
  const where = typeof foldKeys.value[col] === 'string' ? 'Outputs' : `Stage ${col - colOffset.value + 1}`
  return {
    id: `fold-${col}`, col, x: colX(col), y: colY(col, 0),
    title: `${where} · ${ids.length} ${noun}s`,
    counts: order.filter((k) => counts[k]).map((k) => `${counts[k]} ${STATE_WORDS[k] ?? k}`).join(' · '),
    worst: WORST_AS[worst] ?? worst,
    tip: [...ids.map((id) => (id.startsWith('figure:') ? `${id.slice(7)}: external figures`
      : `${id}: ${STATE_WORDS[stateOf(id)] ?? stateOf(id)}`)),
    'Click to show them.'].join('\n'),
  }
}))
const summaryById = computed(() => Object.fromEntries(summaries.value.map((s) => [s.id, s])))
const byId = computed(() => Object.fromEntries(boxes.value.map((b) => [b.step.id, b])))
const modelBox = computed(() => (hasModel.value ? at('model') : null))
const targetBox = computed(() => (hasTarget.value ? at('target') : null))
const figureBoxes = computed(() => props.figures.map((f) => ({ figure: f, ...at(`figure:${f.id}`) })))
// the figure boxes drawn: none of a folded column's
const shownFigures = computed(() => figureBoxes.value.filter((fb) => !foldOf(`figure:${fb.figure.id}`)))
const originBoxes = computed(() =>
  hasModel.value ? (props.origins?.boxes ?? []).map((o) => ({ origin: o, ...at(`origin:${o.id}`) })) : [],
)
// a box's mark: CA's origin of its values, or (describe's boxes from CA's plan) to_calibrate
// and unclassified
const ORIGIN_CLASS = { set_by_hand: 'hand', measured: 'measured', derived: 'derived', calibrated: 'cal',
  to_calibrate: 'tocal', inherited: 'inherited', unclassified: 'unrecorded' }
const ORIGIN_WORDS = { set_by_hand: 'set by hand', measured: 'cited', derived: 'from data',
  calibrated: 'calibrated before', to_calibrate: 'a step fits them', inherited: 'from the model',
  unclassified: 'not recorded' }
/** A box's tag: its origin, how many values, and how many of them a step calibrates. */
function originTag(origin) {
  const n = origin.values.length
  const fitted = origin.mark === 'to_calibrate' ? 0 : origin.values.filter((v) => v.calibrated_by?.length).length
  return `${ORIGIN_WORDS[origin.mark] ?? origin.mark} · ${n} value${n === 1 ? '' : 's'}${fitted ? ` · ${fitted} calibrated` : ''}`
}
const modelCounts = computed(() =>
  Object.entries(props.origins?.model_counts ?? {}).map(([mark, n]) => `${n} ${mark.replace(/_/g, ' ')}`).join(' · '),
)
const width = computed(() =>
  colX(Math.max(0, ...Object.values(cells.value).map((c) => c.col)) + 1) - COL_GAP + PAD,
)

/** Every arrow before routing: what it joins, by box and column. */
function link(from, to, fromId, toId, key, kind, extra = {}) {
  return { id: `${fromId}->${toId}:${key}`, from: fromId, to: toId, key, kind,
           fromBox: from, toBox: to, fromCol: cells.value[fromId]?.col,
           toCol: cells.value[toId]?.col, ...extra }
}

const links = computed(() => {
  const out = []
  for (const b of boxes.value) {
    const refs = b.step.draft ? []
      : referencesOf(b.step, props.steps).filter(([, id]) => byId.value[id])
    for (const [key, id] of refs) out.push(link(byId.value[id], b, id, b.step.id, key, 'step'))
    const waiting = pendingLinks.value.filter((l) => l.target === b.step.id && byId.value[l.source])
    for (const l of waiting) out.push(link(byId.value[l.source], b, l.source, b.step.id, l.key, 'pending'))
    if (b.step.on_target && targetBox.value) {
      out.push(link(targetBox.value, b, 'target', b.step.id, 'on_target', 'from-target'))
    } else if (!refs.length && !waiting.length && !b.step.draft && modelBox.value) {
      out.push(link(modelBox.value, b, 'model', b.step.id, 'model', 'model'))
    }
  }
  if (targetBox.value) {
    for (const s of merged.value) {
      if (!carriedOn(s)) out.push(link(byId.value[s.id], targetBox.value, s.id, 'target', 'merged', 'target'))
    }
  }
  for (const ob of originBoxes.value) {
    for (const to of ob.origin.to) {
      const toBox = to === 'target' ? targetBox.value : to === 'model' ? modelBox.value : byId.value[to]
      if (toBox) out.push(link(ob, toBox, `origin:${ob.origin.id}`, to, 'given', 'origin'))
    }
  }
  for (const fb of figureBoxes.value) {
    for (const src of figureSources.value[fb.figure.id]) {
      const fromBox = src.from === 'target' ? targetBox.value
        : src.from.startsWith('figure:') ? at(src.from) : byId.value[src.from]
      if (fromBox) {
        out.push(link(fromBox, fb, src.from, `figure:${fb.figure.id}`, 'reads', 'figure',
                      { files: src.files }))
      }
    }
  }
  return foldLinks(out.filter((e) => e.fromCol != null && e.toCol != null && e.toCol > e.fromCol))
})

/** Arrows with an end on a folded step end on its summary box instead: one arrow per pair of
 * boxes, and none inside a summary box. */
function foldLinks(list) {
  if (!summaries.value.length) return list
  const out = []
  const seen = new Set()
  for (const e of list) {
    const from = foldOf(e.from)
    const to = foldOf(e.to)
    if (!from && !to) {
      out.push(e)
      continue
    }
    if (from && from === to) continue
    const f = { ...e, folded: true }
    if (from) Object.assign(f, { from, fromBox: summaryById.value[from] })
    if (to) Object.assign(f, { to, toBox: summaryById.value[to] })
    const pair = `${f.from}->${f.to}`
    if (seen.has(pair)) continue
    seen.add(pair)
    out.push({ ...f, id: `${pair}:folded` })
  }
  return out
}

// each arrow's own route: ports spread along the boxes, a lane of its own in each gap, and a
// corridor clear of the boxes when it skips columns (lib/workflowRoutes)
const routes = computed(() =>
  routeEdges(
    links.value.map((e) => ({
      id: e.id, fromCol: e.fromCol, toCol: e.toCol,
      from: { x: e.fromBox.x, y: e.fromBox.y, w: W, h: H },
      to: { x: e.toBox.x, y: e.toBox.y, w: W, h: H },
    })),
    [...Object.entries(cells.value).filter(([id]) => !foldOf(id))
      .map(([, c]) => ({ col: c.col, x: colX(c.col), y: colY(c.col, c.row), w: W, h: H })),
    ...summaries.value.map((b) => ({ col: b.col, x: b.x, y: b.y, w: W, h: H }))],
    { colGap: COL_GAP, height: height.value, top: HEAD_H },
  ),
)

const edges = computed(() =>
  links.value.map((e) => {
    const r = routes.value[e.id]
    // into a figure step: the parameter of its function the input is
    const label = KEY_WORDS[e.key] ?? (e.key?.startsWith('input:') ? e.key.slice(6) : '')
    return { ...e, d: r.d, end: r.end, label }
  }),
)

// The arrow lit: the one under the pointer, else the one whose detail is open (`active`).
const hovered = ref(null)
function isLit(e) {
  if (hovered.value) return hovered.value === e.id
  const a = props.active
  return !!a && a.source === e.from && a.target === e.to && a.key === e.key
}
// the lit arrow is drawn last, so it is on top along its whole path
const drawOrder = computed(() => [...edges.value].sort((a, b) => Number(isLit(a)) - Number(isLit(b))))

const draftHelp = 'A new step: click it, then run a panel (a calibration, an analysis, a ' +
  'surrogate) to make it a step of that kind, with the arrows drawn to it. Drag it to move ' +
  'it; drag from its handle to draw an arrow from it.'

const modelName = computed(() =>
  cellmlFile(props.target) || externalFile(props.target) || modelLabel(props.target) || 'the model',
)

// -- an arrow: a click or double-click shows what passes along it ---------------------------
// An arrow between steps opens the arrow dialog (what passes, change it, pass more:
// `edit-edge`); any other (from the model, into the target, to a figure) shows what passes.
function editable(e) {
  return DRAWN.includes(e.key) && (e.kind === 'step' || e.kind === 'pending')
}

function onEdgeClick(e) {
  // an arrow to or from a folded column stands for several: show the steps to choose one
  if (e.folded) return
  if (editable(e)) emit('edit-edge', { source: e.from, target: e.to, key: e.key, pending: e.kind === 'pending' })
  else if (e.kind === 'origin') emit('origin', e.from.replace(/^origin:/, ''))
  else emit('edge', { source: e.from, target: e.to, key: e.key, files: e.files ?? null })
}

function onEdgeDblclick(e) {
  onEdgeClick(e)
}

// -- moving a box: drag it; it goes to the column and row it is dropped in ---------------
const chart = ref(null)
const moving = ref(null) // {id, x, y, dx, dy, moved, pointer} while a box is held
let justMoved = false

function chartPoint(event) {
  const r = chart.value.getBoundingClientRect()
  return { x: event.clientX - r.left, y: event.clientY - r.top }
}

function onBoxDown(event, id) {
  if (event.button !== 0 || props.busy || event.target.closest('.wf-delete, .wf-port')) return
  const p = chartPoint(event)
  // the pointer is captured only once the box moves: captured at once, a plain click would
  // go to the chart rather than the box
  moving.value = { id, x: p.x, y: p.y, dx: 0, dy: 0, moved: false, pointer: event.pointerId }
}

/** Where a box dropped with its top-left at (x, y) goes: its column of steps, and an order
 * key between those of the boxes it was dropped between. */
function dropCell(id, x, y) {
  const col = Math.max(0, Math.round((x - colX(colOffset.value)) / (W + COL_GAP)))
  const others = mainSteps.value
    .filter((s) => s.id !== id && placed.value[s.id]?.col === col)
    .map((s) => ({ key: placed.value[s.id].key, y: at(s.id).y }))
    .sort((a, b) => a.y - b.y)
  const i = others.filter((o) => o.y + H / 2 < y + H / 2).length
  let row
  if (!others.length) row = 0
  else if (i === 0) row = others[0].key - 1
  else if (i === others.length) row = others[others.length - 1].key + 1
  else row = (others[i - 1].key + others[i].key) / 2
  return { col, row }
}

// -- where a dragged box or new step would go -------------------------------------------
// Between two columns (a gap: a new column there), in a column (between its boxes), or after
// the target (a simulation of the merged target).
const GAP_IN = 0.2 // the band of a gap: from 20 % to 80 % of the space between columns

/** The gaps a drop can make a new column in: [{g, x, w}], g the column of steps it makes. */
const gaps = computed(() => {
  const out = []
  for (let g = 0; g <= stepCols.value; g += 1) {
    if (g === stepCols.value && !hasTarget.value) break
    const x = colX(colOffset.value + g) - COL_GAP * (1 - GAP_IN)
    out.push({ g, x, w: COL_GAP * (1 - 2 * GAP_IN) })
  }
  return out
})
const afterX = computed(() => (targetBox.value ? colX(targetCol.value) + W + COL_GAP * GAP_IN : null))

/** The drop place at chart point (x, y) for box `id` (null: a new step):
 * {kind: 'gap', g} | {kind: 'cell', col, row, bar} | {kind: 'after'}. */
function zoneAt(x, y, id = null) {
  if (afterX.value != null && x >= afterX.value) return { kind: 'after' }
  const gap = gaps.value.find((z) => x >= z.x && x <= z.x + z.w)
  if (gap) return { kind: 'gap', g: gap.g }
  const unit = W + COL_GAP
  const col = Math.max(0, Math.min(stepCols.value, Math.floor((x - colX(colOffset.value) + COL_GAP / 2) / unit)))
  const { row } = dropCell(id, colX(colOffset.value + col), y - H / 2)
  // the bar where it goes: between the boxes it would sit between
  const others = mainSteps.value.filter((s) => s.id !== id && placed.value[s.id]?.col === col)
    .map((s) => at(s.id).y).sort((a, b) => a - b)
  const i = others.filter((oy) => oy + H / 2 < y).length
  const bar = !others.length ? (height.value + HEAD_H) / 2
    : i === 0 ? others[0] - ROW_GAP / 2
      : i === others.length ? others[others.length - 1] + H + ROW_GAP / 2
        : others[i - 1] + H + ROW_GAP / 2
  return { kind: 'cell', col, row, bar }
}

const dropping = ref(null) // the zone under a drag, while one is on
const dragOn = computed(() => !!dropping.value || !!(moving.value?.moved))

/** Every box in column `g` or right of it, one column on: a new column at `g`. */
function shiftFrom(g, except = null) {
  const out = {}
  for (const s of mainSteps.value) {
    const p = placed.value[s.id]
    if (s.id !== except && p && p.col >= g) out[s.id] = { col: p.raw + 1, row: p.key }
  }
  return out
}

/** Drawn column `c` in the layout's own numbering, which a move or drop writes. The two
 * differ where a column was emptied (the chart closes it up; the layout keeps the numbers),
 * so writing the drawn number would land a box columns to the left. */
function rawCol(c) {
  const there = mainSteps.value.find((s) => placed.value[s.id]?.col === c)
  if (there) return placed.value[there.id].raw
  const top = Math.max(-1, ...mainSteps.value.map((s) => placed.value[s.id]?.raw ?? -1))
  return top + 1 + Math.max(0, c - stepCols.value)
}

function finishMove() {
  const m = moving.value
  moving.value = null
  dropping.value = null
  if (!m?.moved) return
  justMoved = true
  const box = byId.value[m.id]
  const zone = zoneAt(box.x + m.dx + W / 2, box.y + m.dy + H / 2, m.id)
  if (zone.kind === 'after') {
    emit('refused', `Only a simulation of the merged target goes after the target: ${m.id} stays where it was.`)
    return
  }
  const col = zone.kind === 'gap' ? zone.g : zone.col
  // the steps that take from it stay right of it (arrows go left to right): say so when
  // this move pushes them on, as it otherwise looks as if the drop did not take
  const pushed = mainSteps.value.filter((s) => s.id !== m.id && placed.value[s.id]?.col <= col &&
    [...referencesOf(s, props.steps), ...pendingLinks.value.filter((l) => l.target === s.id)
      .map((l) => [l.key, l.source])].some(([, src]) => src === m.id))
  if (pushed.length) {
    const names = pushed.map((s) => s.id).join(', ')
    emit('notice', `${names} ${pushed.length === 1 ? 'takes' : 'take'} from ${m.id}, so ` +
      `${pushed.length === 1 ? 'it stays' : 'they stay'} right of it and moved on too (arrows go ` +
      `left to right). To put ${m.id} after ${names}, stop passing ${m.id} → ${names} first, or ` +
      `add a new step on ${m.id}'s model there (New step, Models).`)
  }
  if (zone.kind === 'gap') {
    emit('place-many', { ...shiftFrom(zone.g, m.id), [m.id]: { col: rawCol(zone.g), row: 0 } })
    return
  }
  emit('place', { node: m.id, col: rawCol(zone.col), row: zone.row })
}

// -- New step dragged in from its button ----------------------------------------------------
const NEW_STEP_TYPE = 'application/x-cuflynx-new-step'

/** The action boxes that go after the target, and why (said when dropped elsewhere). */
const AFTER_TARGET = {
  figure: 'Draw figures goes after the target, so it was put there: it draws from the steps\' results once they have run.',
  simulate: 'Simulate goes after the target, so it was put there: it runs the target with every calibrated and set value merged.',
  sweep: 'Sweep goes after the target, so it was put there: it runs the target with every calibrated and set value merged.',
}

function isNewStep(event) {
  return [...(event.dataTransfer?.types ?? [])].includes(NEW_STEP_TYPE)
}
function onDragOverNew(event) {
  if (!isNewStep(event) || props.busy) return
  event.preventDefault()
  const p = chartPoint(event)
  dropping.value = zoneAt(p.x, p.y)
}
function onDragLeaveNew(event) {
  if (!chart.value?.contains(event.relatedTarget)) dropping.value = null
}
function onDropNew(event) {
  if (!isNewStep(event) || props.busy) return
  event.preventDefault()
  const p = chartPoint(event)
  const zone = zoneAt(p.x, p.y)
  dropping.value = null
  // what was dragged: a model box or an action box from the step prep box, else a plain
  // new step
  let what = {}
  try {
    what = JSON.parse(event.dataTransfer.getData(NEW_STEP_TYPE) || '{}') ?? {}
  } catch {
    what = {}
  }
  const box = { ...(what.model ? { model: what.model } : {}), ...(what.action ? { action: what.action } : {}) }
  // a Draw figures, Simulate or Sweep box runs on the merged target or draws from the steps'
  // results, so it goes after the target, wherever it is dropped (dropped elsewhere, it says so)
  const why = AFTER_TARGET[what.action]
  if (why) {
    emit('add-draft', { onTarget: true, action: what.action })
    if (zone.kind !== 'after') emit('notice', why)
    return
  }
  if (zone.kind === 'after') {
    if (Object.keys(box).length) {
      emit('refused', 'After the target goes Simulate, Sweep or Draw figures: drop a model or other action box into a column, or a gap between columns.')
      return
    }
    emit('add-draft', { onTarget: true })
  } else if (zone.kind === 'gap') {
    emit('add-draft', { col: rawCol(zone.g), row: 0, shift: shiftFrom(zone.g), ...box })
  } else {
    emit('add-draft', { col: rawCol(zone.col), row: zone.row, ...box })
  }
}

/** A click on a box selects it, unless the box was just moved. */
function onBoxClick(step) {
  if (justMoved) {
    justMoved = false
    return
  }
  // a new step after the target is set up in its form; another is made by the next run
  if (step.draft && step.on_target && !step.action) emit('setup-sweep', step.id)
  else emit(step.draft ? 'select-draft' : 'select', step.id)
}

function boxStyle(b) {
  const m = moving.value
  const dx = m?.id === b.step.id ? m.dx : 0
  const dy = m?.id === b.step.id ? m.dy : 0
  return { left: `${b.x + dx}px`, top: `${b.y + dy}px`, width: `${W}px`, height: `${H}px` }
}

// -- drawing an arrow: from a box's handle, dropped on another box -------------------------
const drawing = ref(null) // {source, x0, y0, x, y, over, pointer}

function onPortDown(event, id) {
  if (event.button !== 0 || props.busy) return
  const b = byId.value[id]
  const p = chartPoint(event)
  drawing.value = { source: id, x0: b.x + W, y0: b.y + H / 2, x: p.x, y: p.y, over: null,
                    pointer: event.pointerId }
  pan.value.setPointerCapture?.(event.pointerId)
  event.preventDefault()
}

function nodeUnder(event) {
  const el = document.elementFromPoint?.(event.clientX, event.clientY)
  return el?.closest?.('[data-node]')?.getAttribute('data-node') ?? null
}

/** An arrow goes left to right only: into a box in a column right of its source's. */
function leftToRight(source, target) {
  const a = cells.value[source]?.col
  const b = cells.value[target]?.col
  return a != null && b != null && b > a
}

function finishDrawing(event) {
  const d = drawing.value
  drawing.value = null
  const target = nodeUnder(event) ?? d?.over
  if (!d || !target || target === d.source) return
  if (!leftToRight(d.source, target)) {
    emit('refused', `An arrow goes left to right: ${target} is not right of ${d.source}. ` +
      `Move ${target} into a column right of ${d.source} first.`)
    return
  }
  emit('connect', { source: d.source, target })
}

// -- panning: drag the chart by anything but a step box (a box drags to reorder) -------------
const pan = ref(null)
const panning = ref(null) // {x, y, left, top, id} while the chart is held

function onPanStart(event) {
  if (event.button !== 0 || event.target.closest('.wf-node, .wf-hit, .wf-figure, .wf-origin, .wf-port, .wf-summary, .wf-fold')) return
  const el = pan.value
  panning.value = { x: event.clientX, y: event.clientY, left: el.scrollLeft, top: el.scrollTop,
                    id: event.pointerId }
  el.setPointerCapture?.(event.pointerId)
  event.preventDefault()
}
function onPanMove(event) {
  const m = moving.value
  if (m && event.pointerId === m.pointer) {
    const p = chartPoint(event)
    m.dx = p.x - m.x
    m.dy = p.y - m.y
    if (!m.moved && Math.abs(m.dx) + Math.abs(m.dy) > 4) {
      m.moved = true
      pan.value.setPointerCapture?.(m.pointer)
    }
    if (m.moved) {
      const box = byId.value[m.id]
      dropping.value = zoneAt(box.x + m.dx + W / 2, box.y + m.dy + H / 2, m.id)
    }
    return
  }
  const d = drawing.value
  if (d && event.pointerId === d.pointer) {
    const p = chartPoint(event)
    d.x = p.x
    d.y = p.y
    d.over = nodeUnder(event)
    d.blocked = !!d.over && !leftToRight(d.source, d.over)
    return
  }
  const p = panning.value
  if (!p || event.pointerId !== p.id) return
  pan.value.scrollLeft = p.left - (event.clientX - p.x)
  pan.value.scrollTop = p.top - (event.clientY - p.y)
}
function onPanEnd(event) {
  if (moving.value || drawing.value || panning.value) {
    try {
      pan.value.releasePointerCapture?.(event.pointerId)
    } catch {
      // not captured (a press that did not move)
    }
  }
  if (moving.value) finishMove()
  if (drawing.value) finishDrawing(event)
  panning.value = null
}
</script>

<template>
  <div class="wf-chart-wrap" data-testid="workflow-diagram">
    <!-- above the chart, not in its header row: there they covered the last column's header,
         and were scaled with the chart -->
    <div v-if="Object.keys(foldKeys).length" class="wf-fold-all">
      <button type="button" class="wf-fold" data-testid="workflow-fold-all"
              title="Fold every column of two boxes or more into one box" @click.stop="foldAll">Collapse all</button>
      ·
      <button type="button" class="wf-fold" data-testid="workflow-unfold-all"
              title="Show every folded column's boxes" @click.stop="unfoldAll">Expand all</button>
    </div>
    <div
      ref="pan"
      class="wf-pan"
      :class="{ panning: !!panning }"
      title="Drag to move along the chart"
      data-testid="workflow-pan"
      @pointerdown="onPanStart"
      @pointermove="onPanMove"
      @pointerup="onPanEnd"
      @pointercancel="onPanEnd"
      @dragover="onDragOverNew"
      @dragleave="onDragLeaveNew"
      @drop="onDropNew"
    >
    <div ref="chart" class="wf-chart" :style="{ width: `${width}px`, height: `${height}px` }">
      <!-- what each column is: in the flow, so it sticks while the chart scrolls down, but
           taking no room from the boxes, which are placed below it -->
      <div
        class="wf-heads"
        :style="{ width: `${width}px`, height: `${HEAD_H}px`, marginBottom: `${-HEAD_H}px` }"
      >
        <div
          v-for="h in heads"
          :key="`head-${h.col}`"
          class="wf-col-head"
          :style="{ left: `${colX(h.col)}px`, maxWidth: `${W}px` }"
          :title="h.tip"
          :data-testid="`workflow-col-head-${h.col}`"
        ><button
          v-if="foldKeys[h.col] != null"
          type="button"
          class="wf-fold"
          :title="foldedCols[h.col] ? 'Show this column\'s boxes' : 'Fold this column into one box'"
          :aria-label="foldedCols[h.col] ? 'Expand column' : 'Collapse column'"
          :data-testid="`workflow-col-fold-${h.col}`"
          @click.stop="toggleFold(h.col)"
        ><i class="pi" :class="foldedCols[h.col] ? 'pi-chevron-right' : 'pi-chevron-down'" /></button>{{ h.text }}</div>
      </div>
      <svg class="wf-edges" :width="width" :height="height" aria-hidden="true">
        <defs>
          <marker id="wf-arrow" viewBox="0 0 6 6" refX="5" refY="3" markerWidth="7" markerHeight="7" orient="auto">
            <path d="M0,0 L6,3 L0,6 z" class="wf-arrow" />
          </marker>
          <marker id="wf-arrow-lit" viewBox="0 0 6 6" refX="5" refY="3" markerWidth="6" markerHeight="6" orient="auto">
            <path d="M0,0 L6,3 L0,6 z" class="wf-arrow lit" />
          </marker>
        </defs>
        <g v-for="e in drawOrder" :key="e.id">
          <path
            :d="e.d"
            class="wf-edge"
            :class="[e.kind, { doomed: doomed.includes(e.to) || doomed.includes(e.from), lit: isLit(e) }]"
            :marker-end="isLit(e) ? 'url(#wf-arrow-lit)' : 'url(#wf-arrow)'"
          />
          <text
            v-if="isLit(e) && e.label"
            :x="e.end.x - 6"
            :y="e.end.y - 5"
            text-anchor="end"
            class="wf-edge-label lit"
          >{{ e.label }}</text>
          <path
            :d="e.d"
            class="wf-hit"
            :data-testid="`workflow-edge-${e.from}-${e.to}`"
            @mouseenter="hovered = e.id"
            @mouseleave="hovered = null"
            @click.stop="onEdgeClick(e)"
            @dblclick.stop="onEdgeDblclick(e)"
          >
            <title v-if="e.folded">{{ e.from }} → {{ e.to }}: arrows to or from a folded stage. Click its box to show them.</title>
            <title v-else>{{ e.from }} → {{ e.to }}: {{ LONG_WORDS[e.key] ?? e.key }}.{{ e.kind === 'pending' ? ' Waiting for the new step to run.' : ' Click to see what passes.' }}{{ DRAWN.includes(e.key) && (e.kind === 'step' || e.kind === 'pending') ? ' Double-click to change it.' : '' }}</title>
          </path>
        </g>
      </svg>

      <div
        v-if="modelBox"
        class="wf-box inherited"
        :style="{ left: `${modelBox.x}px`, top: `${modelBox.y}px`, width: `${W}px`, height: `${H}px` }"
        data-testid="workflow-node-model"
      >
        <div class="wf-row1"><strong>Model</strong></div>
        <div class="wf-row2" :title="modelName">{{ modelName }}</div>
        <div class="wf-tag" title="every value no step sets comes from the model; what set each, as CA's provenance counts them">
          inherited<template v-if="modelCounts"> · {{ modelCounts }}</template></div>
      </div>

      <div
        v-for="ob in originBoxes"
        :key="ob.origin.id"
        class="wf-box wf-origin"
        :class="ORIGIN_CLASS[ob.origin.mark] ?? 'analysis'"
        :style="{ left: `${ob.x}px`, top: `${ob.y}px`, width: `${W}px`, height: `${H}px` }"
        :title="ob.origin.values.map((v) => `${v.name} = ${v.value}${v.note ? `: ${v.note}` : ''}${
          v.calibrated_by?.length ? ` (calibrated in ${v.calibrated_by.join(', ')})` : ''}`).join('\n')"
        :data-testid="`workflow-origin-${ob.origin.mark}`"
        @click="emit('origin', ob.origin.id)"
      >
        <div class="wf-row1"><strong class="wf-id">{{ ob.origin.title }}</strong></div>
        <div class="wf-row2"><span class="wf-detail">{{ ob.origin.values.map((v) => v.name).join(', ') }}</span></div>
        <div class="wf-tag">{{ originTag(ob.origin) }}</div>
      </div>

      <div
        v-for="sb in summaries"
        :key="sb.id"
        class="wf-box wf-summary"
        :class="`worst-${sb.worst}`"
        :style="{ left: `${sb.x}px`, top: `${sb.y}px`, width: `${W}px`, height: `${H}px` }"
        :title="sb.tip"
        :data-testid="`workflow-col-summary-${sb.col}`"
        @click="toggleFold(sb.col)"
      >
        <div class="wf-row1">
          <span v-if="sb.worst !== 'none'" class="wf-dot" :data-state="sb.worst" />
          <strong class="wf-id">{{ sb.title }}</strong>
        </div>
        <div class="wf-row2"><span class="wf-detail">{{ sb.counts }}</span></div>
        <div class="wf-tag">folded · click to show them</div>
      </div>

      <div
        v-for="b in shownBoxes"
        :key="b.step.id"
        class="wf-box wf-node"
        :class="[classOf(b.step), {
          editing: b.step.id === editing,
          doomed: doomed.includes(b.step.id),
          moving: moving?.id === b.step.id && moving.moved,
          over: drawing && drawing.over === b.step.id && drawing.source !== b.step.id && !drawing.blocked,
          blocked: drawing && drawing.over === b.step.id && drawing.blocked,
          'set-action': b.step.action === 'set',
        }]"
        :style="boxStyle(b)"
        :title="b.step.draft ? draftHelp : data(b.step)"
        :data-node="b.step.id"
        :data-testid="`workflow-node-${b.step.id}`"
        @pointerdown="onBoxDown($event, b.step.id)"
        @click="onBoxClick(b.step)"
        @dblclick="b.step.draft ? (b.step.on_target && !b.step.action && emit('setup-sweep', b.step.id)) : emit('inspect', b.step.id)"
      >
        <span
          class="wf-port"
          title="Drag onto another step to draw an arrow"
          :data-testid="`workflow-port-${b.step.id}`"
          @pointerdown.stop="onPortDown($event, b.step.id)"
        />
        <template v-if="b.step.draft">
          <div class="wf-row1">
            <strong class="wf-id">{{ b.step.id }}</strong>
            <button
              class="wf-delete pi pi-trash"
              type="button"
              title="Take this new step off the chart"
              :disabled="busy"
              :data-testid="`workflow-delete-${b.step.id}`"
              @click.stop="emit('delete-draft', b.step.id)"
              @dblclick.stop
            />
          </div>
          <div class="wf-row2">
            <span class="wf-detail">{{ draftWords(b.step)[0] }}</span>
          </div>
          <div class="wf-tag">
            {{ draftWords(b.step)[1] }}
            <span v-if="b.step.id === editing" class="wf-badge" title="the next run makes this step">next run</span>
          </div>
        </template>
        <template v-else>
        <div class="wf-row1">
          <span class="wf-dot" :data-state="states[b.step.id] ?? 'not_run'" />
          <strong class="wf-id">{{ b.step.id }}</strong>
          <span class="wf-num">{{ cost(b.step) }}</span>
          <button
            class="wf-delete pi pi-trash"
            type="button"
            title="Delete this step (its results stay in the run directory)"
            :disabled="busy"
            :data-testid="`workflow-delete-${b.step.id}`"
            @click.stop="emit('delete', b.step.id)"
            @dblclick.stop
          />
        </div>
        <div class="wf-row2">
          <span class="wf-detail">{{ line2(b.step) }}</span>
          <span class="wf-num">{{ time(b.step) }}</span>
        </div>
        <div class="wf-tag">
          {{ tag(b.step) }}
          <span v-if="STATE_WORDS[states[b.step.id]]" class="wf-state">
            · {{ STATE_WORDS[states[b.step.id]] }}</span>
          <span v-if="b.step.id === editing" class="wf-badge" title="the next run changes this step">next run</span>
          <span v-if="doomed.includes(b.step.id)" class="wf-badge danger" title="a delete waiting for a confirmation would delete it">deleted?</span>
        </div>
        </template>
      </div>

      <div
        v-for="fb in shownFigures"
        :key="fb.figure.id"
        class="wf-box sim wf-figure"
        :style="{ left: `${fb.x}px`, top: `${fb.y}px`, width: `${W}px`, height: `${H}px` }"
        :title="`${fb.figure.description ?? ''}\n${fb.figure.command ?? ''}`"
        :data-testid="`workflow-figure-${fb.figure.id}`"
        @click="emit('figure', fb.figure.id)"
      >
        <div class="wf-row1"><strong class="wf-id">{{ fb.figure.id }}</strong></div>
        <div class="wf-row2"><span class="wf-detail">{{ fb.figure.description ?? fb.figure.command }}</span></div>
        <div class="wf-tag">external figures · {{ (fb.figure.writes ?? []).length }} files</div>
      </div>

      <!-- where a dragged box or new step can go: every gap faintly, the one under it
           strongly; the bar in a column where it would sit; after the target -->
      <template v-if="dragOn">
        <div
          v-for="z in gaps"
          :key="`gap-${z.g}`"
          class="wf-drop-gap"
          :class="{ on: dropping?.kind === 'gap' && dropping.g === z.g }"
          :style="{ left: `${z.x}px`, width: `${z.w}px`, height: `${height}px` }"
          :title="'A new stage here'"
          :data-testid="`workflow-drop-gap-${z.g}`"
        />
        <div
          v-if="afterX != null"
          class="wf-drop-after"
          :class="{ on: dropping?.kind === 'after' }"
          :style="{ left: `${afterX}px`, width: `${Math.max(W, width - afterX)}px`, height: `${height}px` }"
          data-testid="workflow-drop-after"
        ><span>simulation of the merged target</span></div>
        <div
          v-if="dropping?.kind === 'cell'"
          class="wf-drop-bar"
          :style="{ left: `${colX(colOffset + dropping.col)}px`, top: `${dropping.bar - 2}px`, width: `${W}px` }"
          data-testid="workflow-drop-cell"
        />
      </template>
      <!-- the arrow being drawn, above the boxes it passes over -->
      <svg v-if="drawing" class="wf-drawing" :width="width" :height="height" aria-hidden="true">
        <path
          :d="`M${drawing.x0},${drawing.y0} L${drawing.x},${drawing.y}`"
          class="wf-edge drawing"
          marker-end="url(#wf-arrow-lit)"
          data-testid="workflow-drawing"
        />
      </svg>
      <div
        v-if="targetBox"
        class="wf-box target"
        title="Click: open the target with every calibrated value as the current study"
        @click="emit('open-target')"
        :style="{ left: `${targetBox.x}px`, top: `${targetBox.y}px`, width: `${W}px`, height: `${H}px` }"
        data-testid="workflow-node-target"
      >
        <div class="wf-row1"><strong>Target</strong></div>
        <div class="wf-row2">{{ modelName }} with the merged values</div>
        <div class="wf-tag">{{ merged.length ? `from ${merged.map((s) => s.id).join(', ')}` : 'the model as merged' }}</div>
      </div>
    </div>
    </div>
    <div class="wf-key" aria-label="Colour key">
      <span class="k cal">calibrated: an optimiser fitted it</span>
      <span class="k hand">set by hand</span>
      <span class="k chosen">parameters chosen by hand</span>
      <span class="k measured">measured: from a cited source</span>
      <span class="k derived">derived from data</span>
      <span class="k analysis">analysis</span>
      <span class="k surrogate">surrogate</span>
      <span class="k tocal">to be calibrated</span>
      <span class="k inherited">inherited: from the model</span>
      <span class="k unrecorded">origin not recorded</span>
    </div>
    <p class="wf-help">
      Drag the chart to move along it · click a step to change its settings · double-click to
      inspect it · drag a step to move it · drag from a step's right-hand handle onto another
      to draw an arrow · double-click an arrow to change what it passes · the bin deletes it
    </p>
  </div>
</template>

<style scoped>
.wf-chart-wrap {
  --cal: #2f6fde;
  --hand: #c8372d;
  --chosen: #e8912d;
  --analysis: #6b7680;
  --surrogate: #8a4fd6;
  --inherited: #8b949c;
  --measured: #2f9e5b;
  --derived: #2a9d9f;
  min-width: 0;
}
/* the chart moves by dragging it (and by a trackpad or wheel); no scroll bar, and the key
   and help below stay where they are */
.wf-pan {
  overflow: auto;
  scrollbar-width: none;
  cursor: grab;
  touch-action: none;
  user-select: none;
}
.wf-pan::-webkit-scrollbar {
  display: none;
}
.wf-pan.panning {
  cursor: grabbing;
}
.wf-chart {
  position: relative;
}
.wf-heads {
  position: sticky;
  top: 0;
  z-index: 2;
  pointer-events: none;
}
/* The zoom draws the chart with transform: scale(--wf-scale); the header text is counter-scaled
   so it stays readable when zoomed out, up to 2.5x (scale 0.4), where it still ends above the
   first boxes (HEAD_H + PAD_Y down). Without the variable (no zoom) the factor is 1. */
.wf-col-head {
  --wf-head-k: max(var(--wf-scale, 1), 0.4);
  position: absolute;
  top: 3px;
  box-sizing: border-box;
  padding: calc(2px / var(--wf-head-k)) calc(8px / var(--wf-head-k));
  border-radius: calc(4px / var(--wf-head-k));
  background: color-mix(in srgb, var(--p-content-background, #1e1e1e) 88%, transparent);
  color: var(--p-text-muted-color, #888);
  font-size: calc(0.72rem / var(--wf-head-k));
  line-height: 1.3;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  pointer-events: auto;
}
.wf-edges {
  position: absolute;
  inset: 0;
  overflow: visible;
}
.wf-edge {
  fill: none;
  stroke: var(--p-text-muted-color, #888);
  stroke-width: 1.4;
}
.wf-edge.model {
  stroke-dasharray: 4 3;
}
/* an arrow is clicked by a band wider than its line */
.wf-hit {
  fill: none;
  stroke: transparent;
  stroke-width: 8;
  pointer-events: stroke;
  cursor: pointer;
}
.wf-edge.lit {
  stroke: var(--p-primary-color, #4f8cff);
  stroke-width: 2.6;
  stroke-dasharray: none;
}
.wf-arrow.lit {
  fill: var(--p-primary-color, #4f8cff);
}
.wf-edge-label.lit {
  fill: var(--p-primary-color, #4f8cff);
  font-weight: 700;
  paint-order: stroke;
  stroke: var(--p-content-background, #1e1e1e);
  stroke-width: 3px;
}
.wf-figure {
  cursor: pointer;
}
.wf-edge.doomed {
  stroke: var(--hand);
}
.wf-arrow {
  fill: var(--p-text-muted-color, #888);
}
.wf-edge-label {
  font-size: 9px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  fill: var(--p-text-muted-color, #888);
}
.wf-box {
  position: absolute;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 2px;
  padding: 6px 10px;
  border: 2px solid var(--analysis);
  border-radius: 6px;
  background: var(--p-content-background, #1e1e1e);
  font-size: 0.78rem;
  overflow: hidden;
}
.wf-box.cal { border-color: var(--cal); }
.wf-box.hand { border-color: var(--hand); }
.wf-box.chosen { border-color: var(--chosen); }
.wf-box.surrogate { border-color: var(--surrogate); }
.wf-box.measured { border-color: var(--measured); }
.wf-box.derived { border-color: var(--derived); }
.wf-box.measured .wf-tag { color: var(--measured); }
.wf-origin { cursor: pointer; }
.wf-box.sim { border-color: var(--analysis); }
.wf-box.inherited { border: 2px dashed var(--inherited); }
.wf-box.unrecorded { border: 2px dotted var(--hand); }
.wf-box.tocal { border-color: var(--inherited); }
.wf-box.tocal .wf-tag { color: var(--inherited); }
.wf-box.unrecorded .wf-tag { color: var(--hand); }
.wf-box.target { border-color: var(--p-text-color, #ddd); cursor: pointer; }
.wf-node {
  cursor: pointer;
}
.wf-node:hover {
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--p-primary-color, #4f8cff) 40%, transparent);
}
.wf-node.editing {
  box-shadow: 0 0 0 3px var(--p-primary-color, #4f8cff);
}
.wf-node.doomed {
  background: color-mix(in srgb, var(--hand) 14%, var(--p-content-background, #1e1e1e));
}
.wf-node.moving {
  opacity: 0.8;
  z-index: 3;
  cursor: grabbing;
  box-shadow: 0 6px 18px rgb(0 0 0 / 35%);
}
.wf-node.over {
  box-shadow: 0 0 0 3px var(--p-primary-color, #4f8cff);
}
.wf-node.blocked {
  box-shadow: 0 0 0 3px #e84a5f;
  cursor: not-allowed;
}
.wf-box.draft.set-action {
  border-color: var(--hand);
}
.wf-box.draft {
  border: 2px dashed var(--p-primary-color, #4f8cff);
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 6%, var(--p-content-background, #1e1e1e));
}
/* the handle an arrow is drawn from: a dot on the right edge, shown on hover */
.wf-port {
  position: absolute;
  right: 2px;
  top: calc(50% - 7px);
  width: 14px;
  height: 14px;
  border-radius: 50%;
  border: 2px solid var(--p-primary-color, #4f8cff);
  background: var(--p-content-background, #1e1e1e);
  cursor: crosshair;
  opacity: 0;
  transition: opacity 0.1s;
  z-index: 2;
}
.wf-node:hover .wf-port,
.wf-port:focus-visible {
  opacity: 1;
}
.wf-port:hover {
  background: var(--p-primary-color, #4f8cff);
}
.wf-drop-gap,
.wf-drop-after {
  position: absolute;
  top: 0;
  border-radius: 6px;
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 8%, transparent);
  outline: 1px dashed color-mix(in srgb, var(--p-primary-color, #4f8cff) 45%, transparent);
  pointer-events: none;
  z-index: 1;
}
.wf-drop-gap.on,
.wf-drop-after.on {
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 28%, transparent);
  outline: 2px solid var(--p-primary-color, #4f8cff);
}
.wf-drop-after span {
  position: absolute;
  top: 6px;
  left: 10px;
  font-size: 0.75rem;
  opacity: 0.85;
}
.wf-drop-bar {
  position: absolute;
  height: 4px;
  border-radius: 2px;
  background: var(--p-primary-color, #4f8cff);
  box-shadow: 0 0 6px var(--p-primary-color, #4f8cff);
  pointer-events: none;
  z-index: 5;
}
.wf-drawing {
  position: absolute;
  inset: 0;
  z-index: 4;
  pointer-events: none;
}
.wf-edge.pending,
.wf-edge.drawing {
  stroke-dasharray: 6 4;
}
.wf-edge.drawing {
  stroke: var(--p-primary-color, #4f8cff);
  stroke-width: 2;
  pointer-events: none;
}
.wf-row1,
.wf-row2 {
  display: flex;
  align-items: baseline;
  gap: 0.4rem;
  min-width: 0;
}
.wf-id {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.wf-row2 {
  opacity: 0.8;
}
.wf-detail {
  flex: 1;
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.wf-num {
  margin-left: auto;
  font-family: ui-monospace, monospace;
  font-size: 0.74rem;
  white-space: nowrap;
}
.wf-tag {
  font-size: 0.66rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--analysis);
}
.wf-box.cal .wf-tag { color: var(--cal); }
.wf-box.hand .wf-tag { color: var(--hand); }
.wf-box.chosen .wf-tag { color: var(--chosen); }
.wf-box.surrogate .wf-tag { color: var(--surrogate); }
.wf-state {
  text-transform: none;
  letter-spacing: 0;
}
.wf-badge {
  margin-left: 0.3rem;
  padding: 0 0.35rem;
  border-radius: 999px;
  text-transform: none;
  letter-spacing: 0;
  color: var(--p-text-color, #ddd);
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 30%, transparent);
}
.wf-badge.danger {
  background: color-mix(in srgb, var(--hand) 35%, transparent);
}
.wf-delete {
  border: none;
  background: transparent;
  color: inherit;
  opacity: 0;
  cursor: pointer;
  padding: 0 0 0 0.3rem;
}
.wf-node:hover .wf-delete,
.wf-delete:focus-visible {
  opacity: 0.7;
}
.wf-delete:hover {
  opacity: 1;
  color: var(--hand);
}
.wf-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #888;
  flex: none;
  align-self: center;
}
.wf-dot[data-state='done'] { background: #3fb950; }
.wf-dot[data-state='stale'] { background: #d29922; }
.wf-dot[data-state='running'],
.wf-dot[data-state='queued'] { background: #ffc000; }
.wf-dot[data-state='failed'] { background: #e84a5f; }
/* a folded stage: one box, bordered by its worst step's state */
.wf-summary { cursor: pointer; border-style: double; border-width: 4px; color: var(--p-text-color, #ddd); }
.wf-summary.worst-done { border-color: #3fb950; }
.wf-summary.worst-stale { border-color: #d29922; }
.wf-summary.worst-running { border-color: #ffc000; }
.wf-summary.worst-failed { border-color: #e84a5f; }
.wf-summary.worst-not_run { border-color: #888; }
.wf-fold {
  border: 0;
  padding: 0 4px 0 0;
  background: none;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
/* the chevron is counter-scaled with the header's text (--wf-head-k, set on .wf-col-head) */
.wf-fold .pi { font-size: calc(0.7rem / var(--wf-head-k, 1)); }
.wf-fold:hover { color: var(--p-text-color, #ddd); }
.wf-fold-all {
  display: flex;
  justify-content: flex-end;
  gap: 0.3rem;
  margin-bottom: 0.2rem;
  color: var(--p-text-muted-color, #888);
  font-size: 0.72rem;
}
.wf-key {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem 1rem;
  margin-top: 0.6rem;
  font-size: 0.68rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.wf-key .k::before {
  content: '';
  display: inline-block;
  width: 10px;
  height: 10px;
  margin-right: 0.35rem;
  border: 2px solid var(--analysis);
  border-radius: 2px;
  vertical-align: -1px;
}
.wf-key .cal::before { border-color: var(--cal); }
.wf-key .hand::before { border-color: var(--hand); }
.wf-key .chosen::before { border-color: var(--chosen); }
.wf-key .surrogate::before { border-color: var(--surrogate); }
.wf-key .measured::before { border-color: var(--measured); }
.wf-key .inherited::before { border: 2px dashed var(--inherited); }
.wf-key .derived::before { border-color: var(--derived); }
.wf-key .unrecorded::before { border: 2px dotted var(--hand); }
.wf-key .tocal::before { border-color: var(--inherited); }
.wf-help {
  margin: 0.3rem 0 0;
  font-size: 0.75rem;
  opacity: 0.7;
}
</style>
