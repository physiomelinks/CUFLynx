/**
 * Which step of which workflow the next run from a panel is, and what a step's panel shows.
 *
 * The server decides from the run's `workflow_target` (study_workflow.TARGET_MODES):
 *
 * - `default`: the open workflow's latest step of the panel's kind is changed and run again
 *   with the steps that take from it; a step is added only when there is none of that kind;
 * - `new_step`: a step is added: the user chose "New step" in the Workflow view, and the
 *   next run they start, of whatever kind, is that step;
 * - `edit` + `step`: that step is changed (the user clicked it in the Workflow view);
 * - `from_step` + `step`: the open step is of another kind than the panel: the step of the
 *   panel's kind that starts from it is changed, or one is added; no other step changes;
 * - `new_workflow`: a new workflow is started (the user chose "New workflow").
 *
 * So a second calibration is never made by accident: it has to be asked for.
 */

/** What an arrow drawn on the chart passes, by its key, in the words of its dialog and its
 * Remove's confirmation. */
export const LINK_LABELS = { fixed_from: 'fixed values', priors_from: 'a prior',
  start_from: 'a start point', result_from: 'the point it is analysed at',
  emulator_from: 'its emulator', sensitivity_from: 'its sensitivity indices',
  params_for_id_from: 'the parameters it chose', combine_from: 'a parameter set to choose from',
  parts: 'a part of one shared fit' }

/** CA's step kind each left tab's panel makes, by the tab's id. */
export const PANEL_KINDS = {
  calibration: 'calibration',
  sensitivity: 'sensitivity',
  uq: 'uq',
  emulator: 'emulation',
  ia: 'identifiability',
}

/** The left tab that shows the settings of a step of CA's `kind` (a reduction is made on
 * the Identifiability tab too), or null for a kind no panel makes (set, sweep). */
const KIND_TABS = { ...Object.fromEntries(Object.entries(PANEL_KINDS).map(([t, k]) => [k, t])),
  reduction: 'ia' }

/** The left tab whose panel makes steps of CA's `kind`, or null. */
export function stepPanel(kind) {
  return KIND_TABS[kind ?? 'calibration'] ?? null
}

function fileSteps(described) {
  return described?.loaded ? (described.workflow?.steps ?? []) : []
}

function kindOf(step) {
  return step?.kind ?? 'calibration'
}

/**
 * The `workflow_target` a run from the panel making steps of `kind` sends, for the mode
 * the user chose (`target`). A mode chosen for another kind of step leaves this panel's
 * run on the default, so choosing "New sensitivity step" never adds a calibration.
 */
export function runTargetFor(target, kind, described) {
  const workflow = described?.loaded ? (described.path ?? undefined) : undefined
  const mode = target?.mode ?? 'default'
  if (mode === 'new_workflow') return { mode }
  // "New step" waits for whatever is run next; a kind is only given by a caller that says so
  if (mode === 'new_step' && (!target.kind || target.kind === kind)) {
    return target.draft ? { mode, workflow, draft: target.draft } : { mode, workflow }
  }
  if (mode === 'edit') {
    const step = fileSteps(described).find((s) => s.id === target.step)
    if (step) return { mode: kindOf(step) === kind ? mode : 'from_step', step: step.id, workflow }
  }
  return { mode: 'default', workflow }
}

/** The mode after a run of `kind` started: a new step or workflow is made once. */
export function targetAfterRun(target, kind) {
  if (target?.mode === 'new_workflow') return { mode: 'default' }
  if (target?.mode === 'new_step' && (!target.kind || target.kind === kind)) {
    return { mode: 'default' }
  }
  return target
}

const KIND_NAMES = { calibration: 'calibration', sensitivity: 'sensitivity analysis', uq: 'UQ',
  emulation: 'surrogate', identifiability: 'identifiability analysis' }

/**
 * What the next run from the panel making `kind` steps will be, for the Workflow bar's
 * highlight: `{mode: 'new_workflow' | 'new_step' | 'edit', step, text}`.
 */
