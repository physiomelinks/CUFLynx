/**
 * What the Workflow chart says on a step box about the values it gives and uses, from CA's
 * plan (libcuflynx `calibration_workflow.overwrites`; a libcuflynx without it gives nothing):
 *
 * - `replaced`: a parameter the step calibrates, sets or combines that a later step gives
 *   again (the plan step's `overwritten_by`), so the step's value is not the one that lasts;
 * - `differs`: a parameter this step and another on one serial path (one takes from the other)
 *   run with different values of (the plan's `value_differences`).
 *
 * `stepValueNotes(plan)` -> `{stepId: {replaced: [line], differs: [line]}}`, each line one
 * parameter in words; steps with nothing to say are left out.
 */

function said(entry) {
  return entry.value == null ? 'calibrated' : String(entry.value)
}

export function stepValueNotes(plan) {
  const out = {}
  const notes = (id) => (out[id] ??= { replaced: [], differs: [] })
  for (const step of plan?.steps ?? []) {
    for (const o of step.overwritten_by ?? []) {
      notes(step.id).replaced.push(`${o.label}: replaced by ${o.by.join(', then ')}`)
    }
  }
  for (const d of plan?.value_differences ?? []) {
    const [first, later] = d.steps
    notes(first.step).differs.push(
      `${d.label}: ${said(first)} here, but ${later.step} (after it) runs with ${said(later)}`)
    notes(later.step).differs.push(
      `${d.label}: ${said(later)} here, but ${said(first)} in ${first.step} (before it)`)
  }
  return out
}

/** The tooltip of a box's badge: a heading, then one line per parameter. */
export function notesTitle(heading, lines) {
  return [heading, ...lines.map((l) => `  ${l}`)].join('\n')
}
