import { ref, computed, shallowReactive, shallowRef } from 'vue'
import {
  startCalibration,
  getCalibrationStatus,
  getCalibrationProgress,
  cancelCalibration,
  calibratedModelUrl as apiCalibratedModelUrl,
} from '../lib/api'

/**
 * Apply calibrated best-fit values to the slider store: update existing
 * sliders, and add a slider for any calibrated param without one (using its
 * params_for_id min/max when known, else a range around the value).
 *
 * CA names every member of a grouped parameter in its best fit (one value, each
 * member qname), so a group arrives here as several entries that must land on
 * the one slider (#193). `spec.primary` says which slider that is; the repeated
 * writes are the same value, so applying them all is harmless.
 */
/**
 * Best-fit values as *physical* model values, for a best-fit run.
 *
 * `bestParams` carries the raw slot value per member qname — for a modifier
 * that is θ at every member, which is right for slider write-back (the anchor
 * slider holds θ) but wrong to hand a simulation. This expands each modifier's
 * targets to aᵢ·θ + bᵢ, CA's `affine` coefficients in the run's `modifiers`
 * metadata. A record without them is a scale's, θ·baselineᵢ; any other target
 * is left out. `physical_params` (ca_run_history.py) is the server's copy.
 */
export function expandBestFitParams(bestParams, modifiers) {
  const out = { ...(bestParams || {}) }
  for (const m of modifiers || []) {
    const theta = m.theta
    if (theta == null) continue
    const isScale = (m.operation ?? 'scale') === 'scale'
    const slopes = m.affine?.a ?? (isScale ? m.baselines : null)
    ;(m.targets || []).forEach((target, i) => {
      if (slopes?.[i] != null) out[target] = slopes[i] * theta + (m.affine?.b?.[i] ?? 0)
      else delete out[target]
    })
  }
  return out
}

/**
 * Put a best fit on the sliders. `modifiers` are its run's: their theta goes only to a
 * modifier's slider, and a parameter with a slider of its own, or none, gets its fitted value.
 */
export function applyBestParams(slidersStore, paramSpecs, bestParams, modifiers = []) {
  const physical = expandBestFitParams(bestParams, modifiers)
  for (const [qname, raw] of Object.entries(bestParams || {})) {
    const spec = paramSpecs?.[qname]
    const value = spec?.kind === 'modifier' ? raw : physical[qname]
    if (value == null) continue
    const target = spec?.primary ?? qname
    if (slidersStore.sliders[target]) {
      slidersStore.setValue(target, value)
      continue
    }
    if (spec) {
      slidersStore.addSlider(target, {
        min: spec.min,
        max: spec.max,
        value,
        qnames: spec.qnames,
      })
    } else {
      const span = Math.abs(value) || 1
      slidersStore.addSlider(qname, { min: value - span, max: value + span, value })
    }
  }
}

/** An empty calibration record: the store's fields, as a run that has not started has them. */
function blank() {
  return {
    state: 'idle', // idle | running | done | error | cancelled
    lines: [],
    bestParams: null,
    // Modifier metadata from the finished run ({name, anchor, targets, operation,
    // baselines, affine, theta}); [] for runs without modifiers (#208).
    bestModifiers: [],
    cost: null,
    error: '',
    // Path (server-side) of the calibrated CellML saved on finish (issue #114); a
    // truthy value means a downloadable model exists for this job.
    calibratedModelPath: null,
    // Live per-generation history for the Progress tab charts.
    costHistory: [], // [[best, …top-10], …] one row per generation
    paramHistory: { paramNames: [], generations: [] },
    // Per-start cost curves for multi-start gradient descent: startCosts[start] =
    // [cost per iteration]. Empty for GA / single-start runs.
    startCosts: [],
    // Per-start parameter trajectories for multi-start gradient descent:
    // { param_names, starts } where starts[start][iteration] = [val per param].
    startParams: { param_names: [], starts: [] },
    // Cost-gradient (dJ/dp) history for gradient-based runs, used by the Progress
    // tab's cost/gradient toggle. Single-start: one gradient vector per iteration.
    // Multi-start: { param_names, starts } like startParams. Empty for GA runs.
    gradHistory: [],
    startGrads: { param_names: [], starts: [] },
    // Final per-observable fit errors for the Analysis tab bar charts.
    percentError: null, // [number] one per observable
    stdError: null, // [number] one per observable
    errorLabels: [], // display names, one per observable
    // The best fit against the obs_data's held-out data (CA #535), or null when it
    // held none: {items: [...]} as CA's validation_results.json has it.
    validation: null,
  }
}

