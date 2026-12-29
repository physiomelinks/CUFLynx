/**
 * What each workflow step runs with, for the Settings dialog. The rows come from the server
 * (`step_settings` of the open workflow, study_workflow.step_run_settings):
 * `{block, key, value, from: 'step' | 'workflow' | 'default'}`.
 */

export const FROM_LABELS = { step: 'its own', workflow: "the workflow's", default: 'default' }

/** A setting's value as text. */
export function settingText(value) {
  if (value === null || value === undefined || value === '') return 'not set'
  if (value === true) return 'on'
  if (value === false) return 'off'
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

/** The step's row for one of Settings' fields: `model_type`, `solver`, `dt`, `seed`, or a
 * solver option. */
function rowOf(rows, key) {
  if (key === 'seed') {
    return rows.find((r) => r.key === 'seed') ?? rows.find((r) => r.key === 'random_seed')
  }
  const top = ['model_type', 'solver', 'dt'].includes(key)
  return rows.find((r) => r.key === key && r.block === (top ? null : 'solver_info'))
}

/**
 * Which of Settings' values (`globals`: {key: value}) step `id` does not run with:
 * `{key: 'calib-1 runs with 1e-8 (its own)'}`. A seed counts only when the step names one.
 */
export function globalsNotUsed(id, rows, globals) {
  const out = {}
  // a step that runs no model has no solver to differ
  if (!id || !rows?.length) return out
  const solver = rowOf(rows, 'solver')
  for (const [key, value] of Object.entries(globals)) {
    const row = rowOf(rows, key)
    if (row) {
      if (settingText(row.value) !== settingText(value)) {
        out[key] = `${id} runs with ${settingText(row.value)} (${FROM_LABELS[row.from]})`
      }
    } else if (key !== 'seed' && solver && settingText(solver.value) !== settingText(globals.solver)) {
      out[key] = `${id} runs with ${settingText(solver.value)}, which does not take this option`
    }
  }
  return out
}
