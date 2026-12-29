<script setup>
/**
 * The workflow as a chart: the model on the left, one box per step in columns by what it
 * takes from (so every arrow points right), elbow arrows for result_from, start_from,
 * fixed_from, ..., and the target the calibrated values are merged into on the right. Each
 * box is coloured by what set its values, as CA's provenance diagram is: calibrated (an
 * optimiser fitted it), set by hand, an analysis, a surrogate.
 *
 * Click a box to select it (outlined: it loads nothing); double-click it to open it (`open`:
 * its plots, progress and analysis, which App loads once, to look at -- its settings are
 * changed from its details);
 * drag it to move it (to another row, or further right: never left of what it takes from,
 * so every arrow still points right); drag from the handle on its right edge onto another
 * box to draw an arrow (`connect`); click an arrow to select it, double-click it to change
 * what it passes (`edit-edge`), and right-click it or press Delete on it selected to remove it
 * (`remove-edge`: everything it passes, after a confirmation); the bin deletes a box. New steps not yet run (`drafts`) are dashed boxes,
 * and arrows to or from them dashed until a run makes them steps. The step the next run
 * changes or makes is outlined, and the steps a delete would take with it (`doomed`) are
 * marked until it is confirmed or cancelled. A right-click opens a menu: on a step, its
 * settings, a run of it alone or from it (`run-only`, `run-from`), inspect, copy, rename,
 * delete;
 * on a new step, configure or delete; on an arrow drawn between steps, edit or remove it; on
 * empty space, a new step there, as a drop makes.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { SOURCE_WORDS, cellmlFile, externalFile, modelLabel } from '../stores/useWorkflow'
import { figureFunction } from '../lib/workflowFigures'

import { figureInputs, figureReads, fixedFromEntries, layoutSteps, modelShort, referencesOf, stepsAfterTarget } from '../lib/workflowTarget'
import { routeEdges } from '../lib/workflowRoutes'
import { STATE_ICONS } from '../lib/workflowRunState'
import { planDrop, stageName } from '../lib/workflowDrop'
import { notesTitle } from '../lib/workflowOverwrites'

const props = defineProps({
  // The workflow file's steps ({id, kind, result_from, settings, ...}), in order.
  steps: { type: Array, default: () => [] },
  // The ids of the steps and new steps whose settings are changed and not in the workflow yet.
  unsaved: { type: Array, default: () => [] },
  // The tabs' words for each step (workflowTabs): id -> {detail, calibrates, ...}.
  details: { type: Object, default: () => ({}) },
  // id -> 'done' | 'stale' | 'not_run' | 'queued' | 'running' | 'failed' | 'cancelled'
  states: { type: Object, default: () => ({}) },
  // CA's status of each step ({best_cost, duration_s, ...}), by id.
  results: { type: Object, default: () => ({}) },
  // What CA's plan says of each step's values (workflowOverwrites.stepValueNotes): id ->
  // {replaced, differs}, each a list of lines, one per parameter.
  valueNotes: { type: Object, default: () => ({}) },
  // The workflow's target model (the file's `target`), for the model and target boxes.
  target: { type: Object, default: null },
  // The workflow's external figures (`external_figures`: {id, from, command, reads, writes}).
  figures: { type: Array, default: () => [] },
  // The step the open left tab's Run changes (or the new step it makes), or null.
  editing: { type: String, default: null },
  // The open left tab's name ("Calibration"), for the chip on that step and the placeholder.
  runTab: { type: String, default: null },
  // Whether that tab's Run makes a new step no box stands for yet: a dashed placeholder.
  nextRunNew: { type: Boolean, default: false },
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
  // Whether a run can start now (the panel's Run buttons' own test), for the right-click menu.
  canRun: { type: Boolean, default: false },
  // Whether a step can be renamed (the right-click menu's Rename).
  canRename: { type: Boolean, default: false },
})
const emit = defineEmits(['select', 'open', 'pick', 'key', 'new-step-instead', 'inspect', 'delete', 'copy', 'place', 'place-many', 'add-draft', 'choose-step',
  'name-column', 'shift-columns',
  'connect', 'edit-edge', 'select-draft', 'delete-draft', 'setup-sweep', 'open-target', 'edge',
  'figure', 'origin', 'refused', 'notice', 'run-only', 'run-from', 'rename', 'calibrate-reduction',
  // the settings kept for a step or new step put away: its id
  'discard-kept',
  // an arrow's Remove (its menu, or Delete on it selected): {source, target, keys}
  'remove-edge'])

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
  given: 'given', combine_from: 'combined', parts: 'part' }
// the keys an arrow drawn on the chart can be, so the ones that can be changed there
const DRAWN = ['fixed_from', 'priors_from', 'start_from', 'result_from', 'emulator_from',
  'sensitivity_from', 'params_for_id_from', 'combine_from', 'parts']
const LONG_WORDS = { ...SOURCE_WORDS, start_from: 'starts at', fixed_from: 'fixed from',
  priors_from: 'priors from', scale_from: 'scales', emulator_dir: 'on the emulator of',
  combine_from: 'combined into', parts: 'becomes a part of' }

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
  if (['calibration', 'combine', 'shared_fit'].includes(kind)) return 'cal'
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
  if (kind === 'calibration' || kind === 'shared_fit') return s.param_id_method ?? ''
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
  sweep: 'sweep', simulate: 'simulation', figure: 'figures', combine: 'chosen by cost',
  shared_fit: 'calibrated · shared fit' }

/** A shared fit part in words, for its chip's tooltip: its model and files. */
function partWords(part) {
  const model = part.model ? modelLabel(part.model, true) : 'the target'
  return `${part.id}: ${model}; ${part.obs_data ?? '—'}, ${part.params_for_id ?? '—'}`
}

/** How many points CA's sweep_range gives (`[min, max]` and `{min, max}` default to 5). */
function rangePoints(r) {
  if (Array.isArray(r)) return 5
  if (r?.values || r?.factors) return (r.values ?? []).length + (r.factors ?? []).length
  return r?.points ?? 5
}

/** A sweep's runs: every combination (grid), or each axis's points in turn. A `zip` group is
 * one axis (its members take the same number of values), counted where its first member is. */
function sweepRuns(sweep) {
  const later = new Set((sweep?.zip ?? []).flatMap((group) => group.slice(1)))
  const counts = Object.entries(sweep?.parameters ?? {}).filter(([name]) => !later.has(name))
    .map(([, r]) => rangePoints(r))
  if (!counts.length) return 1
  return sweep.design === 'one_at_a_time' ? counts.reduce((a, b) => a + b, 0)
    : counts.reduce((a, b) => a * b, 1)
}
// The step a run is on, scrolled into view as the run reaches it.
const runningStep = computed(() =>
  Object.keys(props.states).find((id) => props.states[id] === 'running') ?? null)
watch(runningStep, async (id) => {
  if (!id) return
  await nextTick()
  chart.value?.querySelector(`[data-node="${CSS.escape(id)}"]`)
    ?.scrollIntoView?.({ block: 'nearest', inline: 'nearest', behavior: 'smooth' })
})

// a step that has not run is set up: the workflow's Run runs it (a box not yet set up is a
// draft, which has no state)
const STATE_WORDS = { stale: 'stale', not_run: 'set up · not run', queued: 'queued', running: 'running',
  failed: 'failed', cancelled: 'cancelled' }

