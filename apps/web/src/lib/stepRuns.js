/**
 * The Output plots' last run on each workflow step, so a step opened again shows it instead of
 * asking for Simulate. An entry keeps the run's arrays by reference (no copy) with the slider
 * values and obs_data it ran at (`sig`), and is shown only at those; at most `limit` steps are
 * kept, the least recently used dropped first.
 */
export function createStepRuns(limit = 4) {
  const runs = new Map()
  return {
    remember(step, sig, run) {
      if (!step) return
      runs.delete(step)
      runs.set(step, { sig, run })
      if (runs.size > limit) runs.delete(runs.keys().next().value)
    },
    /** Whether the step has a kept run, at any values. */
    has: (step) => runs.has(step),
    /** The step's run at `sig`, else null (an entry at other values is dropped). */
    recall(step, sig) {
      const hit = runs.get(step)
      if (!hit) return null
      runs.delete(step)
      if (hit.sig !== sig) return null
      runs.set(step, hit)
      return hit.run
    },
    clear: () => runs.clear(),
  }
}
