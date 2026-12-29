/**
 * Settings changed in a left panel for a workflow step (or a new step's box) that are not in
 * the workflow file yet: kept in the page, per workflow and box, until the step runs or they
 * are discarded.
 *
 * An entry is `{workflow, id, draft, panel, kind, base, filled, now, params}`: the panel's
 * settings as the step's file gave them (`filled`) and as the user left them (`now`), a new
 * step's as its panel first opened (`base`), and the slider values then (null when the step's
 * own study was not loaded).
 */
import { changedKeys, referencesOf } from './workflowTarget'

/** The key of box `id` of the workflow at path `workflow`. */
export const keptKey = (workflow, id) => `${workflow ?? ''}\n${id}`

/** `kept` with `entry` in it; one with nothing changed is dropped (a new step's stays: it
 * keeps the kind chosen for it). The same object when nothing differs. */
export function keep(kept, entry) {
  const key = keptKey(entry.workflow, entry.id)
  if (!entry.draft && !changedKeys(entry.filled, entry.now).length) return drop(kept, key)
  if (JSON.stringify(kept[key]) === JSON.stringify(entry)) return kept
  return { ...kept, [key]: entry }
}

/** `kept` without `key`; the same object when it has none. */
export function drop(kept, key) {
  if (!(key in kept)) return kept
  const { [key]: _, ...rest } = kept
  return rest
}

/** `kept` without the entries of workflow `described` whose step or new step is gone (a new
 * step that ran is a step now). */
export function dropGone(kept, described) {
  if (!described?.loaded) return kept
  const steps = (described.workflow?.steps ?? []).map((s) => s.id)
  const drafts = (described.layout?.drafts ?? []).map((d) => d.id)
  return Object.entries(kept).reduce((out, [key, e]) => (
    e.workflow !== (described.path ?? '') || (e.draft ? drafts : steps).includes(e.id)
      ? out : drop(out, key)), kept)
}

/** `base` with only what differs between `filled` and `now` laid over it: a `block.key` goes
 * into its block, and a key `now` has not is left as `base` has it. */
export function withEdits(base, filled, now) {
  const out = { ...base }
  for (const key of changedKeys(filled, now)) {
    if (key in now) {
      out[key] = now[key]
      continue
    }
    const dot = key.indexOf('.')
    const [block, sub] = [key.slice(0, dot), key.slice(dot + 1)]
    if (dot > 0 && now[block] && sub in now[block]) out[block] = { ...out[block], [sub]: now[block][sub] }
  }
  return out
}

/** The ids of the steps a workflow run `which` ({only | fromStep | toStep}, else all) may run,
 * in the file's order: `fromStep` with every step after it, `toStep` with all it takes from. */
export function coveredSteps(which, steps) {
  const ids = steps.map((s) => s.id)
  if (which?.only) return ids.filter((id) => id === which.only)
  if (which?.fromStep) return ids.includes(which.fromStep) ? ids.slice(ids.indexOf(which.fromStep)) : []
  if (!which?.toStep) return ids
  const wanted = new Set()
  const add = (id) => {
    const step = steps.find((s) => s.id === id)
    if (!step || wanted.has(id)) return
    wanted.add(id)
    for (const [, from] of referencesOf(step, steps)) add(from)
  }
  add(which.toStep)
  return ids.filter((id) => wanted.has(id))
}
