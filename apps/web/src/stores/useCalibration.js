import { ref, computed } from 'vue'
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

/** Drives a calibration job: start, poll status, expose streamed log + result. */
export function useCalibration(options = {}) {
  const intervalMs = options.intervalMs ?? 1000
  const state = ref('idle') // idle | running | done | error | cancelled
  const lines = ref([])
  const bestParams = ref(null)
  // Modifier metadata from the finished run ({name, anchor, targets, operation,
  // baselines, affine, theta}); [] for runs without modifiers (#208).
  const bestModifiers = ref([])
  const cost = ref(null)
  const error = ref('')
  // Path (server-side) of the calibrated CellML saved on finish (issue #114); a
  // truthy value means a downloadable model exists for this job.
  const calibratedModelPath = ref(null)
  // Live per-generation history for the Progress tab charts.
  const costHistory = ref([]) // [[best, …top-10], …] one row per generation
  const paramHistory = ref({ paramNames: [], generations: [] })
  // Per-start cost curves for multi-start gradient descent: startCosts[start] =
  // [cost per iteration]. Empty for GA / single-start runs.
  const startCosts = ref([])
  // Per-start parameter trajectories for multi-start gradient descent:
  // { param_names, starts } where starts[start][iteration] = [val per param].
  // Empty for GA / single-start runs.
  const startParams = ref({ param_names: [], starts: [] })
  // Cost-gradient (dJ/dp) history for gradient-based runs, used by the Progress
  // tab's cost/gradient toggle. Single-start: one gradient vector per iteration.
  // Multi-start: { param_names, starts } like startParams. Empty for GA runs.
  const gradHistory = ref([])
  const startGrads = ref({ param_names: [], starts: [] })
  // Final per-observable fit errors for the Analysis tab bar charts.
  const percentError = ref(null) // [number] one per observable
  const stdError = ref(null) // [number] one per observable
  const errorLabels = ref([]) // display names, one per observable
  // The best fit against the obs_data's held-out data (CA #535), or null when it
  // held none: {items: [...]} as CA's validation_results.json has it.
  const validation = ref(null)
  // The study-workflow step this run is saved as (the status's `study_step.step`), or null.
  const step = ref(null)

  let jobId = null
  const jobIdRef = ref(null) // reactive mirror of jobId for computed URLs
  let offset = 0
  let timer = null

  function reset() {
    if (timer) clearTimeout(timer)
    timer = null
    jobId = null
    jobIdRef.value = null
    offset = 0
    state.value = 'idle'
    lines.value = []
    bestParams.value = null
    bestModifiers.value = []
    cost.value = null
    calibratedModelPath.value = null
    error.value = ''
    costHistory.value = []
    startCosts.value = []
    startParams.value = { param_names: [], starts: [] }
    gradHistory.value = []
    startGrads.value = { param_names: [], starts: [] }
    paramHistory.value = { paramNames: [], generations: [] }
    percentError.value = null
    stdError.value = null
    errorLabels.value = []
    validation.value = null
    step.value = null
  }

  /**
   * Put a progress payload into the store, however it was obtained.
   *
   * Shared by the live poll and by reopening a finished run from its outputs
   * directory (#255): CA writes the same history either way, and a run loaded
   * from disk that drew an empty Progress tab was only ever missing this call.
   * One mapping, so the two cannot disagree about which key feeds which chart.
   */
  function applyProgress(p) {
    if (!p) return
    costHistory.value = p.cost_history ?? []
    startCosts.value = p.start_costs ?? []
    startParams.value = p.start_params ?? { param_names: [], starts: [] }
    gradHistory.value = p.grad_history ?? []
    startGrads.value = p.start_grads ?? { param_names: [], starts: [] }
    paramHistory.value = {
      paramNames: p.param_names ?? [],
      generations: p.param_history ?? [],
    }
  }

  async function fetchProgress() {
    if (!jobId) return
    try {
      applyProgress(await getCalibrationProgress(jobId))
    } catch {
      /* history not written yet (early run) or job gone; keep last values */
    }
  }

  async function start(modelId, settings, currentParams = null) {
    reset()
    state.value = 'running'
    try {
      const { job_id } = await startCalibration(modelId, settings, currentParams)
      jobId = job_id
      jobIdRef.value = job_id
      await poll()
    } catch (e) {
      state.value = 'error'
      error.value = e?.response?.data?.detail || String(e)
    }
  }

  async function poll() {
    if (!jobId) return
    try {
      const s = await getCalibrationStatus(jobId, offset)
      step.value = s.study_step?.step ?? null
      if (s.lines?.length) {
        lines.value = lines.value.concat(s.lines)
        offset = s.next_offset
      }
      await fetchProgress()
      if (s.state === 'running') {
        state.value = 'running'
        timer = setTimeout(poll, intervalMs)
      } else {
        // Populate the results BEFORE flipping `state` to its terminal value.
        // Watchers keyed on `state` (e.g. App.vue applying best-fit values to
        // the sliders) read `bestParams` synchronously when the state change
        // fires, so it must already be set — otherwise they see a stale null
        // and the sliders never update.
        bestParams.value = s.best_params
        bestModifiers.value = s.modifiers ?? []
        cost.value = s.cost
        calibratedModelPath.value = s.calibrated_model_path || null
        percentError.value = s.percent_error
        stdError.value = s.std_error
        errorLabels.value = s.error_labels ?? []
        validation.value = s.validation ?? null
        error.value = s.error || ''
        state.value = s.state
      }
    } catch (e) {
      state.value = 'error'
      error.value = e?.response?.data?.detail || String(e)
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
      state.value = 'cancelled'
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
        lines.value = lines.value.concat(s.lines)
        offset = s.next_offset
      }
      if (s.errors_pending) {
        timer = setTimeout(followStopped, intervalMs)
        return
      }
      percentError.value = s.percent_error ?? null
      stdError.value = s.std_error ?? null
      errorLabels.value = s.error_labels ?? []
    } catch {
      /* the job is gone: the stopped run stands without its errors */
    }
  }

  const running = computed(() => state.value === 'running')
  // Download URL for the saved calibrated model, or null when none exists (#114).
  const calibratedModelUrl = computed(() =>
    jobIdRef.value && calibratedModelPath.value
      ? apiCalibratedModelUrl(jobIdRef.value)
      : null,
  )

  return {
    state,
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
    step,
    running,
    applyProgress,
    start,
    cancel,
    reset,
  }
}