export function modeSummary(target, kind, described) {
  const name = described?.workflow?.workflow_name ?? ''
  const what = KIND_NAMES[kind] ?? kind
  const sent = runTargetFor(target, kind, described)
  if (sent.mode === 'new_workflow' || !fileSteps(described).length) {
    return { mode: 'new_workflow', step: null, text: `Settings for a new workflow` }
  }
  if (sent.mode === 'new_step') {
    return { mode: 'new_step', step: sent.draft ?? null,
             text: sent.draft ? `Making ${sent.draft} in ${name}: whatever you run next`
               : `A new step in ${name}: whatever you run next` }
  }
  if (sent.mode === 'edit') {
    return { mode: 'edit', step: sent.step, text: `Changing step ${sent.step} of ${name}` }
  }
  if (sent.mode === 'from_step') {
    const linked = fileSteps(described)
      .filter((s) => kindOf(s) === kind && REF_KEYS.some((k) => s[k] === sent.step)).pop()
    return linked
      ? { mode: 'edit', step: linked.id, text: `Changing step ${linked.id} of ${name}` }
      : { mode: 'new_step', step: null, text: `A ${what} step for ${sent.step} in ${name}` }
  }
  const latest = fileSteps(described).filter((s) => kindOf(s) === kind).pop()
  if (latest) {
    return { mode: 'edit', step: latest.id, text: `Changing step ${latest.id} of ${name}` }
  }
  return { mode: 'new_step', step: null, text: `A new ${what} step in ${name}` }
}

function without(obj, keys) {
  return Object.fromEntries(Object.entries(obj ?? {}).filter(([k]) => !keys.includes(k)))
}

const REF_KEYS = ['result_from', 'start_from', 'sensitivity_from', 'emulator_from',
  'params_for_id_from']

/** A `fixed_from` that names every earlier step whose values reach the target (CA #856). */
export const FIXED_FROM_ALL = 'all'
// CA's VALUE_KINDS: the kinds whose values pass on to later steps and reach the target
const VALUE_KINDS = ['calibration', 'set', 'combine', 'shared_fit']

/**
 * The ids `"fixed_from": "all"` names for `step` among the workflow file's `steps`, as CA
 * reads it: every calibration, set, combine and shared fit step listed before it, not a point step, nor
 * one an earlier combine step takes in. New boxes on the chart (`draft`) are not steps yet.
 */
export function fixedFromAll(step, steps) {
  const at = steps.findIndex((s) => s.id === step.id)
  const earlier = steps.slice(0, Math.max(at, 0))
    .filter((s) => !s.draft && VALUE_KINDS.includes(kindOf(s)) && !s.point)
  const combined = new Set(earlier.flatMap((s) => s.combine_from ?? []))
  return earlier.map((s) => s.id).filter((id) => !combined.has(id))
}

/** `step`'s `fixed_from` entries, `"all"` read as the ids it names in `steps` (none without). */
export function fixedFromEntries(step, steps = null) {
  const value = step?.fixed_from
  if (value === FIXED_FROM_ALL) return steps ? fixedFromAll(step, steps) : []
  return Array.isArray(value) ? value : []
}

/**
 * `[[key, step id]]`: every step `step` takes something from (CA's keys; a set entry's `of`).
 * With the workflow's `steps`, an `emulator_dir` that is an emulation step's emulator
 * (`.../<step id>/emulator`) is a reference to that step too.
 */
export function referencesOf(step, steps = null) {
  const refs = REF_KEYS.filter((k) => typeof step[k] === 'string').map((k) => [k, step[k]])
  if (steps && typeof step.emulator_dir === 'string') {
    const parts = step.emulator_dir.split(/[\\/]/).filter(Boolean)
    const at = parts.lastIndexOf('emulator')
    const source = at > 0 ? steps.find((s) => s.id === parts[at - 1] && kindOf(s) === 'emulation') : null
    if (source) refs.push(['emulator_dir', source.id])
  }
  for (const key of ['fixed_from', 'priors_from', 'combine_from']) {
    for (const f of key === 'fixed_from' ? fixedFromEntries(step, steps) : step[key] ?? []) {
      refs.push([key, typeof f === 'string' ? f : (f?.step ?? f?.from_step)])
    }
  }
  for (const e of step.set ?? []) if (typeof e?.of === 'string') refs.push(['scale_from', e.of])
  for (const [name, source] of Object.entries(figureInputs(step))) refs.push([`input:${name}`, source.step])
  return refs
}

/**
 * A figure step's inputs, `{parameter: {kind, step}}`: the file writes each as
 * `{<input kind>: <step id>}` under `inputs`, CA's plan as `{kind, step}` under `figure.inputs`.
 */
export function figureInputs(step) {
  const out = {}
  if (step?.kind !== 'figure') return out
  for (const [name, source] of Object.entries(step.inputs ?? step.figure?.inputs ?? {})) {
    if (!source || typeof source !== 'object') continue
    const [kind, id] = typeof source.step === 'string' ? [source.kind, source.step]
      : (Object.entries(source)[0] ?? [])
    if (typeof id === 'string') out[name] = { kind, step: id }
  }
  return out
}