function tag(step) {
  const kind = kindOf(step)
  const n = (props.details[step.id]?.calibrates ?? []).length
  if (byHand(step)) {
    const n = (step.settings.param_reduction_options.parameters ?? []).length
    // which parameters a calibration fits, not their values (#517)
    return `${n} to calibrate · chosen by hand`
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
  if (kind === 'shared_fit') {
    // its parts are drawn as chips before these words
    const n = (step.tie ?? []).length
    return [n ? `${n} tied` : '', method(step)].filter(Boolean).join(' · ')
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

/** A step's error on one line: its first line, cut to fit the box (the title has all). */
function shortError(text) {
  const first = String(text).trim().split('\n')[0]
  return first.length > 60 ? `${first.slice(0, 57)}...` : first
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

const REPLACED_HEADING = 'A later step replaces values this step gives:'
const DIFFERS_HEADING = 'A step this one takes from, or that takes from it, runs with other values:'

function fileName(path) {
  return typeof path === 'string' ? path.split(/[\\/]/).pop() : ''
}

/** What a box is fitted to or run with, for its tooltip. */
function data(step) {
  const out = [`${step.id} (${kindOf(step)})`]
  if (step.obs_data) out.push(`obs_data: ${typeof step.obs_data === 'string' ? fileName(step.obs_data) : 'inline'}`)
  if (step.params_for_id) out.push(`params_for_id: ${typeof step.params_for_id === 'string' ? fileName(step.params_for_id) : 'inline'}`)
  if (step.description) out.push(step.description)
  if (props.results[step.id]?.error) out.push(`failed: ${props.results[step.id].error}`)
  if (props.results[step.id]?.warning) out.push(props.results[step.id].warning)
  const notes = props.valueNotes[step.id]
  if (notes?.replaced.length) out.push(notesTitle(REPLACED_HEADING, notes.replaced))
  if (notes?.differs.length) out.push(notesTitle(DIFFERS_HEADING, notes.differs))
  out.push('Click: select it. Double-click: open it, with its saved results. Drag onto another step: move it there.')
  return out.join('\n')
}

// -- layout ----------------------------------------------------------------------------
// Columns, left to right: the model; the steps merged into the target and what they take
// from, by what they take from (layoutSteps); the target the calibrated values merge into;
// the sweeps, simulations and figure steps (stepsAfterTarget); the external figures, each
// after what it reads.
const positions = computed(() => props.layout?.positions ?? {})
const pendingLinks = computed(() => props.layout?.links ?? [])
// the placeholder for the open tab's next run, when it makes a step no box stands for yet
const NEXT_RUN = '__next_run__'
const drafts = computed(() => [
  ...(props.layout?.drafts ?? []).map((d) =>
    ({ id: d.id, draft: true, ...(d.on_target ? { on_target: true } : {}),
       ...(d.model ? { draftModel: d.model } : {}), ...(d.action ? { action: d.action } : {}) })),
  ...(props.nextRunNew && props.runTab ? [{ id: NEXT_RUN, draft: true, placeholder: true }] : []),
])
/** The "+" chip's tooltip: where the open tab's Run puts a new step. */
const nextRunWords = computed(() => `Running from the ${props.runTab} tab makes this new step.`)
const chipTitle = computed(() =>
  `Running from the ${props.runTab} tab updates this step and reruns what follows it.`)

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
  if (step.action === 'shared_fit') return ['Fit calibrations together', 'not set up · draw calibrations to it']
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
  mainSteps.value.filter((s) => ['calibration', 'combine', 'shared_fit'].includes(kindOf(s))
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
    for (const e of [...fixedFromEntries(d, props.steps), ...(d.priors_from ?? [])]) {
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
      return k === 'draft' ? 'new step' : k.replaceAll('_', ' ')
    }))]
    const own = `Stage ${col - colOffset.value + 1} · ${words.join(', ')}`
    // a stage's name, by its column in the layout's numbering (every box of a drawn column has
    // the same one); a column of only boxes after the target has none
    const raw = byCol[col].map((c) => placed.value[c.id]?.raw).find((r) => r != null) ?? null
    const name = raw != null ? columnNames.value[String(raw)] : null
    return { col, raw, text: name || own, named: !!name,
      tip: `${name ? `${own}. ` : ''}${HEAD_TIPS.stage} Double-click to rename it.` }
  })
})

// -- naming a stage column: double-click its header, Enter keeps it, Escape leaves it ---------
const columnNames = computed(() => props.layout?.columns ?? {})
const namingCol = ref(null) // the drawn column whose name is being typed
const nameDraft = ref('')
let nameInput = null
function startNaming(h) {
  if (h.raw == null || props.busy) return
  namingCol.value = h.col
  nameDraft.value = h.named ? h.text : ''
  nextTick(() => {
    nameInput?.focus()
    nameInput?.select()
  })
}
function finishNaming(h, keep = true) {
  if (namingCol.value !== h.col) return
  namingCol.value = null
  const name = nameDraft.value.trim()
  if (keep && name !== (h.named ? h.text : '')) emit('name-column', { col: h.raw, name })
}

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
/** A box's tag: its origin, how many values, and how many of them a step calibrates or a uq
 * step estimates. */
function originTag(origin) {
  const n = origin.values.length
  const count = (key) => (origin.mark === 'to_calibrate' ? 0 : origin.values.filter((v) => v[key]?.length).length)
  const fitted = count('calibrated_by')
  const estimated = count('estimated_by')
  return `${ORIGIN_WORDS[origin.mark] ?? origin.mark} · ${n} value${n === 1 ? '' : 's'}${
    fitted ? ` · ${fitted} calibrated` : ''}${estimated ? ` · ${estimated} estimated` : ''}`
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

// The arrow lit: the one under the pointer, else the one whose detail is open (`active`);
// the arrow selected (a click on one drawn between steps) stays lit.
const hovered = ref(null)
function isLit(e) {
  if (isSelected(e)) return true
  if (hovered.value) return hovered.value === e.id
  const a = props.active
  return !!a && a.source === e.from && a.target === e.to && a.key === e.key
}
// the lit arrow is drawn last, so it is on top along its whole path
const drawOrder = computed(() => [...edges.value].sort((a, b) => Number(isLit(a)) - Number(isLit(b))))

const draftHelp = 'A new step: click it, then run a panel (a calibration, an analysis, a ' +
  'surrogate) to make it a step of that kind, with the arrows drawn to it. Drag it to move ' +
  'it; drag from its handle to draw an arrow from it.'
const placeholderHelp = computed(() => `Click to choose a step to add. ${nextRunWords.value}`)

const modelName = computed(() =>
  cellmlFile(props.target) || externalFile(props.target) || modelLabel(props.target) || 'the model',
)

// -- an arrow: a click or double-click shows what passes along it ---------------------------
// An arrow between steps opens the arrow dialog (what passes, change it, pass more:
// `edit-edge`); any other (from the model, into the target, to a figure) shows what passes.
function editable(e) {
  return DRAWN.includes(e.key) && (e.kind === 'step' || e.kind === 'pending')
}

// The arrow drawn between steps last clicked ({from, to}), lit: Delete removes it. Picking
// a box or the chart's empty space lets it go.
const selectedArrow = ref(null)
function isSelected(e) {
  const a = selectedArrow.value
  return !!a && !e.folded && editable(e) && a.from === e.from && a.to === e.to
}
/** What the arrow from -> to passes that was drawn on the chart: its keys, pending or not. */
function arrowKeys(from, to) {
  const keys = links.value.filter((e) => e.from === from && e.to === to && !e.folded && editable(e))
    .map((e) => e.key)
  return [...new Set(keys)]
}
// an arrow taken away (removed, or a step at an end deleted) is no longer selected
watch(links, () => {
  const a = selectedArrow.value
  if (a && !arrowKeys(a.from, a.to).length) selectedArrow.value = null
})

function editEdge(e) {
  emit('edit-edge', { source: e.from, target: e.to, key: e.key, pending: e.kind === 'pending' })
}
/** Remove the arrow from -> to: everything drawn along it, once confirmed (the host asks). */
function removeArrow(from, to) {
  const keys = arrowKeys(from, to)
  if (!keys.length || props.busy) return
  emit('remove-edge', { source: from, target: to, keys })
}

function onEdgeClick(e) {
  // an arrow to or from a folded column stands for several: show the steps to choose one
  if (e.folded) return
  if (editable(e)) {
    selectedArrow.value = { from: e.from, to: e.to }
    return
  }
  selectedArrow.value = null
  if (e.kind === 'origin') emit('origin', e.from.replace(/^origin:/, ''))
  else emit('edge', { source: e.from, target: e.to, key: e.key, files: e.files ?? null })
}

function onEdgeDblclick(e) {
  if (!e.folded && editable(e)) editEdge(e)
  else onEdgeClick(e)
}

/** Delete or Backspace on the selected arrow removes it (not while typing, nor in a dialog). */
function onArrowKey(event) {
  if (!selectedArrow.value || menu.value || (event.key !== 'Delete' && event.key !== 'Backspace')) return
  const el = event.target
  if (el?.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el?.tagName)
      || el?.closest?.('[role="dialog"]')) return
  event.preventDefault()
  removeArrow(selectedArrow.value.from, selectedArrow.value.to)
}
onMounted(() => window.addEventListener('keydown', onArrowKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onArrowKey))

