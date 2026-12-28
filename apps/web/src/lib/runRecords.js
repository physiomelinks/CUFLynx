import { ref, computed, shallowReactive, shallowRef } from 'vue'

/**
 * The two records of an analysis store (calibration, sensitivity, UQ), so a panel run saved as
 * a study-workflow step shows only on that step's tab (#831, #836, #739).
 *
 * `job` is the panel run's record: only its polls write it. Once the run's status names the
 * step it is saved as (`saveAs`), a second record takes everything else the app writes
 * (results read from disk, a workflow run's progress, a reset on opening a tab). The job's
 * record is shown where `showWhen` says, the other record elsewhere; a run not saved as a step
 * has no other record and is shown everywhere.
 *
 * @param {() => object} blank - Makes an empty record: the fields of a run not started, with
 *   `state` and `error` among them.
 * @returns {object} `job`; `studyStep` ({step, workflow} or null); `runShown`; `view()` (the
 *   record shown) and `target()` (the record the app writes); `fields(keys)`, a computed per
 *   key reading the record shown and writing the app's; `state` (the job's), `shownState`,
 *   `error` (read shown, written to the job, as a refused run's is), `running`; `saveAs`,
 *   `showWhen`, `clear` (drop both records), `reset` (show nothing: empty the other record,
 *   or drop a job not running that has none) and `dropRun` (drop a finished run saved as a
 *   step).
 */
export function runRecords(blank) {
  const job = shallowReactive(blank())
  const other = shallowRef(null)
  // {step, workflow (the workflow's real path)}, from the status's `study_step`.
  const studyStep = ref(null)
  const shownBy = shallowRef(null)
  const runShown = computed(() => !other.value || (shownBy.value?.value ?? true))
  const view = () => (runShown.value ? job : other.value)
  const target = () => other.value ?? job
  const fields = (keys) => Object.fromEntries(keys.map((key) => [key, computed({
    get: () => view()[key],
    set: (v) => { target()[key] = v },
  })]))
  const state = computed({ get: () => job.state, set: (v) => { job.state = v } })
  const shownState = computed(() => view().state)
  const error = computed({ get: () => view().error, set: (v) => { job.error = v } })
  const running = computed(() => job.state === 'running')

  /** Note the step the job's run is saved as (a status's `study_step`), the first time. */
  function saveAs(studyStepInfo) {
    if (!studyStepInfo || studyStep.value) return
    studyStep.value = {
      step: studyStepInfo.step,
      workflow: studyStepInfo.real_workflow ?? studyStepInfo.workflow,
    }
    other.value = shallowReactive(blank())
  }

  /** Drop the job's record and the other one. */
  function clear() {
    Object.assign(job, blank())
    other.value = null
    studyStep.value = null
  }

  /**
   * Show no results: empty the other record, or, for a job with none, drop it unless it is
   * running. Returns whether the job was dropped, so the store can stop following it.
   */
  function reset() {
    if (other.value) Object.assign(other.value, blank())
    else if (!running.value) {
      clear()
      return true
    }
    return false
  }

  /**
   * Drop a finished or stopped run saved as a step, for a newer run of that step (a workflow
   * run): what the app writes from now on is shown wherever the job's run was. Returns whether
   * it was dropped, so the store can stop following it.
   */
  function dropRun() {
    if (!other.value || running.value) return false
    clear()
    return true
  }

  /**
   * Say where the job's run is shown, when it has a record of its own.
   *
   * @param {import('vue').Ref<boolean>} shown - True where the run is shown.
   */
  function showWhen(shown) {
    shownBy.value = shown
  }

  return {
    job, studyStep, runShown, view, target, fields, state, shownState, error, running,
    saveAs, clear, reset, dropRun, showWhen,
  }
}
