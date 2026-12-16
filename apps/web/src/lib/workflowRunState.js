/**
 * How a workflow run's step states are shown: one PrimeIcons mark per state, the same on the
 * chart's boxes and in the Progress tab.
 */
export const STATE_ICONS = {
  done: 'pi-check',
  failed: 'pi-times',
  running: 'pi-spin pi-spinner',
  queued: 'pi-clock',
  cancelled: 'pi-ban',
  reused: 'pi-check',
}

/**
 * The steps a run runs, in the workflow's order: `[{id, state, kind, best_cost, duration_s,
 * started_at}]` from the run's states (`step_states`) and CA's step events (`step_info`).
 * A step the run leaves alone is not in it.
 */
export function runSteps(order, jobStates = {}, stepInfo = {}) {
  const ids = [...order.filter((id) => id in jobStates),
    ...Object.keys(jobStates).filter((id) => !order.includes(id))]
  return ids.map((id) => ({ ...(stepInfo[id] ?? {}), id, state: jobStates[id] }))
}

/**
 * Whether the running step's progress is what the Calibration charts show: always outside a
 * step, and inside one only when that step is the one running (#617).
 *
 * @param {string|null} level - The Workflow view's level: null, 'chart' or 'step'.
 * @param {string|null} openStep - The step open at the 'step' level.
 * @param {Object|null} progress - The running step's progress ({ step, ... }), or null.
 * @returns {boolean} Whether to show it.
 */
export function showsRunningProgress(level, openStep, progress) {
  return !!progress && (level !== 'step' || progress.step === openStep)
}