// -- moving a box: drag it; it goes to the column and row it is dropped in ---------------
const chart = ref(null)
const moving = ref(null) // {id, x, y, dx, dy, moved, pointer} while a box is held
let justMoved = false

/** A pointer's place on the chart, in chart units whatever the zoom. */
function chartPoint(event) {
  const r = chart.value.getBoundingClientRect()
  return { x: (event.clientX - r.left) / scale.value, y: (event.clientY - r.top) / scale.value }
}

function onBoxDown(event, id) {
  if (event.button !== 0 || props.busy || id === NEXT_RUN
      || event.target.closest('.wf-delete, .wf-calibrate, .wf-port, .wf-tab-chip')) return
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
  // in an empty column there is no box to put a bar beside: a ghost box where it lands
  return { kind: 'cell', col, row, bar, index: i, empty: !others.length }
}

const dropping = ref(null) // the zone under a drag, while one is on
const dragOn = computed(() => !!dropping.value || !!(moving.value?.moved))
// the pointer while a drag is on (chart coordinates), for the label that follows it
const dropAt = ref(null)
// the kind of new step being dragged in ('new', 'model' or an action), read from its drag types
const dragKind = ref('new')

/** The layout a drop is planned against (lib/workflowDrop). */
const dropCtx = computed(() => ({ main: mainSteps.value, placed: placed.value, steps: props.steps,
  links: pendingLinks.value, stepCols: stepCols.value }))
/** What releasing here does: the same plan the drop then carries out. */
const dropPlan = computed(() => {
  if (!dropping.value) return null
  const m = moving.value
  return planDrop(dropping.value, m?.moved ? { id: m.id } : { kind: dragKind.value }, dropCtx.value)
})
/** Emit what a plan says: a refusal, or its event with the notice beside it. */
function carryOut(plan) {
  if (!plan.ok) {
    emit('refused', plan.reason)
    return
  }
  if (plan.notice && plan.event !== 'add-draft') emit('notice', plan.notice)
  // a new stage: the names of the columns it pushes on go with them
  if (plan.action === 'new-stage' && plan.fromRaw != null
    && Object.keys(columnNames.value).some((k) => Number(k) >= plan.fromRaw)) {
    emit('shift-columns', plan.fromRaw)
  }
  emit(plan.event, plan.payload)
  if (plan.notice && plan.event === 'add-draft') emit('notice', plan.notice)
}

function finishMove() {
  const m = moving.value
  moving.value = null
  dropping.value = null
  dropAt.value = null
  if (!m?.moved) return
  justMoved = true
  const box = byId.value[m.id]
  const zone = zoneAt(box.x + m.dx + W / 2, box.y + m.dy + H / 2, m.id)
  carryOut(planDrop(zone, { id: m.id }, dropCtx.value))
}

// -- New step dragged in from its button ----------------------------------------------------
const NEW_STEP_TYPE = 'application/x-cuflynx-new-step'
// the step prep box also sets `${KIND_TYPE}<kind>`, so a drag says what it is before the drop
const KIND_TYPE = 'application/x-cuflynx-new-step-kind-'

function isNewStep(event) {
  return [...(event.dataTransfer?.types ?? [])].includes(NEW_STEP_TYPE)
}
/** The kind of new step a drag carries ('new', 'model' or an action), from its extra drag
 * type: the data itself cannot be read until the drop. */
function kindDragged(event) {
  const t = [...(event.dataTransfer?.types ?? [])].find((x) => x.startsWith(KIND_TYPE))
  return t ? t.slice(KIND_TYPE.length) : 'new'
}
function onDragOverNew(event) {
  if (!isNewStep(event) || props.busy) return
  event.preventDefault()
  const p = chartPoint(event)
  dragKind.value = kindDragged(event)
  dropAt.value = p
  dropping.value = zoneAt(p.x, p.y)
}
function onDragLeaveNew(event) {
  if (!chart.value?.contains(event.relatedTarget)) {
    dropping.value = null
    dropAt.value = null
  }
}
function onDropNew(event) {
  if (!isNewStep(event) || props.busy) return
  event.preventDefault()
  const p = chartPoint(event)
  const zone = zoneAt(p.x, p.y)
  dropping.value = null
  dropAt.value = null
  // what was dragged: a model box or an action box from the step prep box, else a plain
  // new step
  let what = {}
  try {
    what = JSON.parse(event.dataTransfer.getData(NEW_STEP_TYPE) || '{}') ?? {}
  } catch {
    what = {}
  }
  carryOut(planDrop(zone, { model: what.model, action: what.action }, dropCtx.value))
}

// The step box last clicked, outlined. A click only selects: opening (a double-click, which
// also fires two clicks) is what loads a step, so a click loads nothing.
const picked = ref(null)

// "?" beside the zoom: how to use the chart, until a click elsewhere
const helpOpen = ref(false)
const helpButton = ref(null)
const helpPanel = ref(null)
function onHelpOutside(event) {
  if (helpOpen.value && !helpPanel.value?.contains(event.target)
      && !helpButton.value?.contains(event.target)) helpOpen.value = false
}
onMounted(() => document.addEventListener('pointerdown', onHelpOutside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onHelpOutside))

// The colour key's categories this chart draws (WorkflowKey shows only these): the boxes'
// colours, folded or not, the origin boxes', the model's, and a failed step's mark.
const keyCategories = computed(() => {
  const on = new Set()
  for (const b of boxes.value) {
    on.add(classOf(b.step))
    if (isFailed(b.step)) on.add('failed')
  }
  for (const ob of originBoxes.value) on.add(ORIGIN_CLASS[ob.origin.mark] ?? 'analysis')
  if (modelBox.value) on.add('inherited')
  if (props.runTab && props.steps.some((st) => st.id === props.editing)) on.add('tab')
  if (props.runTab && boxes.value.some((b) => b.step.placeholder
      || (b.step.draft && b.step.id === props.editing))) on.add('next')
  return [...on].sort()
})
watch(keyCategories, (ks) => emit('key', ks), { immediate: true })

/** A click on a box selects it, unless the box was just moved. */
function onBoxClick(step) {
  if (justMoved) {
    justMoved = false
    return
  }
  if (step.placeholder) {
    emit('choose-step')
    return
  }
  selectedArrow.value = null
  if (step.draft) {
    openBox(step)
  } else {
    picked.value = step.id
    emit('pick', step.id)
  }
}

/** A new step's click, and the right-click menu's Edit settings / Configure: its settings. */
function openBox(step) {
  // a new step after the target is set up in its form; another is made by the next run
  if (step.draft && step.on_target && !step.action) emit('setup-sweep', step.id)
  else emit(step.draft ? 'select-draft' : 'select', step.id)
}

/** The value notes' strip: the box's width, across its top edge, the chips at its right. */
function notesStyle(b) {
  const { left, top } = boxStyle(b)
  return { left, top, width: `${W}px` }
}

function boxStyle(b) {
  const m = moving.value
  const dx = m?.id === b.step.id ? m.dx : 0
  const dy = m?.id === b.step.id ? m.dy : 0
  return { left: `${b.x + dx}px`, top: `${b.y + dy}px`, width: `${W}px`, height: `${H}px` }
}

/** Whether a step failed: its state, or an error kept from its last run. */
function isFailed(step) {
  return !step.draft && (props.states[step.id] === 'failed' || !!props.results[step.id]?.error)
}

/** The open tab's chip: in the box's bottom-right corner, moving with it. */
function chipStyle(b) {
  const st = boxStyle(b)
  return { left: `${parseFloat(st.left) + W}px`, top: `${parseFloat(st.top) + H}px` }
}

/** A failed step's badge: centred on its box's top-right corner (outside the box, which clips). */
function failedBadgeStyle(left, top) {
  return { left: `${parseFloat(left) + W}px`, top: `${parseFloat(top)}px` }
}

