import { ref, computed, watch } from 'vue'
import { figureFunction } from '../lib/workflowFigures'
import { fixedFromEntries, runTargetFor, targetAfterRun } from '../lib/workflowTarget'
import {
  updateWorkflowFromArchive,
  cancelWorkflow,
  closeWorkflow,
  copyWorkflowStep,
  deleteWorkflowStep,
  listWorkflows,
  moveWorkflowStep,
  renameWorkflowStep,
  drawWorkflowLink,
  deleteWorkflowLink,
  placeWorkflowNode,
  placeWorkflowNodes,
  nameWorkflowColumn,
  setWorkflowDescription,
  writeWorkflowParameterSet,
  shiftWorkflowColumnNames,
  makeWorkflowSweep,
  setWorkflowValues,
  setWorkflowValueOrigin,
  calibrateWorkflowValue,
  editWorkflowValues,
  removeWorkflowPythonDerivation,
  setWorkflowPythonDerivation,
  combineWorkflowSteps,
  makeSharedFitStep,
  saveSharedFitStep,
  makeWorkflowFigure,
  chooseWorkflowParameters,
  calibrateWorkflowReduction,
  addWorkflowDraft,
  buildWorkflowTabs,
  deleteWorkflowDraft,
  errorMessage,
  followWorkingDir as postWorkingDir,
  getWorkflow,
  getWorkflowStatus,
  getWorkflowWarmUp,
  loadWorkflow,
  newWorkflowFile,
  openWorkflowView,
  runWorkflow,
  saveWorkflowStepInput,
  saveWorkflowStepSettings,
  unsetParameters,
  uploadWorkflow,
  workflowProvenanceUrl,
} from '../lib/api'

/** The tab id of the model a workflow's results are merged into (CA's TARGET_VIEW). */
export const TARGET_VIEW = 'target'

const ARRAY_SUFFIX = /_(module|vessel)_array\.(csv|json)$/

/** A model's file name: a module array is a path, or {module_array, parameters}. */
function arrayFile(model) {
  const path = typeof model === 'string' ? model : model?.module_array
  return path ? path.split(/[\\/]/).pop() : null
}

/** An external Python model's file name ({external_model_path}), or null. */
export function externalFile(model) {
  const path = model?.external_model_path
  return typeof path === 'string' && path ? path.split(/[\\/]/).pop() : null
}

/** The file name of a CellML workflow model (`cellml_model_path`), or null. */
export function cellmlFile(model) {
  const path = model?.cellml_model_path
  return typeof path === 'string' && path ? path.split(/[\\/]/).pop() : null
}

/**
 * A workflow model in a few words: a library module as "type · parameterisation", a
 * module array as its prefix (with `full`, as type / version / parameterisation, or the
 * array's file name), a selection of the target's instances by their names.
 */
export function modelLabel(model, full = false) {
  if (!model) return ''
  if (Array.isArray(model.select)) {
    return `${full ? 'selection of the target: ' : 'selection · '}${model.select.join(', ')}`
  }
  const file = arrayFile(model)
  if (file) return full ? file : file.replace(ARRAY_SUFFIX, '')
  const py = externalFile(model)
  if (py) return full ? `external Python model ${py}` : py
  const cellml = cellmlFile(model)
  if (cellml) return full ? `CellML model ${cellml}` : cellml
  return full
    ? `${model.module_type} / ${model.version} / ${model.parameterisation}`
    : `${model.module_type} · ${model.parameterisation}`
}

/** What a step that is not a calibration does, in a few words (CA's step kinds). */
export const KIND_WORDS = {
  sensitivity: 'sensitivity analysis',
  reduction: 'reduction',
  emulation: 'emulator',
  identifiability: 'identifiability',
  set: 'set by hand',
  sweep: 'parameter sweep',
  simulate: 'simulation',
  figure: 'figures',
}

/**
 * Why a step has no model to show, or '' when it has one: a reduction, a set step or a
 * figure step has none, and a sweep or simulation run on the target (`on_target`) has none
 * of its own.
 */
export function noViewReason(kind, fileStep) {
  if (kind === 'reduction') return 'a reduction has no model to show'
  if (kind === 'set') return 'a set step gives values to the target and has no model to show'
  if (kind === 'figure') return 'a figure step draws from other steps and has no model: its figures are in Analysis'
  if (kind === 'uq' && fileStep && !fileStep.obs_data) {
    return 'a uq step on a shared fit samples its parts together and has no model of its own: open its parts'
  }
  if ((kind === 'sweep' || kind === 'simulate') && fileStep?.on_target) {
    return `a ${kind === 'sweep' ? 'sweep' : 'simulation'} on the target has no model of its own: open the target`
  }
  return ''
}