/** Every `{from, to, key}` reference between `steps`, by their rows. */
export function edgesOf(steps) {
  const row = Object.fromEntries(steps.map((s, i) => [s.id, i]))
  const out = []
  steps.forEach((s, to) => {
    for (const [key, id] of referencesOf(s, steps)) {
      if (id in row && row[id] !== to) out.push({ from: row[id], to, key })
    }
  })
  return out
}

/** The description the server gives a calibration made first for step `stepId`. */
export function firstDescription(stepId) {
  return `calibrated first for step ${stepId}`
}

/**
 * The point a step was started from or analysed at, as the panel's word for it: a set step
 * by its label (`sliders-` the slider values, `best-fit-` a best fit, `nominal-` the bounds'
 * midpoint or geometric mean), a calibration step its best fit. Null for none.
 */
function pointWord(sourceId, byId) {
  const source = byId[sourceId]
  if (!source) return null
  if (kindOf(source) === 'calibration') return 'best_fit'
  if (sourceId.startsWith('sliders-')) return 'current'
  if (sourceId.startsWith('best-fit-')) return 'best_fit'
  if (sourceId.startsWith('nominal-')) {
    const reason = source.set?.[0]?.reason ?? ''
    return reason.includes('geometric') ? 'geometric' : 'midpoint'
  }
  return null
}

/**
 * The settings a step runs with: the workflow's settings with the step's on top, one level of
 * dict merge, as libcuflynx merges them (Workflow.step_settings).
 */
export function effectiveSettings(step, described) {
  const isDict = (v) => v && typeof v === 'object' && !Array.isArray(v)
  const out = { ...(described?.workflow?.settings ?? {}) }
  for (const [key, value] of Object.entries(step?.settings ?? {})) {
    out[key] = isDict(value) && isDict(out[key]) ? { ...out[key], ...value } : value
  }
  return out
}

/**
 * The keys of panel settings `now` whose value differs from `before`'s (either missing counts).
 * A block of options on both sides (`ia_options`) gives `block.key` for each key that differs.
 */
export function changedKeys(before, now) {
  const isDict = (v) => v && typeof v === 'object' && !Array.isArray(v)
  const differ = (a, b) => {
    const keys = new Set([...Object.keys(a ?? {}), ...Object.keys(b ?? {})])
    return [...keys].filter((k) => JSON.stringify(a?.[k]) !== JSON.stringify(b?.[k]))
  }
  return differ(before, now).flatMap((k) => (isDict(before?.[k]) && isDict(now?.[k])
    ? differ(before[k], now[k]).map((sub) => `${k}.${sub}`)
    : [k])).sort()
}

/**
 * A step of the workflow file as the settings of the panel that makes it (the inverse of
 * the server's main._study_calibration / _study_sensitivity / _study_uq), for that panel's
 * `applySettings`: the settings the step runs with (`effectiveSettings`), its workflow's
 * included. Keys the panel does not know are left alone by it.
 */
export function panelSettings(step, described) {
  const steps = fileSteps(described)
  const byId = Object.fromEntries(steps.map((s) => [s.id, s]))
  const s = effectiveSettings(step, described)
  const debug = { DEBUG: !!s.DEBUG }
  const kind = kindOf(step)
  if (kind === 'calibration') {
    return {
      ...without(s.optimiser_options, ['seed']),
      ...(s.param_id_method ? { param_id_method: s.param_id_method } : {}),
      start_from: pointWord(step.start_from, byId) ?? 'model',
      ...debug,
    }
  }
  // The calibration the run made first for this step ("run a calibration first"): the server
  // writes study_workflow.first_description on it. A calibration of the user's own that the
  // step is at is the previous best fit, though no other step takes from it.
  const source = byId[step?.result_from]
  const madeFirst = !!source && kindOf(source) === 'calibration'
    && source.description === firstDescription(step.id)
  if (kind === 'sensitivity') {
    const sa = without(s.sa_options, ['seed', 'output_dir'])
    const out = { ...sa, ...debug }
    if (sa.fd_rel_step != null) out.rel_step = sa.fd_rel_step
    if (sa.method === 'local') {
      out.run_calibration_first = madeFirst
      const word = madeFirst ? null : pointWord(step.result_from, byId)
      if (word) out.nominal = word
    }
    return out
  }
  if (kind === 'uq') {
    return {
      ...without(s.UQ_options, ['seed']),
      run_calibration_first: madeFirst,
      ...debug,
    }
  }
  if (kind === 'emulation') {
    return { ...without(s.emulator_settings, ['random_seed', 'emulator_dir']), ...debug }
  }
  if (kind === 'identifiability') {
    return { ia_options: { ...(s.ia_options ?? {}) }, ...debug }
  }
  if (kind === 'reduction') {
    const options = { ...(s.param_reduction_options ?? step.reduction ?? {}) }
    // the Sobol run it reduces: its sensitivity step's results in the run directory
    const runDir = described?.output_dir
    if (step.sensitivity_from && runDir) {
      const sep = runDir.includes('/') || !runDir.includes('\\') ? '/' : '\\'
      options.sensitivity_dir = [runDir.replace(/[\\/]+$/, ''), step.sensitivity_from,
        'sensitivity'].join(sep)
    }
    return { param_reduction_options: options }
  }
  return {}
}