/** A box's handle: centred on its outer right edge, half way down -- where an arrow starts. */
const PORT = 14
function portStyle(b) {
  const box = boxStyle(b)
  return {
    left: `${parseFloat(box.left) + W - PORT / 2}px`,
    top: `${parseFloat(box.top) + H / 2 - PORT / 2}px`,
    width: `${PORT}px`,
    height: `${PORT}px`,
  }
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
  const id = el?.closest?.('[data-node]')?.getAttribute('data-node') ?? null
  return id === NEXT_RUN ? null : id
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
  if (event.button !== 0 || event.target.closest('.wf-node, .wf-hit, .wf-figure, .wf-origin, .wf-port, .wf-summary, .wf-fold, .wf-box.target')) return
  selectedArrow.value = null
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
      dropAt.value = p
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
// -- zoom: the chart is drawn at `scale`; Fit shows all of it, and it fits itself on opening
// and whenever a step comes or goes (#458) ------------------------------------------------
const MIN_SCALE = 0.3
const MAX_SCALE = 2
const scale = ref(1)
const zoomPercent = computed(() => `${Math.round(scale.value * 100)}%`)
/** Below this, text at its own size is unreadable: each box shows its name only, drawn
    larger by 1 / scale (`--wf-scale`) so it stays legible on screen. */
const FAR_SCALE = 0.6
const far = computed(() => scale.value < FAR_SCALE)
function clampScale(s) {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, s))
}
/** Where the chart drawn at `s` starts in the pane: centred (by .wf-sizer's auto margins)
    along an axis it is shorter than the pane on, else at 0. */
function inset(el, s) {
  return { x: Math.max(0, (el.clientWidth - width.value * s) / 2),
           y: Math.max(0, (el.clientHeight - height.value * s) / 2) }
}
/** Zoom to `next`, keeping the chart point under (cx, cy) -- pan-relative pixels -- in place. */
function zoomTo(next, cx, cy) {
  const el = pan.value
  const s = clampScale(next)
  if (!el) {
    scale.value = s
    return
  }
  const x = cx ?? el.clientWidth / 2
  const y = cy ?? el.clientHeight / 2
  const from = inset(el, scale.value)
  const px = (el.scrollLeft + x - from.x) / scale.value
  const py = (el.scrollTop + y - from.y) / scale.value
  scale.value = s
  const to = inset(el, s)
  const scroll = () => {
    el.scrollLeft = px * s + to.x - x
    el.scrollTop = py * s + to.y - y
  }
  scroll()
  // once the sizer has its new size: zooming in, the old one would clamp the scroll
  nextTick(scroll)
}
/** Fit: the whole chart in view and centred, as large as the pane allows (within the zoom's
    limits), so a small chart is zoomed in to fill the pane. */
function fit() {
  const el = pan.value
  if (!el?.clientWidth || !el?.clientHeight) return // not laid out (hidden, or jsdom)
  scale.value = clampScale(Math.min(el.clientWidth / width.value, el.clientHeight / height.value))
  const home = () => {
    el.scrollLeft = 0
    el.scrollTop = 0
  }
  home()
  nextTick(home)
}
function zoomBy(factor) {
  zoomTo(scale.value * factor)
}
/** Ctrl/⌘ + wheel (and a trackpad pinch, which arrives as one) zooms about the pointer; a
    plain wheel or two-finger scroll pans the chart, both ways (Shift turns a wheel sideways). */
function onWheel(event) {
  event.preventDefault()
  const el = pan.value
  if (event.ctrlKey || event.metaKey) {
    const r = el.getBoundingClientRect()
    zoomTo(scale.value * Math.exp(-event.deltaY * 0.002), event.clientX - r.left, event.clientY - r.top)
    return
  }
  const k = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? el.clientHeight : 1
  const [dx, dy] = event.shiftKey && !event.deltaX ? [event.deltaY, 0] : [event.deltaX, event.deltaY]
  el.scrollLeft += dx * k
  el.scrollTop += dy * k
}
onMounted(() => nextTick(fit))
watch(
  () => boxes.value.map((b) => b.step.id).sort().join('\n'),
  () => nextTick(fit),
)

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

// -- the right-click menu: on a step, a new step, or empty space in a column ---------------
// Drawn here rather than with PrimeVue's ContextMenu, which needs matchMedia and a portal
// that jsdom does not give the tests.
const wrap = ref(null)
const menuEl = ref(null)
const menu = ref(null) // {x, y, items: [{id, label, icon, disabled, act}]} while open

const ADD_WORDS = { cell: 'Add a step to this column', gap: 'Add a step in a new column here',
  after: 'Add a simulation of the target' }

const UNSAVED_TITLE = 'Settings changed here are not in the workflow yet: they are written when '
  + 'the step runs, and lost when the page is reloaded'
const boxTitle = (step) => (props.unsaved.includes(step.id) ? `${UNSAVED_TITLE}\n\n` : '')
  + (step.placeholder ? placeholderHelp.value : step.draft ? draftHelp : data(step))
const discardItem = (id) => (props.unsaved.includes(id) ? [{ id: 'discard',
  label: 'Discard unsaved settings', icon: 'pi pi-undo', act: () => emit('discard-kept', id) }] : [])

function menuItems(event) {
  const id = event.target.closest?.('[data-node]')?.getAttribute('data-node')
  const step = id ? byId.value[id]?.step : null
  if (step?.placeholder) return []
  if (step?.draft) {
    return [
      { id: 'configure', label: 'Configure', icon: 'pi pi-cog', act: () => openBox(step) },
      ...discardItem(step.id),
      { id: 'delete', label: 'Delete', icon: 'pi pi-trash', danger: true, disabled: props.busy,
        act: () => emit('delete-draft', step.id) },
    ]
  }
  if (step) {
    const noRun = props.busy || !props.canRun
    return [
      { id: 'edit', label: 'Edit settings', icon: 'pi pi-pencil', act: () => openBox(step) },
      ...discardItem(step.id),
      ...(kindOf(step) === 'reduction' ? [{ id: 'calibrate', label: 'Calibrate these',
        icon: 'pi pi-arrow-right', disabled: props.busy,
        title: 'A calibration box right of it, fitting only the parameters it keeps',
        act: () => emit('calibrate-reduction', step.id) }] : []),
      { id: 'run-only', label: 'Run only this step', icon: 'pi pi-play', disabled: noRun,
        act: () => emit('run-only', step.id) },
      { id: 'run-from', label: 'Run from here', icon: 'pi pi-forward', disabled: noRun,
        title: 'Rerun it and every step after it', act: () => emit('run-from', step.id) },
      { id: 'inspect', label: 'Inspect', icon: 'pi pi-search', act: () => emit('inspect', step.id) },
      { id: 'copy', label: 'Copy', icon: 'pi pi-copy', disabled: props.busy,
        title: 'The copy goes right below it, with its own obs_data and params_for_id (also Ctrl+C, Ctrl+V)',
        act: () => emit('copy', step.id) },
      ...(props.canRename ? [{ id: 'rename', label: 'Rename', icon: 'pi pi-tag',
        disabled: props.busy, act: () => emit('rename', step.id) }] : []),
      { id: 'delete', label: 'Delete', icon: 'pi pi-trash', danger: true, disabled: props.busy,
        act: () => emit('delete', step.id) },
    ]
  }
  // an arrow drawn between steps: change it, or remove it (it is selected, so it is lit)
  const hit = event.target.closest?.('.wf-hit')
  const edge = hit ? edges.value.find((e) => e.id === hit.getAttribute('data-edge')) : null
  if (edge) {
    if (edge.folded || !editable(edge)) return []
    selectedArrow.value = { from: edge.from, to: edge.to }
    return [
      { id: 'edit-arrow', label: 'Edit…', icon: 'pi pi-pencil', act: () => editEdge(edge) },
      { id: 'remove-arrow', label: 'Remove', icon: 'pi pi-trash', danger: true, disabled: props.busy,
        title: 'Stop passing everything along this arrow', act: () => removeArrow(edge.from, edge.to) },
    ]
  }
  // another box has its own clicks; empty space adds a step where a drop would
  if (event.target.closest?.('.wf-box, .wf-hit, .wf-port')) return []
  const p = chartPoint(event)
  const zone = zoneAt(p.x, p.y)
  return [{ id: 'add', label: ADD_WORDS[zone.kind], icon: 'pi pi-plus', disabled: props.busy,
    act: () => carryOut(planDrop(zone, {}, dropCtx.value)) }]
}

function onContextMenu(event) {
  const items = menuItems(event)
  if (!items.length) {
    closeMenu()
    return
  }
  const r = wrap.value.getBoundingClientRect()
  menu.value = { x: event.clientX - r.left, y: event.clientY - r.top, items }
  window.addEventListener('pointerdown', onAwayDown, true)
  window.addEventListener('keydown', onMenuKey, true)
  nextTick(() => menuEl.value?.querySelector('button:not([disabled])')?.focus())
}

