/**
 * What a drop on the workflow chart does, decided once: the label shown while a box (or a new
 * step) is dragged over a zone, and what releasing it there emits, come from the same plan, so
 * the two cannot disagree (#482).
 *
 * A zone (WorkflowDiagram's zoneAt) is {kind: 'after'} (right of the target), {kind: 'gap', g}
 * (between two columns of steps: a new column at step column g) or {kind: 'cell', col, row,
 * index} (in step column `col`, at order key `row`, `index` boxes above it). Stages are the
 * columns of steps, numbered from 1.
 */
import { referencesOf } from './workflowTarget'

/** The action boxes that go after the target, and why (said when dropped elsewhere). */
export const AFTER_TARGET = {
  figure: 'Draw figures goes after the target, so it was put there: it draws from the steps\' results once they have run.',
  simulate: 'Simulate goes after the target, so it was put there: it runs the target with every calibrated and set value merged.',
  sweep: 'Sweep goes after the target, so it was put there: it runs the target with every calibrated and set value merged.',
}

// what a dragged new step is called in a label, by its kind (the data a drag carries cannot be
// read until it is dropped, so a label names the kind, never the model)
const NEW_WORDS = { new: 'a new step', model: 'a model box', set: 'Set values by hand',
  combine: 'Choose a parameter set by cost', shared_fit: 'Fit calibrations together',
  figure: 'Draw figures', simulate: 'Simulate',
  sweep: 'Sweep' }

export function stageName(g) {
  return `Stage ${g + 1}`
}

/** Drawn step column `c` in the layout's own numbering, which a move or drop writes. The two
 * differ where a column was emptied (the chart closes it up; the layout keeps the numbers),
 * so writing the drawn number would land a box columns to the left. */
export function rawCol(c, { main, placed, stepCols }) {
  const there = main.find((s) => placed[s.id]?.col === c)
  if (there) return placed[there.id].raw
  const top = Math.max(-1, ...main.map((s) => placed[s.id]?.raw ?? -1))
  return top + 1 + Math.max(0, c - stepCols)
}

/** Every box in column `g` or right of it, one column on: a new column at `g`. */
export function shiftFrom(g, { main, placed }, except = null) {
  const out = {}
  for (const s of main) {
    const p = placed[s.id]
    if (s.id !== except && p && p.col >= g) out[s.id] = { col: p.raw + 1, row: p.key }
  }
  return out
}

/** The steps that take from `id` and would be left of it, or level with it, in column `col`:
 * they stay right of it (arrows go left to right), so the move pushes them on. */
export function pushedBy(id, col, { main, placed, steps, links = [] }) {
  return main.filter((s) => s.id !== id && placed[s.id]?.col <= col &&
    [...referencesOf(s, steps), ...links.filter((l) => l.target === s.id).map((l) => [l.key, l.source])]
      .some(([, src]) => src === id))
    .map((s) => s.id)
}

/** "(Stage 2–4 shift right)" for a new column at g, or nothing when it is the last. */
function shifting(g, stepCols) {
  if (g >= stepCols) return ''
  const last = stepCols - 1
  return g === last ? ` (${stageName(g)} shifts right)` : ` (${stageName(g)}–${last + 1} shift right)`
}

function refuse(reason) {
  return { ok: false, action: 'refuse', label: `Can't drop here: ${reason}`, reason, pushed: [],
           event: 'refused', payload: reason }
}

/**
 * The plan for dropping `what` on `zone`. `what` is {id} (a box being moved) or {kind, model,
 * action} (a new step: kind 'new', 'model' or an action). `ctx` is the chart's layout:
 * {main (the steps not after the target), placed (layoutSteps), steps, links, stepCols}.
 *
 * Returns {ok, action: 'place' | 'new-stage' | 'refuse', label, pushed, event, payload, notice,
 * reason}: `event` and `payload` are what to emit, `notice` what to say beside it.
 */