/**
 * What an external figure (the workflow's `external_figures`: {id, from, reads, writes, ...})
 * takes from, as `[{from, files}]`: a step when a file it reads is under that step's run
 * folder (`energy_cost/sweep/...`), another figure when it reads a file that figure writes
 * (`figure:<id>`), else the target (`workflow_result.json`, the calibrated model).
 */
export function figureReads(figure, steps, figures) {
  const ids = new Set(steps.map((s) => s.id))
  const writer = {}
  for (const f of figures) for (const w of f.writes ?? []) writer[w] = `figure:${f.id}`
  const out = {}
  for (const read of figure.reads ?? []) {
    const first = String(read).split(/[\\/]/)[0]
    const from = writer[read] && writer[read] !== `figure:${figure.id}` ? writer[read]
      : ids.has(first) ? first : 'target'
    ;(out[from] ??= []).push(read)
  }
  if (!Object.keys(out).length && figure.from === 'target') out.target = []
  return Object.entries(out).map(([from, files]) => ({ from, files }))
}

// the steps run after a fit rather than merged into the target
const RUN_AFTER = ['sweep', 'simulate', 'figure']

/**
 * The ids of the steps the workflow chart draws right of the target box. Left of it go the
 * steps merged into the target (calibration, combine, a set that is not point-only) and
 * everything they take from; right of it the steps run on the target (`on_target`), every
 * other sweep, simulate and figure step, whatever takes from one of those (so every arrow
 * points right), and a point-only set whose every taker is right of the target. With nothing
 * merged into the target, only the `on_target` steps and what takes from them go right.
 * `steps` may hold drafts (`draft: true`, merged into nothing); `pending` are arrows to
 * them ({source, target}).
 */
export function stepsAfterTarget(steps, pending = []) {
  const byId = Object.fromEntries(steps.map((s) => [s.id, s]))
  const sources = (s) => [...(s.draft ? [] : referencesOf(s, steps).map(([, id]) => id)),
    ...pending.filter((l) => l.target === s.id).map((l) => l.source)].filter((id) => id in byId)
  const isMerged = (s) => !s.draft && (['calibration', 'combine', 'shared_fit'].includes(kindOf(s))
    || (kindOf(s) === 'set' && !s.point))
  const before = new Set()
  const todo = steps.filter(isMerged)
  while (todo.length) {
    const s = todo.pop()
    if (before.has(s.id)) continue
    before.add(s.id)
    todo.push(...sources(s).map((id) => byId[id]))
  }
  const after = new Set(steps.filter((s) => !before.has(s.id)
    && (s.on_target || (before.size && !s.draft && RUN_AFTER.includes(kindOf(s))))).map((s) => s.id))
  for (let changed = true; changed;) {
    changed = false
    for (const s of steps) {
      if (before.has(s.id) || after.has(s.id) || !sources(s).some((id) => after.has(id))) continue
      after.add(s.id)
      changed = true
    }
  }
  for (const s of steps) {
    if (kindOf(s) !== 'set' || !s.point || before.has(s.id) || after.has(s.id)) continue
    const takers = steps.filter((t) => sources(t).includes(s.id))
    if (takers.length && takers.every((t) => after.has(t.id))) after.add(s.id)
  }
  return after
}

/**
 * Where each step sits in the workflow chart: `{id: {col, row}}`. A step is one column right
 * of the furthest-right step it takes from (so every arrow points right), and a column holds
 * its steps in the file's order.
 */