/**
 * A reduction in a few words, from CA's options (the plan's `reduction`, else the file's
 * `settings.param_reduction_options`): a Sobol reduction keeps a fixed number, a PCA one
 * as many as its modes need, up to `n_params` when given.
 */
export function reductionWords(options) {
  const method = options?.method ?? 'sobol'
  const index = options?.index_type ?? 'ST'
  if (method === 'sobol') return `keeps the top ${options?.n_params ?? '?'} by Sobol ${index}`
  const most = options?.n_params != null ? `, at most ${options.n_params}` : ''
  return `${method === 'pca' ? 'PCA' : method} reduction by ${index}${most}`
}

/** A set step's values in a few words: "u_D = 0.1". */
export function setWords(entries) {
  return (entries ?? []).map((e) => `${e.parameter} = ${e.value}`).join(', ')
}

/** The keys by which a step takes something from another, as the step list reads them. */
export const SOURCE_WORDS = {
  emulator_from: 'on the emulator of',
  result_from: 'at the fit of',
  sensitivity_from: 'ranks the parameters of',
  params_for_id_from: 'fits what was kept by',
}

/**
 * What a selection step runs as, from CA's plan (`selection`): the library module of its
 * one instance, placed there, or the module array its instances form. '' for any other step.
 */
export function selectionWords(selection) {
  if (!selection) return ''
  if (selection.runs_as === 'library_module') {
    // `place` (CA #716); `vessel` from a CA before it
    return `runs as ${modelLabel(selection.module)} at ${selection.place ?? selection.vessel}`
  }
  return `runs as the module array of ${(selection.records ?? []).join(', ')}`
}

/**
 * The inputs a calibration step's file names none of: 'obs_data', 'params_for_id' (unless
 * it fits what a reduction kept). The Workflow tab offers to give it each.
 */
export function missingInputs(fileStep) {
  if (!fileStep || (fileStep.kind ?? 'calibration') !== 'calibration' || !fileStep.model) return []
  const missing = []
  if (!fileStep.obs_data) missing.push('obs_data')
  if (!fileStep.params_for_id && !fileStep.params_for_id_from) missing.push('params_for_id')
  return missing
}

/** The target's tab label: a module array's prefix, an external model's file, a module type. */
function targetLabel(target) {
  if (!target) return 'target'
  if (arrayFile(target) || externalFile(target) || cellmlFile(target)) return modelLabel(target)
  return target.module_type
}

function targetDetail(target) {
  if (!target) return 'target'
  if (arrayFile(target)) return `module array · ${arrayFile(target)}`
  if (externalFile(target)) return `external Python model · ${externalFile(target)}`
  if (cellmlFile(target)) return `CellML model · ${cellmlFile(target)}`
  return `supermodule · ${target.parameterisation}`
}

/**
 * One tab per step, in the order CA runs them, then the target.
 *
 * Built from CA's plan (which resolved each step against the module library) when
 * there is one, else from the file itself, so a workflow whose library is not set
 * still shows its steps.
 */
