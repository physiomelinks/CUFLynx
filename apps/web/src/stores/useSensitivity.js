import { computed } from 'vue'
import {
  startSensitivity,
  getSensitivityStatus,
  cancelSensitivity,
  getSobolProgress,
} from '../lib/api'
import { useSobolFollow } from '../lib/sobolProgress'
import { runRecords } from '../lib/runRecords'

/** An empty sensitivity record: the store's fields, as a run that has not started has them. */
function blank() {
  return {
    state: 'idle', // idle | running | done | error | cancelled
    lines: [],
    error: '',
    // CA's progress.json of the running (or last) Sobol run, and its design and convergence.
    progress: null,
    // Completed runs, newest last: [{ id, label, at, method, settings, indices, paramNames, outputNames }]
    results: [],
    selectedId: null,
  }
}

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
 *
 * A run saved as a study-workflow step keeps its own record, shown only on that step's tab
 * (lib/runRecords.js, #836): its history holds only its own result. Runs not saved as a step
 * accumulate in one history.
 */
export function useSensitivity(options = {}) {
  const intervalMs = options.intervalMs ?? 1000
  const rec = runRecords(blank)
  const { job, studyStep, runShown, view, target, state, shownState, error, running, showWhen } = rec
  const { lines, progress, results, selectedId } = rec.fields(['lines', 'progress', 'results', 'selectedId'])
  const sobol = useSobolFollow((id) => getSobolProgress(id), options)
  // The Sobol run followed, while the job's run is shown.
  const sobolProgress = computed(() => (runShown.value ? sobol.data.value : null))

  let jobId = null
  let offset = 0
  let timer = null
  // The step the run before this one was saved as ({step, workflow}, or null).
  let keptFrom = null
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

  /** Stop following the job's run. */
  function stop() {
    if (timer) clearTimeout(timer)
    timer = null
    jobId = null
    offset = 0
    sobol.reset()
  }

  /** Show no run: the other record emptied, or a job not running (and its history) dropped. */
  function reset() {
    if (rec.reset()) stop()
  }

  /** Drop a finished run saved as a step, for a newer run of that step (a workflow run). */
  function dropRun() {
    if (rec.dropRun()) stop()
  }

  function clearResults() {
    view().results = []
    view().selectedId = null
  }

  function removeResult(id) {
    const shown = view()
    shown.results = shown.results.filter((r) => r.id !== id)
    if (shown.selectedId === id) {
      shown.selectedId = shown.results.length ? shown.results[shown.results.length - 1].id : null
    }
  }

  function selectResult(id) {
    if (view().results.some((r) => r.id === id)) view().selectedId = id
  }

  function saveResult(s) {
    const id = nextId++
    job.results = [
      ...job.results,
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
    job.selectedId = id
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
    const into = target()
    if (source) into.results = into.results.filter((r) => r.source !== source)
    const id = nextId++
    into.results = [
      ...into.results,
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
    into.selectedId = id
    return id
  }

  async function start(modelId, settings, currentParams = null) {
    stop()
    // the history so far is kept until the run's status says which step it is saved as
    const kept = { results: job.results, selectedId: job.selectedId }
    keptFrom = studyStep.value
    rec.clear()
    Object.assign(job, kept)
    pendingSettings = settings ? { ...settings } : null
    job.state = 'running'
    try {
      const { job_id } = await startSensitivity(modelId, settings, currentParams)
      jobId = job_id
      sobol.follow(jobId)
      await poll()
    } catch (e) {
      job.state = 'error'
      job.error = e?.response?.data?.detail || String(e)
    }
  }

  async function poll() {
    const id = jobId
    if (!id) return
    try {
      const s = await getSensitivityStatus(id, offset)
      if (id !== jobId) return // stopped, reset or restarted meanwhile
      if (s.study_step && !studyStep.value) {
        rec.saveAs(s.study_step)
        // runs saved as one step of one workflow are compared; another step's are not its own
        const same = keptFrom?.step === studyStep.value.step
          && keptFrom?.workflow === studyStep.value.workflow
        if (!same) Object.assign(job, { results: [], selectedId: null })
      }
      if (s.lines?.length) {
        job.lines = job.lines.concat(s.lines)
        offset = s.next_offset
      }
      job.state = s.state
      job.progress = s.progress ?? null
      if (s.state === 'running') {
        timer = setTimeout(poll, intervalMs)
      } else {
        sobol.finish(jobId)
        // Save (rather than overwrite) a successful run so it can be compared.
        if (s.state === 'done' && s.indices) saveResult(s)
        job.error = s.error || ''
      }
    } catch (e) {
      if (id !== jobId) return
      job.state = 'error'
      job.error = e?.response?.data?.detail || String(e)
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
        job.progress = (await getSensitivityStatus(jobId, offset)).progress ?? null
      } catch {
        /* best effort */
      }
      job.state = 'cancelled'
    }
  }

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
    shownState,
    studyStep,
    runShown,
    showWhen,
    running,
    progress,
    sobolProgress,
    results,
    selectedId,
    selectResult,
    removeResult,
    clearResults,
    addLoadedResult,
    start,
    cancel,
    reset,
    dropRun,
  }
}