export function layoutSteps(steps, positions = {}, pending = []) {
  const ids = new Set(steps.map((s) => s.id))
  // a box is never left of the column it was put in (positions), nor of what it takes from
  const col = Object.fromEntries(steps.map((s) => [s.id, Math.max(0, positions[s.id]?.col ?? 0)]))
  const refs = (s) => [...referencesOf(s, steps),
    ...pending.filter((l) => l.target === s.id).map((l) => [l.key, l.source])]
  for (let pass = 0; pass <= steps.length; pass += 1) {
    let changed = false
    for (const s of steps) {
      for (const [, source] of refs(s)) {
        if (ids.has(source) && source !== s.id && col[s.id] < col[source] + 1) {
          col[s.id] = col[source] + 1
          changed = true
        }
      }
    }
    if (!changed) break
  }
  // no empty columns: the columns in use, numbered 0, 1, 2, ... in order (which keeps every
  // box right of what it takes from)
  const used = [...new Set(Object.values(col))].sort((a, b) => a - b)
  const packed = Object.fromEntries(used.map((c, i) => [c, i]))
  // `raw`: the column in the layout's terms, which a move or drop has to write back
  const raw = { ...col }
  for (const id of Object.keys(col)) col[id] = packed[col[id]]
  // within a column, by the order a box was put at (positions' row), else the file's
  const key = (s, i) => positions[s.id]?.row ?? i
  const order = steps.map((s, i) => [s, key(s, i), i]).sort((a, b) => a[1] - b[1] || a[2] - b[2])
  const rows = {}
  const out = {}
  for (const [s, k] of order) {
    const c = col[s.id]
    rows[c] = (rows[c] ?? 0) + 1
    out[s.id] = { col: c, row: rows[c] - 1, key: k, raw: raw[s.id] }
  }
  return out
}

// The kinds of step only an action box makes (by its own form, never by a panel run).
const ACTION_KINDS = ['set', 'combine', 'figure']

/**
 * What an arrow from `source` to `target` can pass, by CA's rules (describe's link_kinds:
 * {key: {sources, users}}): the keys whose sources include the source's kind and whose users
 * include the target's. An action box is the kind of step it makes; any other new step (a
 * draft) has no kind yet, so any key a panel run's step can take. A prior comes only from a
 * uq step or a calibration with `store_distribution`, as CA requires. An arrow into a Fit
 * calibrations together box makes its source a part of the shared fit, and nothing else does.
 */
export function linkChoices(linkKinds, source, target) {
  return kindChoices(linkKinds, source, target)
    .filter((key) => key !== 'priors_from' || !storesPointOnly(source))
}

/** Whether linkChoices leaves out `priors_from` only because the source is a calibration
 * that stores no distribution, so the dialog can say why. */
export function priorRefused(linkKinds, source, target) {
  return storesPointOnly(source) && kindChoices(linkKinds, source, target).includes('priors_from')
}

/** Whether `step` is a calibration keeping only its best fit (no `store_distribution`). */
function storesPointOnly(step) {
  return !!step && !step.draft && kindOf(step) === 'calibration' && !step.store_distribution
}

function kindChoices(linkKinds, source, target) {
  const kind = (s) => (s?.draft ? (s.action ?? null) : s ? kindOf(s) : null)
  const actionOnly = (k) => k.users.length && k.users.every((u) => ACTION_KINDS.includes(u))
  const makesSharedFit = !!target?.draft && target.action === 'shared_fit'
  return Object.entries(linkKinds ?? {})
    .filter(([key]) => (key === 'parts') === makesSharedFit)
    .filter(([, k]) => !kind(source) || k.sources.includes(kind(source)))
    .filter(([, k]) => (kind(target) ? !k.users.length || k.users.includes(kind(target))
      : !actionOnly(k)))
    .map(([key]) => key)
}

/** A step's model in a few words, as the chart's boxes name it: `i_K1 · krapivinsky1998`
 * (a library module, its version left out), a file's name, or `the target`. */
export function modelShort(model) {
  if (!model) return 'the target'
  if (typeof model === 'string') return model.split(/[\\/]/).pop()
  if (model.module_type) return [model.module_type, model.parameterisation].filter(Boolean).join(' · ')
  for (const key of ['cellml_model_path', 'external_model_path', 'module_array', 'module_array_path']) {
    if (typeof model[key] === 'string') return model[key].split(/[\\/]/).pop()
  }
  if (Array.isArray(model.select)) return `a selection of ${model.select.join(', ')}`
  return 'its model'
}

/**
 * An arrow's entry in its target step (a list key's object with its options), or null. A
 * `"fixed_from": "all"` that names `source` among the workflow's `steps` is `{all: true}`.
 */
export function linkEntry(step, source, key, steps = null) {
  const value = step?.[key]
  if (key === 'fixed_from' && value === FIXED_FROM_ALL) {
    return fixedFromEntries(step, steps).includes(source) ? { all: true } : null
  }
  if (typeof value === 'string') return value === source ? {} : null
  for (const e of Array.isArray(value) ? value : []) {
    if (e === source) return {}
    if (e && typeof e === 'object' && (e.step ?? e.from_step) === source) {
      const { step: _s, from_step: _f, ...options } = e
      return options
    }
  }
  return null
}