function closeMenu() {
  menu.value = null
  window.removeEventListener('pointerdown', onAwayDown, true)
  window.removeEventListener('keydown', onMenuKey, true)
}

function onAwayDown(event) {
  if (!menuEl.value?.contains(event.target)) closeMenu()
}

function onMenuKey(event) {
  if (event.key === 'Escape') closeMenu()
}

/** The chip's menu, under the chip: a new step instead, or the step's settings. */
function onChip(event, step) {
  const r = wrap.value.getBoundingClientRect()
  const c = event.currentTarget.getBoundingClientRect()
  menu.value = { x: c.left - r.left, y: c.bottom - r.top + 2, items: [
    { id: 'new-step-instead', label: 'Make a new step instead', icon: 'pi pi-plus',
      disabled: props.busy, act: () => emit('new-step-instead') },
    { id: 'open-settings', label: 'Open its settings', icon: 'pi pi-cog', act: () => openBox(step) },
  ] }
  window.addEventListener('pointerdown', onAwayDown, true)
  window.addEventListener('keydown', onMenuKey, true)
  nextTick(() => menuEl.value?.querySelector('button:not([disabled])')?.focus())
}

function choose(item) {
  if (item.disabled) return
  closeMenu()
  item.act()
}

onBeforeUnmount(closeMenu)
</script>