export function workflowTabs(described) {
  if (!described?.loaded) return []
  const planSteps = described.plan?.steps
  const fileSteps = described.workflow?.steps ?? []
  const steps = planSteps ?? fileSteps
  const target = described.plan?.target ?? described.workflow?.target ?? null
  const fileById = Object.fromEntries(fileSteps.map((f) => [f.id, f]))
  const tabs = steps.map((s) => {
    const kind = s.kind ?? 'calibration'
    const file = fileById[s.id]
    const noView = noViewReason(kind, file)
    let detail = modelLabel(s.model ?? file?.model)
    if (kind === 'reduction') {
      detail = reductionWords(s.reduction ?? file?.settings?.param_reduction_options)
    } else if (kind === 'set') {
      detail = setWords(s.set ?? file?.set)
    } else if (kind === 'figure') {
      detail = figureFunction(file ?? s)
    } else if (noView) {
      detail = 'on the target'
    }
    return {
    id: s.id,
    kind: 'step',
    // CA's step kind; a reduction, a set step and a sweep on the target have no model
    stepKind: kind,
    viewable: !noView,
    noViewReason: noView,
    label: s.id,
    detail,
    // a selection of the target's instances: what CA runs it as
    selection: selectionWords(s.selection),
    missing: missingInputs(fileById[s.id]),
    sources: Object.keys(SOURCE_WORDS)
      .filter((key) => s[key])
      .map((key) => ({ key, step: s[key] })),
    // where the step's model sits in the target: a submodule or module ('' or none: as is);
    // `vessel` is the key a CA before #716 used for `module`
    place: s.place ?? s.submodule ?? s.module ?? s.vessel ?? null,
    calibrates: s.calibrates ?? [],
    // CA's plan names every value a step is given ({from_step, model_name, in_step});
    // the file alone only names the steps.
    fixedFrom: fixedFromEntries(s, fileSteps).map((f) => (typeof f === 'string' ? { from_step: f } : f)),
    priorsFrom: (s.priors_from ?? []).map((p) =>
      typeof p === 'string' ? { step: p, kind: 'mvnormal' } : p,
    ),
    }
  })
  tabs.push({
    id: TARGET_VIEW,
    kind: 'target',
    stepKind: null,
    viewable: true,
    selection: '',
    missing: [],
    sources: [],
    label: targetLabel(target),
    detail: targetDetail(target),
    place: '',
    calibrates: [],
    fixedFrom: [],
    priorsFrom: [],
  })
  return tabs
}

/**
 * A step's state for its tab dot: the live run's word wins while there is one,
 * then CA's record of the run directory (done / not run, and stale when an input
 * changed since), with the last run's failed / cancelled the server keeps beside it.
 */
export function stepState(described, jobStates, stepId) {
  const live = jobStates?.[stepId]
  if (live && live !== 'reused') return live
  const recorded = described?.status?.steps?.[stepId]
  if (!recorded) return 'not_run'
  if (recorded.status === 'done') return recorded.stale ? 'stale' : 'done'
  if (recorded.status === 'failed' || recorded.status === 'cancelled') return recorded.status
  return 'not_run'
}

/**
 * Each step's status row (CA's, with the last run's saved `error` and `warning`), with the
 * live run's errors and solver warnings over it: a step the live run has reached shows
 * only what this run said of it.
 */
export function stepResults(described, jobStates = {}, jobErrors = {}, jobWarnings = {}) {
  const rows = { ...(described?.status?.steps ?? {}) }
  for (const id of Object.keys(jobStates ?? {})) {
    if (!rows[id] || ['queued', 'reused'].includes(jobStates[id])) continue
    const { error, warning, ...rest } = rows[id]
    rows[id] = rest
  }
  for (const [id, error] of Object.entries(jobErrors ?? {})) rows[id] = { ...rows[id], error }
  for (const [id, warning] of Object.entries(jobWarnings ?? {})) rows[id] = { ...rows[id], warning }
  return rows
}

/** The provenance files CA writes into a workflow run, as the server serves them. */
export const PROVENANCE_FILES = { svg: 'provenance.svg', graph: 'provenance_graph.json' }

/**
 * `{svg, graph}` URLs of the run's provenance that CA has written (null when neither). The
 * server gives each file's modification time, which each URL carries so a rerun's diagram
 * is fetched again rather than shown from the browser's cache.
 */
export function provenanceLinks(described) {
  const have = described?.provenance ?? {}
  const links = {}
  for (const [key, name] of Object.entries(PROVENANCE_FILES)) {
    if (have[key]) links[key] = workflowProvenanceUrl(name, have[key])
  }
  return Object.keys(links).length ? links : null
}

/**
 * Whether a run that was going has stopped, between two lists of job states (`running`,
 * `done`, ...): each calibration, sensitivity and UQ run is a step of the study workflow,
 * so the open workflow is re-read when one ends.
 */
export function anyRunEnded(now, before) {
  return !!before && now.some((state, i) => before[i] === 'running' && state !== 'running')
}

/** Drives the open calibration workflow: load, tabs, run and poll. */
/**
 * What a workflow being opened is called: the workflow listed for its path, else its file's
 * folder (a workflow file is always calibration_workflow.json, or <name>_calibration_workflow.json),
 * the run directory's name, or the uploaded file's.
 */