export function planDrop(zone, what, ctx) {
  if (!zone) return null
  if (what?.id) return planMove(zone, what.id, ctx)
  return planNew(zone, what ?? {}, ctx)
}

function planMove(zone, id, ctx) {
  if (zone.kind === 'after') {
    return refuse(`Only a simulation of the merged target goes after the target: ${id} stays where it was.`)
  }
  // a new stage at g shifts every step in g or right of it anyway: only those left of it are
  // pushed on by the move
  const pushed = zone.kind === 'gap' ? pushedBy(id, zone.g - 1, ctx) : pushedBy(id, zone.col, ctx)
  let notice = null
  let also = ''
  if (pushed.length) {
    const names = pushed.join(', ')
    const one = pushed.length === 1
    notice = `${names} ${one ? 'takes' : 'take'} from ${id}, so ` +
      `${one ? 'it stays' : 'they stay'} right of it and moved on too (arrows go ` +
      `left to right). To put ${id} after ${names}, stop passing ${id} → ${names} first, or ` +
      `add a new step on ${id}'s model there (New step, Models).`
    also = ` · ${names} ${one ? 'moves' : 'move'} right too (${one ? 'it takes' : 'they take'} from ${id})`
  }
  if (zone.kind === 'gap') {
    return { ok: true, action: 'new-stage', pushed, notice, event: 'place-many', fromRaw: rawCol(zone.g, ctx),
             label: `New ${stageName(zone.g)} with ${id}${shifting(zone.g, ctx.stepCols)}${also}`,
             payload: { ...shiftFrom(zone.g, ctx, id), [id]: { col: rawCol(zone.g, ctx), row: 0 } } }
  }
  return { ok: true, action: 'place', pushed, notice, event: 'place',
           label: `Move ${id} to ${stageName(zone.col)}, row ${(zone.index ?? 0) + 1}${also}`,
           payload: { node: id, col: rawCol(zone.col, ctx), row: zone.row } }
}

function planNew(zone, what, ctx) {
  const kind = what.kind ?? (what.model ? 'model' : what.action ?? 'new')
  const box = { ...(what.model ? { model: what.model } : {}), ...(what.action ? { action: what.action } : {}) }
  const name = NEW_WORDS[kind] ?? kind
  // a Draw figures, Simulate or Sweep box runs on the merged target or draws from the steps'
  // results, so it goes after the target, wherever it is dropped (dropped elsewhere, it says so)
  const why = AFTER_TARGET[kind]
  if (why) {
    const there = zone.kind === 'after'
    return { ok: true, action: 'place', pushed: [], notice: there ? null : why, event: 'add-draft',
             label: `Add ${name} after the target${there ? '' : ' (it always goes there)'}`,
             payload: { onTarget: true, action: kind } }
  }
  if (zone.kind === 'after') {
    if (kind !== 'new') {
      return refuse('After the target goes Simulate, Sweep or Draw figures: drop a model or other action box into a column, or a gap between columns.')
    }
    return { ok: true, action: 'place', pushed: [], notice: null, event: 'add-draft',
             label: 'Add a simulation of the merged target', payload: { onTarget: true } }
  }
  if (zone.kind === 'gap') {
    return { ok: true, action: 'new-stage', pushed: [], notice: null, event: 'add-draft',
             fromRaw: rawCol(zone.g, ctx),
             label: `New ${stageName(zone.g)} with ${name}${shifting(zone.g, ctx.stepCols)}`,
             payload: { col: rawCol(zone.g, ctx), row: 0, shift: shiftFrom(zone.g, ctx), ...box } }
  }
  return { ok: true, action: 'place', pushed: [], notice: null, event: 'add-draft',
           label: `Add ${name} to ${stageName(zone.col)}, row ${(zone.index ?? 0) + 1}`,
           payload: { col: rawCol(zone.col, ctx), row: zone.row, ...box } }
}