<template>
  <div ref="wrap" class="wf-chart-wrap" data-testid="workflow-diagram">
    <!-- one row above the chart, not in its header row (there they covered the last column's
         header, and were scaled with the chart): the host's tools for the picked step on the
         left; folding, zoom and how to use the chart on the right -->
    <div class="wf-chart-bar">
      <div class="wf-chart-bar-host"><slot name="bar" /></div>
      <div v-if="Object.keys(foldKeys).length" class="wf-fold-all">
        <button type="button" class="wf-fold" data-testid="workflow-fold-all"
                title="Fold every column of two boxes or more into one box" @click.stop="foldAll">Collapse all</button>
        ·
        <button type="button" class="wf-fold" data-testid="workflow-unfold-all"
                title="Show every folded column's boxes" @click.stop="unfoldAll">Expand all</button>
      </div>
      <div class="wf-zoom" role="toolbar" aria-label="Zoom">
        <button type="button" title="Zoom out" aria-label="Zoom out"
          data-testid="workflow-zoom-out" @click="zoomBy(1 / 1.2)"><i class="pi pi-minus" /></button>
        <button type="button" class="wf-zoom-pct" title="Actual size" data-testid="workflow-zoom-reset"
          @click="zoomTo(1)">{{ zoomPercent }}</button>
        <button type="button" title="Zoom in" aria-label="Zoom in"
          data-testid="workflow-zoom-in" @click="zoomBy(1.2)"><i class="pi pi-plus" /></button>
        <button type="button" class="wf-zoom-fit" title="Show the whole workflow" data-testid="workflow-zoom-fit"
          @click="fit"><svg class="wf-fit-icon" width="14" height="14" viewBox="0 0 14 14" fill="none"
            stroke="currentColor" stroke-width="1.6" aria-hidden="true">
            <path d="M1 5V1h4M9 1h4v4M13 9v4H9M5 13H1V9" /></svg> Fit</button>
        <button
          ref="helpButton"
          type="button"
          class="wf-help-toggle"
          title="How to use the workflow"
          aria-label="How to use the workflow"
          :aria-expanded="helpOpen"
          data-testid="workflow-help-toggle"
          @click="helpOpen = !helpOpen"
        ><i class="pi pi-question-circle" /></button>
      </div>
      <div v-if="helpOpen" ref="helpPanel" class="wf-help-pop" role="note" data-testid="workflow-help">
        <ul>
          <li>Drag or scroll the workflow to move along it; Ctrl/⌘ + scroll, a pinch or the buttons zoom.</li>
          <li>Click a step to select it; double-click to open it and see its results (Details there changes its settings).</li>
          <li>Drag a step to move it; drag from its right-hand handle onto another to draw an arrow.</li>
          <li>Click an arrow to select it, double-click it to change what it passes; right-click it, or press Delete on it selected, to remove it.</li>
          <li>Right-click a step to run, copy, rename or delete it, or empty space in a column to add a step.</li>
          <li>Double-click a stage's name to rename it.</li>
        </ul>
      </div>
    </div>
    <!-- the chart's canvas: it fills the room left, and the host's overlay (the colour key)
         sits in its corner rather than over a strip of the chart -->
    <div class="wf-stage">
    <div
      ref="pan"
      class="wf-pan"
      :class="{ panning: !!panning }"
      title="Drag to move along the workflow"
      data-testid="workflow-pan"
      @pointerdown="onPanStart"
      @pointermove="onPanMove"
      @pointerup="onPanEnd"
      @pointercancel="onPanEnd"
      @dragover="onDragOverNew"
      @dragleave="onDragLeaveNew"
      @drop="onDropNew"
      @wheel="onWheel"
      @contextmenu.prevent="onContextMenu"
      @scroll="closeMenu"
    >
    <!-- the scaled chart's size, so the pane scrolls over exactly what is drawn -->
    <div class="wf-sizer" :style="{ width: `${width * scale}px`, height: `${height * scale}px` }">
    <div
      ref="chart"
      class="wf-chart"
      :class="{ 'wf-far': far }"
      :style="{ width: `${width}px`, height: `${height}px`, transform: `scale(${scale})`, '--wf-scale': scale }"
      data-testid="workflow-chart"
    >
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
          :class="{ nameable: h.raw != null }"
          :style="{ left: `${colX(h.col)}px`, maxWidth: `${W}px` }"
          :title="h.tip"
          :data-testid="`workflow-col-head-${h.col}`"
          @pointerdown="h.raw != null && $event.stopPropagation()"
          @dblclick.stop="startNaming(h)"
        ><button
          v-if="foldKeys[h.col] != null"
          type="button"
          class="wf-fold"
          :title="foldedCols[h.col] ? 'Show this column\'s boxes' : 'Fold this column into one box'"
          :aria-label="foldedCols[h.col] ? 'Expand column' : 'Collapse column'"
          :data-testid="`workflow-col-fold-${h.col}`"
          @click.stop="toggleFold(h.col)"
        ><i class="pi" :class="foldedCols[h.col] ? 'pi-chevron-right' : 'pi-chevron-down'" /></button><input
          v-if="namingCol === h.col"
          :ref="(el) => { if (el) nameInput = el }"
          v-model="nameDraft"
          class="wf-col-name"
          maxlength="60"
          :placeholder="h.named ? '' : h.text"
          aria-label="Stage name"
          :data-testid="`workflow-col-name-${h.col}`"
          @keydown.enter.prevent="finishNaming(h)"
          @keydown.esc.prevent="finishNaming(h, false)"
          @blur="finishNaming(h)"
          @pointerdown.stop
        ><template v-else>{{ h.text }}</template></div>
      </div>
      <!-- the column under a drag, lit under its boxes, with its stage's name -->
      <div
        v-if="dragOn && dropping?.kind === 'cell'"
        class="wf-drop-col"
        :class="{ refused: dropPlan && !dropPlan.ok }"
        :style="{ left: `${colX(colOffset + dropping.col)}px`, width: `${W}px`, height: `${height}px` }"
        data-testid="workflow-drop-col"
      ><span>{{ stageName(dropping.col) }}</span></div>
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
            :data-edge="e.id"
            @mouseenter="hovered = e.id"
            @mouseleave="hovered = null"
            @click.stop="onEdgeClick(e)"
            @dblclick.stop="onEdgeDblclick(e)"
          >
            <title v-if="e.folded">{{ e.from }} → {{ e.to }}: arrows to or from a folded stage. Click its box to show them.</title>
            <title v-else>{{ e.from }} → {{ e.to }}: {{ LONG_WORDS[e.key] ?? e.key }}.{{ e.kind === 'pending' ? ' Waiting for the new step to run.' : '' }}{{ editable(e) ? ' Click to select it, double-click to change it; right-click or Delete removes it.' : (e.kind === 'pending' ? '' : ' Click to see what passes.') }}</title>
          </path>
        </g>
      </svg>

      <div
        v-if="modelBox"
        class="wf-box inherited"
        :style="{ left: `${modelBox.x}px`, top: `${modelBox.y}px`, width: `${W}px`, height: `${H}px` }"
        data-testid="workflow-node-model"
      >
        <div class="wf-row1"><strong class="wf-id">Model</strong></div>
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
          v.use ? ` (${v.use})` : `${
            v.calibrated_by?.length ? ` (calibrated in ${v.calibrated_by.join(', ')})` : ''}${
            v.estimated_by?.length ? ` (estimated in ${v.estimated_by.join(', ')})` : ''}`}`).join('\n')"
        :data-testid="`workflow-origin-${ob.origin.mark}`"
        @click="emit('origin', ob.origin.id)"
      >
        <div class="wf-row1"><strong class="wf-id">{{ ob.origin.title }}</strong></div>
        <div class="wf-row2"><span class="wf-detail">{{ ob.origin.values.map((v) => v.name).join(', ') }}</span></div>
        <div class="wf-tag">{{ originTag(ob.origin) }}</div>
      </div>

      <template v-for="sb in summaries" :key="sb.id">
      <div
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
      <span
        v-if="sb.worst === 'failed'"
        class="wf-failed-badge"
        :style="failedBadgeStyle(sb.x, sb.y)"
        title="a step in this column failed"
        :data-testid="`workflow-col-failed-${sb.col}`"
      >!</span>
      </template>

      <template v-for="b in shownBoxes" :key="b.step.id">
      <div
        class="wf-box wf-node"
        :class="[classOf(b.step), {
          editing: b.step.id === editing,
          picked: b.step.id === picked,
          running: !b.step.draft && states[b.step.id] === 'running',
          doomed: doomed.includes(b.step.id),
          moving: moving?.id === b.step.id && moving.moved,
          over: drawing && drawing.over === b.step.id && drawing.source !== b.step.id && !drawing.blocked,
          blocked: drawing && drawing.over === b.step.id && drawing.blocked,
          'set-action': b.step.action === 'set',
          failed: isFailed(b.step),
        }]"
        :style="boxStyle(b)"
        :title="boxTitle(b.step)"
        :data-node="b.step.id"
        :data-testid="`workflow-node-${b.step.id}`"
        @pointerdown="onBoxDown($event, b.step.id)"
        @click="onBoxClick(b.step)"
        @dblclick="b.step.draft ? (b.step.on_target && !b.step.action && emit('setup-sweep', b.step.id)) : emit('open', b.step.id)"
      >
        <template v-if="b.step.placeholder">
          <div class="wf-row1"><strong class="wf-id">New step</strong></div>
        </template>
        <template v-else-if="b.step.draft">
          <div class="wf-row1">
            <strong class="wf-id">{{ b.step.id }}</strong>
            <button
              class="wf-delete pi pi-trash"
              type="button"
              title="Take this new step off the workflow"
              :disabled="busy"
              :data-testid="`workflow-delete-${b.step.id}`"
              @click.stop="emit('delete-draft', b.step.id)"
              @dblclick.stop
            />
          </div>
          <div class="wf-row2">
            <span class="wf-detail">{{ draftWords(b.step)[0] }}</span>
          </div>
          <div class="wf-tag">{{ draftWords(b.step)[1] }}</div>
        </template>
        <template v-else>
        <div class="wf-row1">
          <i
            v-if="STATE_ICONS[states[b.step.id]]"
            :class="['wf-mark', 'pi', STATE_ICONS[states[b.step.id]]]"
            :data-state="states[b.step.id]"
            :data-testid="`workflow-mark-${b.step.id}`"
          />
          <span v-else class="wf-dot" :data-state="states[b.step.id] ?? 'not_run'" />
          <strong class="wf-id">{{ b.step.id }}</strong>
          <span class="wf-num">{{ cost(b.step) }}</span>
        </div>
        <div class="wf-row2">
          <span v-if="kindOf(b.step) === 'shared_fit'" class="wf-parts" :data-testid="`workflow-parts-${b.step.id}`">
            <span
              v-for="p in b.step.parts ?? []"
              :key="p.id"
              class="wf-part"
              :title="partWords(p)"
              :data-testid="`workflow-part-${b.step.id}-${p.id}`"
            >{{ p.id }}</span>
          </span>
          <span class="wf-detail">{{ line2(b.step) }}</span>
          <span class="wf-num">{{ time(b.step) }}</span>
        </div>
        <div class="wf-tag">
          {{ tag(b.step) }}
          <span v-if="STATE_WORDS[states[b.step.id]]" class="wf-state">
            · {{ STATE_WORDS[states[b.step.id]] }}</span>
          <span
            v-if="results[b.step.id]?.warning"
            class="wf-badge warn"
            :title="results[b.step.id].warning"
            :data-testid="`workflow-step-warning-${b.step.id}`"
          >⚠ {{ results[b.step.id].warning.split(' ')[0] }}</span>
          <button
            v-if="kindOf(b.step) === 'reduction'"
            class="wf-calibrate"
            type="button"
            title="A calibration box right of it, fitting only the parameters it keeps"
            :disabled="busy"
            :data-testid="`workflow-calibrate-${b.step.id}`"
            @pointerdown.stop
            @click.stop="emit('calibrate-reduction', b.step.id)"
            @dblclick.stop
          >Calibrate these →</button>
          <span v-if="doomed.includes(b.step.id)" class="wf-badge danger" title="a delete waiting for a confirmation would delete it">deleted?</span>
        </div>
        <div
          v-if="results[b.step.id]?.error"
          class="wf-error"
          :title="results[b.step.id].error"
          :data-testid="`workflow-step-error-${b.step.id}`"
        >{{ shortError(results[b.step.id].error) }}</div>
        </template>
      </div>
      <!-- beside the box, not in it: the box clips its text, and the handle sits on its edge -->
      <!-- over the box's bottom-right corner, inside it so it touches no neighbour (the box
           itself clips, and hides its tag zoomed out): ✎ the step the open tab's Run changes,
           + the new step it makes; the tab is named in the tooltip -->
      <button
        v-if="b.step.id === editing && runTab && !b.step.draft"
        type="button"
        class="wf-tab-chip"
        :style="chipStyle(b)"
        :title="chipTitle"
        aria-haspopup="menu"
        :data-testid="`workflow-tab-chip-${b.step.id}`"
        @pointerdown.stop
        @click.stop="onChip($event, b.step)"
        @dblclick.stop
      >✎</button>
      <span
        v-else-if="runTab && (b.step.placeholder || b.step.id === editing)"
        class="wf-tab-chip wf-tab-label"
        :style="chipStyle(b)"
        :title="nextRunWords"
        aria-label="New step"
        data-testid="workflow-next-run-label"
      >+</span>
      <span
        v-if="!b.step.placeholder"
        class="wf-port"
        title="Drag to another step to pass results"
        :style="portStyle(b)"
        :data-node="b.step.id"
        :data-testid="`workflow-port-${b.step.id}`"
        @pointerdown.stop="onPortDown($event, b.step.id)"
      />
      <span
        v-if="isFailed(b.step)"
        class="wf-failed-badge"
        :style="failedBadgeStyle(boxStyle(b).left, boxStyle(b).top)"
        :title="results[b.step.id]?.error ?? 'this step failed'"
        :data-testid="`workflow-failed-${b.step.id}`"
      >!</span>
      <!-- on the box's top edge at every zoom (the box hides its tag zoomed out); its tooltip
           is the box's -->
      <span
        v-if="unsaved.includes(b.step.id)"
        class="wf-unsaved"
        :style="{ left: boxStyle(b).left, top: boxStyle(b).top }"
        :data-testid="`workflow-unsaved-${b.step.id}`"
      >unsaved</span>
      <!-- across the box's top edge, beside it like the port: the box clips its text -->
      <div v-if="valueNotes[b.step.id]" class="wf-notes" :style="notesStyle(b)">
        <span
          v-if="valueNotes[b.step.id].replaced.length"
          class="wf-badge replaced"
          :title="notesTitle(REPLACED_HEADING, valueNotes[b.step.id].replaced)"
          :data-testid="`workflow-step-replaced-${b.step.id}`"
        >↻ {{ valueNotes[b.step.id].replaced.length }} replaced later</span>
        <span
          v-if="valueNotes[b.step.id].differs.length"
          class="wf-badge warn"
          :title="notesTitle(DIFFERS_HEADING, valueNotes[b.step.id].differs)"
          :data-testid="`workflow-step-differs-${b.step.id}`"
        >≠ {{ valueNotes[b.step.id].differs.length }} {{ valueNotes[b.step.id].differs.length === 1 ? 'value differs' : 'values differ' }}</span>
      </div>
      </template>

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

      <!-- where a dragged box or new step can go, each zone saying what a drop there does:
           every gap faintly, the one under it strongly (red where a drop is refused); the
           column under it with its stage and a ghost box where it would land; after the
           target; and a label at the pointer saying what releasing does -->
      <template v-if="dragOn">
        <div
          v-for="z in gaps"
          :key="`gap-${z.g}`"
          class="wf-drop-gap"
          :class="{ on: dropping?.kind === 'gap' && dropping.g === z.g,
                    refused: dropping?.kind === 'gap' && dropping.g === z.g && dropPlan && !dropPlan.ok }"
          :style="{ left: `${z.x}px`, width: `${z.w}px`, height: `${height}px` }"
          :title="'A new stage here'"
          :data-testid="`workflow-drop-gap-${z.g}`"
        ><span class="wf-drop-text">New stage here<small>later stages shift right</small></span></div>
        <div
          v-if="afterX != null"
          class="wf-drop-after"
          :class="{ on: dropping?.kind === 'after', refused: dropping?.kind === 'after' && dropPlan && !dropPlan.ok }"
          :style="{ left: `${afterX}px`, width: `${Math.max(W, width - afterX)}px`, height: `${height}px` }"
          data-testid="workflow-drop-after"
        ><span>After the target: simulations and figures only</span></div>
        <div
          v-if="dropping?.kind === 'cell' && dropping.empty"
          class="wf-drop-ghost"
          :class="{ refused: dropPlan && !dropPlan.ok }"
          :style="{ left: `${colX(colOffset + dropping.col)}px`, top: `${(height - H) / 2}px`, width: `${W}px`, height: `${H}px` }"
          data-testid="workflow-drop-cell"
        />
        <div
          v-else-if="dropping?.kind === 'cell'"
          class="wf-drop-bar"
          :class="{ refused: dropPlan && !dropPlan.ok }"
          :style="{ left: `${colX(colOffset + dropping.col)}px`, top: `${dropping.bar - 2}px`, width: `${W}px` }"
          data-testid="workflow-drop-cell"
        />
        <!-- only a refusal is said at the pointer: the lit column and its stage already show
             where an accepted drop lands, and a second box following the pointer is noise -->
        <div
          v-if="dropPlan && !dropPlan.ok && dropAt"
          class="wf-drop-label"
          :class="{ refused: !dropPlan.ok, flip: dropAt.x > width - 340 }"
          :style="{ left: `${dropAt.x}px`, top: `${dropAt.y}px` }"
          data-testid="workflow-drop-label"
        >{{ dropPlan.label }}</div>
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
        <div class="wf-row1"><strong class="wf-id">Target</strong></div>
        <div class="wf-row2">{{ modelName }} with the merged values</div>
        <div class="wf-tag">{{ merged.length ? `from ${merged.map((s) => s.id).join(', ')}` : 'the model as merged' }}</div>
      </div>
    </div>
    </div>
    </div>
    <div v-if="$slots.overlay" class="wf-overlay"><slot name="overlay" /></div>
    <div v-if="$slots.corner" class="wf-corner"><slot name="corner" /></div>
    </div>
    <ul
      v-if="menu"
      ref="menuEl"
      class="wf-menu"
      role="menu"
      :style="{ left: `${menu.x}px`, top: `${menu.y}px` }"
      data-testid="workflow-context-menu"
      @contextmenu.prevent
    >
      <li v-for="item in menu.items" :key="item.id" role="none">
        <button
          type="button"
          role="menuitem"
          :class="{ danger: item.danger }"
          :disabled="item.disabled"
          :title="item.title"
          :data-testid="`workflow-menu-${item.id}`"
          @click="choose(item)"
        >
          <span :class="item.icon" aria-hidden="true" />{{ item.label }}
        </button>
      </li>
    </ul>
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
  position: relative;
  min-width: 0;
}
/* the right-click menu, where the pointer was */
.wf-menu {
  position: absolute;
  z-index: 20;
  margin: 0;
  padding: 0.25rem 0;
  list-style: none;
  min-width: 12rem;
  background: var(--p-content-background, #fff);
  border: 1px solid var(--p-content-border-color, #ddd);
  border-radius: 6px;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.15);
}
.wf-menu button {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  width: 100%;
  padding: 0.35rem 0.75rem;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.wf-menu button:hover:not(:disabled),
.wf-menu button:focus-visible {
  background: var(--p-content-hover-background, #f1f3f5);
  outline: none;
}
.wf-menu button:disabled {
  opacity: 0.5;
  cursor: default;
}
.wf-menu button.danger {
  color: var(--p-red-600, #c8372d);
}
/* a canvas: the chart takes the room left below the controls (a host in a flex column gives
   the wrap its height), moves by dragging it or by a wheel or trackpad, and has no scroll
   bars (still scrollable, so panning, zoom and scrollIntoView keep working) */
.wf-chart-wrap {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-height: 0;
}
.wf-stage {
  position: relative;
  flex: 1 1 auto;
  min-height: 16rem;
}
.wf-pan {
  position: absolute;
  inset: 0;
  /* a flex box, so the chart's auto margins centre it while it is smaller than the pane */
  display: flex;
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-width: none;
  cursor: grab;
  touch-action: none;
  user-select: none;
}
.wf-pan::-webkit-scrollbar {
  display: none;
}
.wf-sizer {
  position: relative;
  flex: none;
  margin: auto;
}
/* the host's overlay (the colour key): a card in the canvas's bottom-left corner */
.wf-overlay {
  position: absolute;
  left: 8px;
  bottom: 8px;
  z-index: 6;
  max-width: min(34rem, calc(100% - 16px));
}
/* the bottom-right corner, opposite the overlay */
.wf-corner {
  position: absolute;
  right: 8px;
  bottom: 8px;
  z-index: 6;
}
.wf-chart {
  transform-origin: 0 0;
}
/* a row of its own above the chart, so it covers nothing */
.wf-chart-bar {
  position: relative;
  display: flex;
  align-items: center;
  gap: 0.75rem;
  /* the height of the picked step's tools, so picking one does not move the chart */
  min-height: 2.25rem;
  margin-bottom: 2px;
}
.wf-chart-bar-host {
  flex: 1;
  min-width: 0;
}
.wf-help-pop {
  position: absolute;
  top: 100%;
  right: 0;
  z-index: 20;
  max-width: 26rem;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--p-content-border-color, #444);
  border-radius: 6px;
  background: var(--p-content-background, #1e1e1e);
  box-shadow: 0 4px 14px rgb(0 0 0 / 25%);
  font-size: 0.78rem;
  line-height: 1.4;
}
.wf-help-pop ul {
  margin: 0;
  padding-left: 1rem;
}
.wf-zoom {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 2px;
  font-size: 0.75rem;
}
.wf-zoom button {
  min-width: 1.8rem;
  padding: 2px 6px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.wf-zoom button:hover {
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 15%, transparent);
}
.wf-zoom button i {
  font-size: 0.75rem;
}
.wf-zoom-fit {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.wf-zoom-pct {
  font-family: ui-monospace, monospace;
}
/* zoomed far out: names only, counter-scaled to stay legible (capped so a box still holds
   a long id, ellipsised); details, tags, numbers and arrow labels are hidden */
.wf-far .wf-row2,
.wf-far .wf-tag,
.wf-far .wf-num,
.wf-far .wf-delete,
.wf-far .wf-calibrate,
.wf-far .wf-edge-label {
  display: none;
}
.wf-far .wf-row1 {
  align-items: center;
}
.wf-far .wf-id {
  font-size: min(calc(13px / var(--wf-scale)), 34px);
}
.wf-far .wf-dot {
  width: min(calc(9px / var(--wf-scale)), 22px);
  height: min(calc(9px / var(--wf-scale)), 22px);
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
/* a stage's header takes a double-click (to name it); the others let the chart have it */
.wf-col-head.nameable {
  pointer-events: auto;
  cursor: text;
}
.wf-col-name {
  width: 100%;
  font: inherit;
  color: var(--p-text-color, #ddd);
  background: transparent;
  border: 0;
  border-bottom: 1px solid var(--p-primary-color, #4f8cff);
  outline: none;
  padding: 0;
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
.wf-parts { display: inline-flex; gap: 3px; min-width: 0; overflow: hidden; flex-shrink: 1; }
.wf-part {
  padding: 0 5px;
  border: 1px solid currentColor;
  border-radius: 999px;
  font-size: 0.7rem;
  white-space: nowrap;
  opacity: 0.85;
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
.wf-node.picked {
  box-shadow: 0 0 0 2px var(--p-text-muted-color, #aaa);
}
.wf-mark {
  font-size: 0.75rem;
  flex: none;
}
.wf-mark[data-state='done'],
.wf-mark[data-state='reused'] { color: #3fb950; }
.wf-mark[data-state='failed'] { color: #e84a5f; font-weight: 700; }
.wf-mark[data-state='running'],
.wf-mark[data-state='queued'] { color: #ffc000; }
.wf-mark[data-state='cancelled'] { color: #d29922; }
.wf-node.editing {
  box-shadow: 0 0 0 3px var(--p-primary-color, #4f8cff);
}
/* the step a run is on: outlined over any other mark, as the box the run has selected */
.wf-node.running {
  box-shadow: 0 0 0 3px #ffc000;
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
/* the handle an arrow is drawn from: a dot centred on a box's right edge, shown on hover.
   It is the box's next sibling (portStyle places it), since the box clips what crosses it. */
.wf-failed-badge {
  position: absolute;
  transform: translate(-50%, -50%);
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #e84a5f;
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  line-height: 18px;
  text-align: center;
  box-shadow: 0 0 0 2px var(--p-content-background, #1e1e1e);
  pointer-events: none;
  z-index: 3;
}
.wf-far .wf-failed-badge {
  width: min(calc(18px / var(--wf-scale)), 44px);
  height: min(calc(18px / var(--wf-scale)), 44px);
  line-height: min(calc(18px / var(--wf-scale)), 44px);
  font-size: min(calc(12px / var(--wf-scale)), 29px);
}
.wf-port {
  position: absolute;
  box-sizing: border-box;
  border-radius: 50%;
  border: 2px solid var(--p-primary-color, #4f8cff);
  background: var(--p-content-background, #1e1e1e);
  cursor: crosshair;
  opacity: 0;
  transition: opacity 0.1s;
  z-index: 2;
}
.wf-node:hover + .wf-port,
.wf-port:hover,
.wf-port:focus-visible {
  opacity: 1;
}
.wf-port:hover {
  background: var(--p-primary-color, #4f8cff);
}
.wf-drop-gap,
.wf-drop-after,
.wf-drop-col {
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
/* where a drop is refused: red before release, not green and then a refusal */
.wf-drop-gap.refused,
.wf-drop-after.refused,
.wf-drop-col.refused {
  background: color-mix(in srgb, #e84a5f 22%, transparent);
  outline: 2px solid #e84a5f;
}
.wf-drop-after span {
  position: absolute;
  top: 6px;
  left: 10px;
  font-size: 0.75rem;
  opacity: 0.85;
}
/* a gap is narrower than a line of text: its words run down it */
.wf-drop-text {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  display: flex;
  gap: 0.4rem;
  align-items: baseline;
  writing-mode: vertical-rl;
  white-space: nowrap;
  font-size: 0.75rem;
  opacity: 0.6;
}
.wf-drop-text small {
  font-size: 0.66rem;
  opacity: 0.8;
}
.wf-drop-gap.on .wf-drop-text {
  opacity: 1;
  font-weight: 600;
}
/* the column under a drag: lit lightly, under its boxes, with its stage at the top */
.wf-drop-col {
  outline: none;
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 7%, transparent);
  z-index: auto;
}
.wf-drop-col span {
  position: absolute;
  top: 6px;
  left: 0;
  right: 0;
  text-align: center;
  font-size: 0.68rem;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
/* where it lands in a column: between or beside its boxes, a bar */
.wf-drop-bar {
  position: absolute;
  height: 4px;
  border-radius: 2px;
  background: var(--p-primary-color, #4f8cff);
  box-shadow: 0 0 6px var(--p-primary-color, #4f8cff);
  pointer-events: none;
  z-index: 5;
}
.wf-drop-bar.refused {
  background: #e84a5f;
  box-shadow: 0 0 6px #e84a5f;
}
/* in an empty column, the box where it lands */
.wf-drop-ghost {
  position: absolute;
  box-sizing: border-box;
  border: 2px dashed var(--p-primary-color, #4f8cff);
  border-radius: 6px;
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 14%, transparent);
  pointer-events: none;
  z-index: 5;
}
.wf-drop-ghost.refused {
  border-color: #e84a5f;
  background: color-mix(in srgb, #e84a5f 14%, transparent);
}
/* what releasing does, beside the pointer (left of it near the chart's right edge) */
.wf-drop-label {
  position: absolute;
  transform: translate(14px, 14px);
  max-width: 320px;
  padding: 4px 8px;
  border-radius: 4px;
  border: 1px solid var(--p-primary-color, #4f8cff);
  background: var(--p-content-background, #1e1e1e);
  color: var(--p-text-color, #ddd);
  font-size: 0.75rem;
  box-shadow: 0 2px 8px rgb(0 0 0 / 30%);
  pointer-events: none;
  z-index: 6;
}
.wf-drop-label.flip {
  transform: translate(calc(-100% - 14px), 14px);
}
.wf-drop-label.refused {
  border-color: #e84a5f;
  color: #e84a5f;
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
.wf-tab-chip {
  --wf-chip-k: max(var(--wf-scale, 1), 0.5);
  position: absolute;
  z-index: 3;
  box-sizing: border-box;
  width: calc(18px / var(--wf-chip-k));
  height: calc(18px / var(--wf-chip-k));
  transform: translate(calc(-100% - 5px), calc(-100% - 5px));
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 0;
  border-radius: 999px;
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 35%, var(--p-content-background, #1e1e1e));
  color: var(--p-text-color, #ddd);
  font: inherit;
  font-size: calc(11px / var(--wf-chip-k));
  font-weight: 600;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
}
.wf-tab-label {
  cursor: default;
  pointer-events: none;
}
.wf-tab-chip:hover {
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 50%, transparent);
}
.wf-badge.warn {
  background: color-mix(in srgb, #d29922 40%, transparent);
}
.wf-unsaved {
  --wf-chip-k: max(var(--wf-scale, 1), 0.5);
  position: absolute;
  z-index: 3;
  transform: translate(calc(6px / var(--wf-chip-k)), -55%);
  padding: 0 calc(5px / var(--wf-chip-k));
  border-radius: 999px;
  background: color-mix(in srgb, #d29922 40%, var(--p-content-background, #1e1e1e));
  color: var(--p-text-color, #ddd);
  font-size: calc(10px / var(--wf-chip-k));
  line-height: 1.4;
  pointer-events: none;
}
.wf-notes {
  position: absolute;
  display: flex;
  justify-content: flex-end;
  padding-right: 0.5rem;
  box-sizing: border-box;
  transform: translateY(-55%);
  font-size: 0.66rem;
  line-height: 1.1rem;
  white-space: nowrap;
  pointer-events: none;
}
.wf-notes .wf-badge { pointer-events: auto; }
.wf-notes .wf-badge {
  background: var(--p-content-background, #1e1e1e);
  box-shadow: inset 0 0 0 1rem color-mix(in srgb, var(--p-text-muted-color, #888) 40%, transparent);
}
.wf-notes .wf-badge.warn {
  box-shadow: inset 0 0 0 1rem color-mix(in srgb, #d29922 40%, transparent);
}
.wf-badge.replaced {
  background: color-mix(in srgb, var(--p-text-muted-color, #888) 40%, transparent);
}
.wf-error {
  font-size: 0.64rem;
  line-height: 1.1;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  color: #e84a5f;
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
.wf-calibrate {
  border: 1px solid var(--chosen);
  border-radius: 4px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 0.9em;
  padding: 0 0.35rem;
  margin-left: 0.3rem;
  cursor: pointer;
}
.wf-calibrate:hover:not(:disabled) {
  background: var(--chosen);
  color: #fff;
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
  color: var(--p-text-muted-color, #888);
  font-size: 0.72rem;
}
</style>