/** Drives a calibration job: start, poll status, expose streamed log + result. */
export function useCalibration(options = {}) {
  const intervalMs = options.intervalMs ?? 1000
  // A calibration's results, as records of the fields below. The job's record is what its
  // polls write. A run saved as a study-workflow step has a second record for everything else
  // (results read from disk, a workflow run's progress), and its own record is shown only
  // where the app says (`showWhen`): on its step's tab, so another step's tab shows none of it.
  const job = shallowReactive(blank())
  const other = shallowRef(null)
  // The workflow step the job's run is saved as ({step, workflow}, from the status's
  // `study_step`, the workflow's real path), or null: known from the first status read.
  const studyStep = ref(null)
  const shownBy = shallowRef(null)
  const runShown = computed(() => !other.value || (shownBy.value?.value ?? true))
  const view = () => (runShown.value ? job : other.value)
  const target = () => other.value ?? job
  // Each field as the app reads it (the record shown) and writes it (the record not the job's).
  const field = (key) => computed({ get: () => view()[key], set: (v) => { target()[key] = v } })
  const {
    lines, bestParams, bestModifiers, cost, calibratedModelPath, costHistory,
    paramHistory, startCosts, startParams, gradHistory, startGrads, percentError, stdError,
    errorLabels, validation,
  } = Object.fromEntries(Object.keys(job).filter((k) => k !== 'state' && k !== 'error').map((k) => [k, field(k)]))
  // The job's state (idle | running | done | error | cancelled), and the state shown.
  const state = computed({ get: () => job.state, set: (v) => { job.state = v } })
  const shownState = computed(() => view().state)
  // The error shown; one written (a run refused before it starts) is the job's.
  const error = computed({ get: () => view().error, set: (v) => { job.error = v } })
  const running = computed(() => job.state === 'running')

  let jobId = null
  const jobIdRef = ref(null) // reactive mirror of jobId for computed URLs
  let offset = 0
  let timer = null

  /** Drop the job, its run and the other record: nothing calibrated is shown. */
  function clear() {
    if (timer) clearTimeout(timer)
    timer = null
    jobId = null
    jobIdRef.value = null
    offset = 0
    Object.assign(job, blank())
    other.value = null
    studyStep.value = null
  }

  /**
   * Show no calibration: empty the record that is not the job's run, or, for a job whose
   * run has no record of its own, drop it unless it is running.
   */
  function reset() {
    if (other.value) Object.assign(other.value, blank())
    else if (!running.value) clear()
  }

  /**
   * Drop a finished or stopped run saved as a step, for a newer run of that step (a workflow
   * run): what the app writes from now on is shown wherever the job's run was.
   */
  function dropRun() {
    if (other.value && !running.value) clear()
  }

  /**
   * Put a progress payload into a record, however it was obtained.
   *
   * Shared by the live poll and by reopening a finished run from its outputs
   * directory (#255): CA writes the same history either way, and a run loaded
   * from disk that drew an empty Progress tab was only ever missing this call.
   * One mapping, so the two cannot disagree about which key feeds which chart.
   */
  function progressInto(rec, p) {
    if (!p) return
    rec.costHistory = p.cost_history ?? []
    rec.startCosts = p.start_costs ?? []
    rec.startParams = p.start_params ?? { param_names: [], starts: [] }
    rec.gradHistory = p.grad_history ?? []
    rec.startGrads = p.start_grads ?? { param_names: [], starts: [] }
    rec.paramHistory = {
      paramNames: p.param_names ?? [],
      generations: p.param_history ?? [],
    }
  }

  /** Put a progress payload (results read from disk, a workflow run's) into the store. */
  function applyProgress(p) {
    progressInto(target(), p)
  }

  async function fetchProgress() {
    if (!jobId) return
    try {
      progressInto(job, await getCalibrationProgress(jobId))
    } catch {
      /* history not written yet (early run) or job gone; keep last values */
    }
  }

  async function start(modelId, settings, currentParams = null) {
    clear()
    job.state = 'running'
    try {
      const { job_id } = await startCalibration(modelId, settings, currentParams)
      jobId = job_id
      jobIdRef.value = job_id
      await poll()
    } catch (e) {
      job.state = 'error'
      job.error = e?.response?.data?.detail || String(e)
    }
  }

  async function poll() {
    if (!jobId) return
    try {
      const s = await getCalibrationStatus(jobId, offset)
      if (s.study_step && !studyStep.value) {
        studyStep.value = {
          step: s.study_step.step,
          workflow: s.study_step.real_workflow ?? s.study_step.workflow,
        }
        other.value = shallowReactive(blank())
      }
      if (s.lines?.length) {
        job.lines = job.lines.concat(s.lines)
        offset = s.next_offset
      }
      await fetchProgress()
      if (s.state === 'running') {
        job.state = 'running'
        timer = setTimeout(poll, intervalMs)
      } else {
        // Populate the results BEFORE flipping `state` to its terminal value.
        // Watchers keyed on `state` (e.g. App.vue applying best-fit values to
        // the sliders) read `bestParams` synchronously when the state change
        // fires, so it must already be set — otherwise they see a stale null
        // and the sliders never update.
        job.bestParams = s.best_params
        job.bestModifiers = s.modifiers ?? []
        job.cost = s.cost
        job.calibratedModelPath = s.calibrated_model_path || null
        job.percentError = s.percent_error
        job.stdError = s.std_error
        job.errorLabels = s.error_labels ?? []
        job.validation = s.validation ?? null
        job.error = s.error || ''
        job.state = s.state
      }
    } catch (e) {
      job.state = 'error'
      job.error = e?.response?.data?.detail || String(e)
    }
  }

  async function cancel() {
    if (timer) clearTimeout(timer)
    timer = null
    if (jobId) {
      try {
        await cancelCalibration(jobId)
      } catch {
        /* best effort */
      }
      job.state = 'cancelled'
      timer = setTimeout(followStopped, intervalMs)
    }
  }

  /**
   * A stopped run's best-so-far error vectors are written after it stops (the server
   * says `errors_pending` until then): keep reading its status until they are, for the
   * Analysis tab's error bars.
   */
  async function followStopped() {
    timer = null
    if (!jobId) return
    try {
      const s = await getCalibrationStatus(jobId, offset)
      if (s.lines?.length) {
        job.lines = job.lines.concat(s.lines)
        offset = s.next_offset
      }
      if (s.errors_pending) {
        timer = setTimeout(followStopped, intervalMs)
        return
      }
      job.percentError = s.percent_error ?? null
      job.stdError = s.std_error ?? null
      job.errorLabels = s.error_labels ?? []
    } catch {
      /* the job is gone: the stopped run stands without its errors */
    }
  }

  // Download URL for the job's saved calibrated model, while its run is shown; else null (#114).
  const calibratedModelUrl = computed(() =>
    jobIdRef.value && view() === job && job.calibratedModelPath
      ? apiCalibratedModelUrl(jobIdRef.value)
      : null,
  )

  /**
   * Say where the job's run is shown, when it has a record of its own.
   *
   * @param {import('vue').Ref<boolean>} shown - True where the run is shown.
   */
  function showWhen(shown) {
    shownBy.value = shown
  }

  return {
    state,
    shownState,
    lines,
    bestParams,
    bestModifiers,
    cost,
    calibratedModelPath,
    calibratedModelUrl,
    error,
    costHistory,
    startCosts,
    startParams,
    gradHistory,
    startGrads,
    paramHistory,
    percentError,
    stdError,
    errorLabels,
    validation,
    studyStep,
    runShown,
    showWhen,
    dropRun,
    running,
    applyProgress,
    start,
    cancel,
    reset,
  }
}