export function openingName({ path = '', runDir = '', file = null }, listed = []) {
  const found = path && listed.find((w) => w.path === path)
  if (found?.name) return found.name
  if (file?.name) return file.name
  const parts = (path || runDir).split(/[\\/]/).filter(Boolean)
  const last = parts.at(-1) ?? ''
  if (!path) return last || 'the workflow'
  const stem = last.replace(/_?calibration_workflow\.json$/, '')
  return stem || parts.at(-2) || 'the workflow'
}

export function useWorkflow(options = {}) {
  const intervalMs = options.intervalMs ?? 1000
  const described = ref({ loaded: false })
  const busy = ref(false)
  // The workflow being opened, named for the user ('enterocyte'), or '' (#585): an open takes
  // seconds, and without a word the app looks frozen.
  const opening = ref('')
  const error = ref('')
  const selected = ref(null)
  const view = ref(null) // the open tab's workflow_view from the server
  // A calibration_workflow.json an imported archive carried ({filename, path, origin?}).
  const offered = ref(null)
  // What updating the workflow an archive was sent from did (#640), until another opens.
  const updated = ref(null)
  // A step whose model has parameters nothing gives a value ({step_id, names}), from
  // opening its tab or from a run: a protocol in its obs_data sets them.
  const unset = ref(null)

  const jobState = ref('idle') // idle | running | done | error | cancelled
  const jobStates = ref({})
  // the live run's {step: error} of every failed step, and {step: "N simulations failed"}
  const jobErrors = ref({})
  const jobWarnings = ref({})
  // This run's steps: {id: {kind, started_at, best_cost, duration_s}} (CA's step events), and
  // the running calibration step's progress ({step, cost_history, ...}) or null.
  const stepInfo = ref({})
  const stepProgress = ref(null)
  const currentStep = ref(null)
  const lines = ref([])
  const jobError = ref('')
  // What setting the run's step up left out, for the user (the configure answer's notices)
  const jobNotices = ref([])
  let jobId = null
  let offset = 0
  let timer = null

  const loaded = computed(() => !!described.value?.loaded)
  const tabs = computed(() => workflowTabs(described.value))
  const running = computed(() => jobState.value === 'running')
  const name = computed(
    () => described.value?.workflow?.workflow_name ?? described.value?.plan?.workflow_name ?? '',
  )
  // The run's provenance diagram and graph, by URL, once CA has written them.
  const provenance = computed(() => provenanceLinks(described.value))
  // each step's status row with its error and solver warning (stepResults)
  const results = computed(() =>
    stepResults(described.value, jobStates.value, jobErrors.value, jobWarnings.value))

  async function guarded(fn) {
    busy.value = true
    error.value = ''
    try {
      return await fn()
    } catch (e) {
      error.value = errorMessage(e)
      return null
    } finally {
      busy.value = false
    }
  }

  // Every time the chart is set, counted: a re-read answered after an edit is out of date.
  let shown = 0
  watch(described, () => { shown += 1 }, { flush: 'sync' })
  // a run's notices are of the workflow it ran: another workflow shown drops them (#766)
  let noticesOf = null
  watch(() => described.value?.path, (path) => {
    if (!path) return
    if (noticesOf && path !== noticesOf) jobNotices.value = []
    noticesOf = path
  }, { flush: 'sync' })

  // The workflow the page load closed ({name, path, run_dir}), until one is opened.
  const closedOnLoad = ref(null)

  // The workflow the server still had open when the page loaded, until it is used here
  // (`touch`: a step opened or run; an edit or another workflow sets the chart anew).
  let carried = null
  const touch = () => { carried = null }
  const carriedOver = () => !!carried && described.value === carried
  /** Set the chart to a re-read of the open workflow, which is not a use of it. */
  function setReread(d, onLoad = false) {
    const still = onLoad || carriedOver()
    described.value = d
    carried = still && d.path ? described.value : null
  }

  /**
   * Re-read the open workflow in the background. It is not an edit, so it leaves `busy`
   * alone (that would grey out every box's controls for as long as the server takes, and
   * a server building the boxes' views can take many seconds), and an answer that arrives
   * after an edit has set the chart is dropped: it was described before the edit, so it
   * would put back a box just deleted.
   */
  async function refresh({ onLoad = false } = {}) {
    const at = shown
    error.value = ''
    let d
    try {
      d = await getWorkflow()
    } catch (e) {
      error.value = errorMessage(e)
      return null
    }
    if (shown !== at) return described.value
    if (d) setReread(d, onLoad)
    return d
  }

  async function open({ path = '', runDir = '', file = null, workingDir = '' }) {
    opening.value = openingName({ path, runDir, file }, workflows.value)
    let d
    try {
      d = await guarded(() =>
        file ? uploadWorkflow(file, workingDir) : loadWorkflow({ path, runDir, workingDir }),
      )
    } finally {
      opening.value = ''
    }
    if (d) {
      described.value = d
      closedOnLoad.value = null
      selected.value = null
      view.value = null
      // kept while its workflow is the open one: how the study's model differs still holds
      if (d.path !== offered.value?.path) offered.value = null
      updated.value = null
      unset.value = null
      resetJob()
      // another workflow opened: show it, rather than the blank chart of a new one
      if (target.value.mode === 'new_workflow') target.value = { mode: 'default' }
    }
    return d
  }

  /**
   * Update the workflow the offered archive was sent from with the archive's changes, then
   * open it (#640). Its description, or null (`error` says why).
   */
  async function updateFromOffered(workingDir) {
    const archive = offered.value?.path
    if (!archive) return null
    const report = await guarded(() => updateWorkflowFromArchive(archive, workingDir))
    if (!report) return null
    const d = await open({ path: report.origin, workingDir })
    if (d) updated.value = report
    return d
  }

  /**
   * Make the blank chart of New workflow a workflow, written with no steps yet, so New step
   * can put boxes on it before any run (#512). Its description, or null (`error` says why).
   */
  async function startEmpty(modelId, workingDir) {
    const d = await guarded(() => newWorkflowFile(modelId, workingDir))
    if (!d) return null
    described.value = d
    selected.value = null
    view.value = null
    offered.value = null
    unset.value = null
    resetJob()
    target.value = { mode: 'default' }
    return d
  }

  /**
   * The working dir changed: show its study workflow, not another folder's. The server's
   * answer is returned: its `would_close` asks what to do with a workflow the user opened.
   * `onLoad`: the page has just loaded, and a workflow that is not the folder's own closes.
   */
  async function followWorkingDir(dir, action = '', onLoad = false) {
    const before = described.value?.path ?? null
    // the server opens the folder's workflow, which takes as long as any open
    opening.value = "the working dir's workflow"
    let d
    try {
      d = await guarded(() => postWorkingDir(dir, action, onLoad))
    } finally {
      opening.value = ''
    }
    if (!d) return
    if ((d.path ?? null) !== before) {
      selected.value = null
      view.value = null
      unset.value = null
    }
    if (onLoad) closedOnLoad.value = d.closed ?? null
    // the working dir chosen since is the closed workflow's own: it is open again
    else if (d.path && d.path === closedOnLoad.value?.path) closedOnLoad.value = null
    setReread(d, onLoad)
    return d
  }

  async function close() {
    const d = await guarded(closeWorkflow)
    if (d) {
      described.value = { loaded: false }
      selected.value = null
      view.value = null
      unset.value = null
      resetJob()
    }
  }

  /** Load one tab as the current study; returns the import-shaped response. */
  async function select(tabId, workingDir = '', options = {}) {
    busy.value = true
    touch()
    error.value = ''
    try {
      const result = await openWorkflowView(tabId, workingDir, options)
      selected.value = tabId
      view.value = result.workflow_view ?? null
      if (unset.value?.step_id === tabId) unset.value = null
      return result
    } catch (e) {
      error.value = errorMessage(e)
      unset.value = unsetParameters(e) ?? unset.value
      return null
    } finally {
      busy.value = false
    }
  }

  /**
   * Write a step's obs_data (a document) or params_for_id (JSON, or CSV text the server
   * converts to JSON); a step naming none is given a file. CA re-plans, and the step's unset parameters are asked again on its next
   * open or run. Returns the server's {path, workflow}, or null (error says why).
   */
  async function saveStepInput(stepId, role, content) {
    const result = await saveWorkflowStepInput(stepId, role, content)
    described.value = result.workflow
    if (unset.value?.step_id === stepId) unset.value = null
    return result
  }

  function resetJob() {
    if (timer) clearTimeout(timer)
    timer = null
    jobId = null
    offset = 0
    jobState.value = 'idle'
    jobStates.value = {}
    jobErrors.value = {}
    jobWarnings.value = {}
    jobNotices.value = []
    stepInfo.value = {}
    stepProgress.value = null
    currentStep.value = null
    lines.value = []
    jobError.value = ''
  }

  async function run({ fromStep = '', only = '', toStep = '', staleOnly = false,
    numCores = null, writeCalibrated = false, notices = [] } = {}) {
    touch()
    resetJob()
    jobNotices.value = notices
    jobState.value = 'running'
    try {
      const { job_id } = await runWorkflow({ fromStep, only, toStep, staleOnly, numCores,
        writeCalibrated })
      jobId = job_id
      await poll()
    } catch (e) {
      jobState.value = 'error'
      jobError.value = errorMessage(e)
    }
  }

  async function poll() {
    if (!jobId) return
    try {
      const s = await getWorkflowStatus(jobId, offset)
      if (s.lines?.length) {
        lines.value = lines.value.concat(s.lines)
        offset = s.next_offset
      }
      jobStates.value = s.step_states ?? {}
      jobErrors.value = s.step_errors ?? {}
      jobWarnings.value = s.step_warnings ?? {}
      stepInfo.value = s.step_info ?? {}
      stepProgress.value = s.step_progress ?? null
      currentStep.value = s.current_step ?? null
      if (s.unset_parameters) unset.value = s.unset_parameters
      if (s.state === 'running') {
        timer = setTimeout(poll, intervalMs)
        return
      }
      jobError.value = s.error || ''
      jobState.value = s.state
      // CA's record of the run directory is what the tabs show from now on.
      await refresh()
    } catch (e) {
      jobState.value = 'error'
      jobError.value = errorMessage(e)
    }
  }

  /**
   * Follow the run the server reports as going, when it is not the one this view follows
   * (#612): a reload mid-run, or a run started from another tab or client. A run this view
   * is starting (running, no job id yet) is left to run().
   *
   * @param {Object|null} job - The described workflow's `job` ({job_id, state, step_states,
   *   current_step}).
   * @returns {void}
   */
  function followRunning(job) {
    if (job?.state !== 'running' || job.job_id === jobId) return
    if (jobState.value === 'running' && !jobId) return
    resetJob()
    jobId = job.job_id
    jobState.value = 'running'
    jobStates.value = job.step_states ?? {}
    currentStep.value = job.current_step ?? null
    poll()
  }
  watch(() => described.value?.job, followRunning)

  // The background build of the tabs (GET /api/workflow/warm-up), polled while it builds.
  // Paused: the rest would take longer than the server builds unasked (buildTabs).
  const warmUp = ref(null)
  let warmTimer = null
  function followWarmUp(status) {
    warmUp.value = status ?? null
    if (warmTimer) clearTimeout(warmTimer)
    warmTimer = null
    if (warmUp.value?.state !== 'building') return
    warmTimer = setTimeout(async () => {
      warmTimer = null
      try {
        followWarmUp(await getWorkflowWarmUp())
      } catch {
        // a box that failed says so when clicked; the build carries on regardless
      }
    }, intervalMs * 2)
  }
  watch(() => described.value?.warm_up, followWarmUp)

  /** Build every tab ahead (true), or none (false: a click still builds its own). */
  async function buildTabs(everything) {
    const status = await guarded(() => buildWorkflowTabs(everything))
    if (status) followWarmUp(status)
  }

  async function cancel() {
    if (!jobId) return
    try {
      await cancelWorkflow(jobId)
    } catch (e) {
      jobError.value = errorMessage(e)
    }
  }

  function stateOf(stepId) {
    return stepState(described.value, jobStates.value, stepId)
  }

  // -- the Workflow view: which step the next panel run is, and editing the steps -------
  // {mode: 'default' | 'new_step' | 'edit' | 'new_workflow', kind?, step?} (lib/workflowTarget)
  const target = ref({ mode: 'default' })
  // The working dir's workflows ({path, name, steps, modified}).
  const workflows = ref([])
  // A delete that changes other steps, waiting to be confirmed: {step, deleted, dropped}
  // (the steps that go with it; the references that go, with the parameters that revert).
  const pendingDelete = ref(null)

  function newWorkflow() {
    target.value = { mode: 'new_workflow' }
  }
  function newStep(kind) {
    target.value = { mode: 'new_step', kind }
  }
  function editStep(stepId) {
    target.value = { mode: 'edit', step: stepId }
  }
  function useDefault() {
    target.value = { mode: 'default' }
  }
  /** The `workflow_target` a run from the panel making `kind` steps sends. */
  function runTarget(kind) {
    return runTargetFor(target.value, kind, described.value)
  }
  /** A run of `kind` has started: a new step or workflow is made once. */
  function ranTarget(kind) {
    const wasNew = target.value.mode === 'new_workflow'
    target.value = targetAfterRun(target.value, kind)
    // the server opened the new workflow when the run started: show it now, not at its end
    if (wasNew) return refresh()
  }

  /**
   * The working dir's workflows. `reopen`: with none open here (a server restarted since
   * one was), open the one the list names as the working dir's (`open`), so the Workflow
   * view shows it instead of an empty chart. Opening a workflow loads no model as the study.
   */
  async function listIn(workingDir, { reopen = false } = {}) {
    const found = await guarded(() => listWorkflows(workingDir))
    workflows.value = found?.workflows ?? []
    if (reopen && !described.value?.loaded && found?.open) {
      await open({ path: found.open, workingDir })
    }
    return workflows.value
  }

  /**
   * Delete a step: done at once when no other step takes from it; else what changes waits in
   * `pendingDelete` for `confirmDelete`.
   */
  async function deleteStep(stepId, confirm = false) {
    const result = await guarded(() => deleteWorkflowStep(stepId, confirm))
    if (!result) return null
    if (result.applied) {
      pendingDelete.value = null
      described.value = result.workflow
      if (result.deleted.includes(selected.value)) selected.value = null
      if (target.value.mode === 'edit' && result.deleted.includes(target.value.step)) useDefault()
    } else {
      pendingDelete.value = { step: stepId, ...result }
    }
    return result
  }
  async function confirmDelete() {
    if (pendingDelete.value) return deleteStep(pendingDelete.value.step, true)
    return null
  }
  function cancelDelete() {
    pendingDelete.value = null
  }


  /**
   * Paste a copy of a step right below it; returns '' when done (the copy selected), else
   * why not (the server's reason).
   */
  async function copyStep(stepId) {
    try {
      const result = await copyWorkflowStep(stepId)
      described.value = result
      selected.value = result.copied ?? selected.value
      return ''
    } catch (e) {
      return errorMessage(e)
    }
  }

  /**
   * Rename a step; returns '' when done, else why not (the server's reason). The step the
   * next run changes, and the selected tab, follow the new name.
   */
  async function renameStep(stepId, to) {
    try {
      described.value = await renameWorkflowStep(stepId, to)
    } catch (e) {
      return errorMessage(e)
    }
    const name = String(to).trim()
    if (target.value.mode === 'edit' && target.value.step === stepId) target.value = { mode: 'edit', step: name }
    if (selected.value === stepId) selected.value = name
    return ''
  }

  /** Save a step's settings without running it; '' when done, else the server's reason. */
  async function saveStepSettings(stepId, settings) {
    try {
      described.value = await saveWorkflowStepSettings(stepId, settings)
    } catch (e) {
      return errorMessage(e)
    }
    return ''
  }

  // -- editing the chart: new steps, arrows, where the boxes sit (workflow_layout) ------
  /** Run an edit; '' when done (the new description shown), else the server's reason. */
  async function layoutEdit(call) {
    try {
      described.value = await call()
      return ''
    } catch (e) {
      return errorMessage(e)
    }
  }
  /**
   * Put a new step on the chart and make it the one the next run makes: whatever is run
   * next becomes that step, with the arrows drawn to it. Returns its id, or null.
   */
  async function addDraft(col = null, row = null, onTarget = false, model = null, action = null) {
    try {
      const d = await addWorkflowDraft(col, row, onTarget, model, action)
      described.value = d
      // a box after the target (a simulation) or an action box is made by its own form;
      // a model box waits for what is chosen for it; a plain new step for the next run
      if (!onTarget && !action && !model) target.value = { mode: 'new_step', draft: d.draft }
      return d.draft
    } catch (e) {
      error.value = errorMessage(e)
      return null
    }
  }
  function chooseDraft(draft) {
    target.value = { mode: 'new_step', draft }
  }
  function deleteDraft(draft) {
    if (target.value.draft === draft) useDefault()
    return layoutEdit(() => deleteWorkflowDraft(draft))
  }
  const link = (arrow) => layoutEdit(() => drawWorkflowLink(arrow))
  const unlink = (arrow) => layoutEdit(() => deleteWorkflowLink(arrow))
  const place = (node, col, row) => layoutEdit(() => placeWorkflowNode(node, col, row))
  const placeMany = (positions) => layoutEdit(() => placeWorkflowNodes(positions))
  const nameColumn = (col, name) => layoutEdit(() => nameWorkflowColumn(col, name))
  // the workflow's description (its file's `description`; '' removes it)
  const setDescription = (text) => layoutEdit(() => setWorkflowDescription(text))
  const saveParameterSet = (replace = false) => layoutEdit(() => writeWorkflowParameterSet(replace))
  const shiftColumnNames = (fromCol) => layoutEdit(() => shiftWorkflowColumnNames(fromCol))
  const makeSweep = (form) => layoutEdit(() => makeWorkflowSweep(form))
  const setValues = (form) => layoutEdit(() => setWorkflowValues(form))
  // where a value of the target comes from (the origin boxes' form)
  const setValueOrigin = (form) => layoutEdit(() => setWorkflowValueOrigin(form))
  // a value of the target sent to be calibrated, from its origin box (#517)
  const calibrateValue = (form) => layoutEdit(() => calibrateWorkflowValue(form))
  // several values at once, one CA check (#554)
  const editValues = (form) => layoutEdit(() => editWorkflowValues(form))
  // a value of the target set by a Python derivation the user writes (Q-0337)
  const setPythonDerivation = (form) => layoutEdit(() => setWorkflowPythonDerivation(form))
  const removePythonDerivation = (name) => layoutEdit(() => removeWorkflowPythonDerivation(name))
  const combine = (form) => layoutEdit(() => combineWorkflowSteps(form))
  /** Make a Fit calibrations together box one shared fit step; '' when done, else why not. */
  async function makeSharedFit(form) {
    const ids = () => (described.value?.workflow?.steps ?? []).map((s) => s.id)
    const before = ids()
    const why = await layoutEdit(() => makeSharedFitStep(form))
    if (why) return why
    // the calibrations are steps no longer: none stays selected, or is what a run changes
    const gone = before.filter((id) => !ids().includes(id))
    if (gone.includes(selected.value)) selected.value = null
    if (target.value.mode === 'edit' && gone.includes(target.value.step)) useDefault()
    return ''
  }
  /** Save a shared fit step's ties and optimiser; '' when done, else the server's reason. */
  const saveSharedFit = (form) => layoutEdit(() => saveSharedFitStep(form))
  const makeFigure = (form) => layoutEdit(() => makeWorkflowFigure(form))
  const chooseParameters = (form) => layoutEdit(() => chooseWorkflowParameters(form))
  /**
   * An orange box's Calibrate these: a model box right of the reduction `stepId`, taking the
   * parameters it keeps. Returns {draft, model}, or {why} when refused.
   */
  async function calibrateReduction(stepId) {
    try {
      const d = await calibrateWorkflowReduction(stepId)
      described.value = d
      const box = (d.layout?.drafts ?? []).find((x) => x.id === d.draft)
      return { draft: d.draft, model: box?.model ?? null }
    } catch (e) {
      return { why: errorMessage(e) }
    }
  }

  async function moveStep(stepId, index) {
    const d = await guarded(() => moveWorkflowStep(stepId, index))
    if (d) described.value = d
    return d
  }

  return {
    target,
    workflows,
    pendingDelete,
    newWorkflow,
    startEmpty,
    newStep,
    editStep,
    useDefault,
    runTarget,
    ranTarget,
    listIn,
    deleteStep,
    confirmDelete,
    cancelDelete,
    moveStep,
    renameStep,
    saveStepSettings,
    copyStep,
    addDraft,
    chooseDraft,
    deleteDraft,
    link,
    unlink,
    place,
    placeMany,
    nameColumn,
    setDescription,
    saveParameterSet,
    shiftColumnNames,
    makeSweep,
    setValues,
    setValueOrigin,
    calibrateValue,
    editValues,
    setPythonDerivation,
    removePythonDerivation,
    combine,
    makeSharedFit,
    saveSharedFit,
    makeFigure,
    chooseParameters,
    calibrateReduction,
    described,
    loaded,
    tabs,
    name,
    provenance,
    warmUp,
    opening,
    buildTabs,
    busy,
    error,
    selected,
    view,
    offered,
    updated,
    updateFromOffered,
    unset,
    jobState,
    jobStates,
    jobErrors,
    jobWarnings,
    jobNotices,
    results,
    stepInfo,
    stepProgress,
    currentStep,
    lines,
    jobError,
    running,
    refresh,
    open,
    close,
    followWorkingDir,
    carriedOver,
    closedOnLoad,
    select,
    saveStepInput,
    run,
    cancel,
    stateOf,
  }
}
