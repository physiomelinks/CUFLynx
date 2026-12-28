import { ref, computed } from 'vue'
import {
  startSensitivity,
  getSensitivityStatus,
  cancelSensitivity,
  getSobolProgress,
} from '../lib/api'
import { useSobolFollow } from '../lib/sobolProgress'

/**
 * Drives a sensitivity-analysis job: start, poll status, expose the streamed
 * log + the final indices. Trimmed sibling of useCalibration — the engines emit
 * no per-iteration history, so there's just a terminal log followed by the final
 * heatmap data.
 *
 * Completed runs are *accumulated* into `results` (newest last) rather than
 * overwriting each other, so the user can keep e.g. a global Sobol run and a
 * local finite-difference run side by side and switch between them to compare
 * (and eventually different gradient sources). `selectedId` picks which saved
 * run the heatmap shows; `indices`/`paramNames`/`outputNames` are derived from
 * it so the AnalysisPanel needs no special-casing.
 */
export function useSensitivity(options = {}) {
  const intervalMs = options.intervalMs ?? 1000
  const state = ref('idle') // idle | running | done | error | cancelled
  const lines = ref([])
  const error = ref('')
  // CA's progress.json of the running (or last) Sobol run, and its design and convergence.
  const progress = ref(null)
  // The study-workflow step the last run is saved as (the status's `study_step.step`), or null.
  const step = ref(null)
  const sobol = useSobolFollow((id) => getSobolProgress(id), options)

  // Accumulated history of completed runs + which one is shown.
  const results = ref([]) // [{ id, label, at, method, settings, indices, paramNames, outputNames }]
  const selectedId = ref(null)

  let jobId = null
  let offset = 0
  let timer = null
  let nextId = 1
  let pendingSettings = null

  // The selected run drives the heatmap (kept as computeds for the panel).
  const selected = computed(
    () => results.value.find((r) => r.id === selectedId.value) ?? null,
  )
  const indices = computed(() => selected.value?.indices ?? null)
  const paramNames = computed(() => selected.value?.paramNames ?? [])
  const outputNames = computed(() => selected.value?.outputNames ?? [])
  // Local SA only: the nominal (linearisation) point the run was taken about, and
  // a short description of where it came from (current / best fit / bounds).
  const nominal = computed(() => selected.value?.nominal ?? null)
  const nominalSource = computed(() => selected.value?.nominalSource ?? null)
  const mayBeWrong = computed(() => selected.value?.mayBeWrong === true)
  // The outputs that are prediction features (include_prediction_items), for a tag.
  const predictionOutputs = computed(() => selected.value?.predictionOutputs ?? [])

  // Human-readable label summarising what produced a run, so saved runs are
  // distinguishable in the comparison selector.
  // `resolved` is the gradient method the run actually used, which is not always
  // what was asked for: the request may say 'auto' (circulatory_autogen's own
  // default spelling), and 'auto' names no arm — a label reading "Local · auto"
  // says nothing about what produced the numbers. The backend reports the
  // resolved arm once the run finishes, so prefer it, falling back to the
  // request for a run that never reported one.
  function makeLabel(id, settings, resolved = null) {
    const s = settings ?? {}
    if (s.method === 'local') {
      const parts = ['Local', (resolved || s.gradient_method || 'FD'), (s.nominal ?? 'current')]
      if (s.run_calibration_first) parts.push('calib-first')
      if (s.include_prediction_items) parts.push('+predictions')
      return `#${id} ${parts.join(' · ')}`
    }
    if (s.method === 'sobol') {
      const label = `#${id} Sobol · ${s.sample_type ?? 'saltelli'} · n${s.num_samples ?? '?'}`
      // Its outputs include the prediction features, so it is not the same study
      // as a run without them -- say so in the comparison selector.
      return s.include_prediction_items ? `${label} · +predictions` : label
    }
    return `#${id} ${s.method ?? 'run'}`
  }

  // Clears the live-run transient state only; saved results are preserved.
  function reset() {
    if (timer) clearTimeout(timer)
    timer = null
    jobId = null
    offset = 0
    state.value = 'idle'
    lines.value = []
    error.value = ''
    progress.value = null
    step.value = null
    sobol.reset()
  }

  function clearResults() {
    results.value = []
    selectedId.value = null
  }

  function removeResult(id) {
    results.value = results.value.filter((r) => r.id !== id)
    if (selectedId.value === id) {
      selectedId.value = results.value.length
        ? results.value[results.value.length - 1].id
        : null
    }
  }

  function selectResult(id) {
    if (results.value.some((r) => r.id === id)) selectedId.value = id
  }

  function saveResult(s) {
    const id = nextId++
    results.value = [
      ...results.value,
      {
        id,
        label: makeLabel(id, pendingSettings, s.gradient_method),
        at: new Date().toLocaleTimeString(),
        method: pendingSettings?.method ?? null,
        settings: pendingSettings ? { ...pendingSettings } : null,
        indices: s.indices,
        paramNames: s.param_names ?? [],
        outputNames: s.output_names ?? [],
        nominal: s.nominal ?? null,
        nominalSource: s.nominal_source ?? null,
        predictionOutputs: s.prediction_outputs ?? [],
      },
    ]
    selectedId.value = id
  }

  /**
   * Add a run that was read off disk rather than produced this session (#255).
   *
   * `indices`, `paramNames` and `outputNames` are *computed* off the selected
   * result -- assigning to them silently did nothing, which is exactly how a
   * loaded directory filled every other panel and left the heatmap empty. The
   * only way into the panel is a saved result, so loading makes one.
   *
   * Keyed by where it came from: clicking Load twice on the same directory
   * refreshes that entry instead of stacking identical copies beside it, while
   * a different directory (or a different run in it) is a separate run to
   * compare against, which is what `results` is for.
   */
  function addLoadedResult(payload, { label, source, method = null } = {}) {
    if (!payload?.indices) return null
    if (source) results.value = results.value.filter((r) => r.source !== source)
    const id = nextId++
    results.value = [
      ...results.value,
      {
        id,
        label: label || 'Loaded',
        source: source ?? null,
        at: new Date().toLocaleTimeString(),
        method,
        settings: null,
        indices: payload.indices,
        paramNames: payload.param_names ?? [],
        outputNames: payload.output_names ?? [],
        nominal: payload.nominal ?? null,
        nominalSource: payload.nominal_source ?? null,
        predictionOutputs: payload.prediction_outputs ?? [],
        // a reopened local result from before the fix of #741 that can be wrong (#747)
        mayBeWrong: payload.may_be_wrong === true,
      },
    ]
    selectedId.value = id
    return id
  }

  async function start(modelId, settings, currentParams = null) {
    reset()
    pendingSettings = settings ? { ...settings } : null
    state.value = 'running'
    try {
      const { job_id } = await startSensitivity(modelId, settings, currentParams)
      jobId = job_id
      sobol.follow(jobId)
      await poll()
    } catch (e) {
      state.value = 'error'
      error.value = e?.response?.data?.detail || String(e)
    }
  }

  async function poll() {
    if (!jobId) return
    try {
      const s = await getSensitivityStatus(jobId, offset)
      step.value = s.study_step?.step ?? null
      if (s.lines?.length) {
        lines.value = lines.value.concat(s.lines)
        offset = s.next_offset
      }
      state.value = s.state
      progress.value = s.progress ?? null
      if (s.state === 'running') {
        timer = setTimeout(poll, intervalMs)
      } else {
        sobol.finish(jobId)
        // Save (rather than overwrite) a successful run so it can be compared.
        if (s.state === 'done' && s.indices) saveResult(s)
        error.value = s.error || ''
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
        await cancelSensitivity(jobId)
        sobol.finish(jobId)
        // the last word on how far it got: its progress now reads stopped
        progress.value = (await getSensitivityStatus(jobId, offset)).progress ?? null
      } catch {
        /* best effort */
      }
      state.value = 'cancelled'
    }
  }

  const running = computed(() => state.value === 'running')

  return {
    state,
    lines,
    indices,
    paramNames,
    outputNames,
    nominal,
    nominalSource,
    mayBeWrong,
    predictionOutputs,
    error,
    step,
    running,
    progress,
    sobolProgress: sobol.data,
    results,
    selectedId,
    selectResult,
    removeResult,
    clearResults,
    addLoadedResult,
    start,
    cancel,
    reset,
  }
}
