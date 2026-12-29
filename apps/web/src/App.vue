<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick, shallowRef } from 'vue'
import ControlPanel from './components/ControlPanel.vue'
import VariableList from './components/VariableList.vue'
import PlotPanel from './components/PlotPanel.vue'
import ImagePanel from './components/ImagePanel.vue'
import FileImport from './components/FileImport.vue'
import StatusBar from './components/StatusBar.vue'
import CalibrationPanel from './components/CalibrationPanel.vue'
import EmulatorPanel from './components/EmulatorPanel.vue'
import ProgressPanel from './components/ProgressPanel.vue'
import { applyReopenedProgress } from './lib/runProgress'
import { runSteps, showsRunningProgress } from './lib/workflowRunState'
import SensitivityPanel from './components/SensitivityPanel.vue'
import UQPanel from './components/UQPanel.vue'
import WorkflowBar from './components/WorkflowBar.vue'
import WorkflowView from './components/WorkflowView.vue'
import WorkflowStepConfigure from './components/WorkflowStepConfigure.vue'
import { fitChoices, fitDocs } from './lib/fitSubset'
import WorkflowMiniMap from './components/WorkflowMiniMap.vue'
import { coveredSteps, drop, dropGone, keep, keptKey, withEdits } from './lib/keptSettings'
import { PANEL_KINDS, changedKeys, fixedFromEntries, modeSummary, panelSettings, stepPanel } from './lib/workflowTarget'
import { useLate } from './lib/late'
import { createStepRuns } from './lib/stepRuns'
import { workflowFigures } from './lib/workflowFigures'
import EditObsDataDialog from './components/EditObsDataDialog.vue'
import EditVariableMappingDialog from './components/EditVariableMappingDialog.vue'
import IAPanel from './components/IAPanel.vue'
import AnalysisPanel from './components/AnalysisPanel.vue'
import CostSensitivityBar from './components/CostSensitivityBar.vue'
import InputNumber from 'primevue/inputnumber'
import InputText from 'primevue/inputtext'
import Button from 'primevue/button'
import Message from 'primevue/message'
import Select from 'primevue/select'
import Checkbox from 'primevue/checkbox'
import Dialog from 'primevue/dialog'
import FileBrowserDialog from './components/FileBrowserDialog.vue'
import TourOverlay from './components/TourOverlay.vue'
import { TOUR_STEPS } from './lib/tourSteps'
import { readStoredWorkingDir, storeWorkingDir, workingDirFromUrl, workingDirRefusal } from './lib/workingDir'

import { useModel } from './stores/useModel'
import { useSliders, shouldUseLog } from './stores/useSliders'
import { useSimResult } from './stores/useSimResult'
import { useObsData } from './stores/useObsData'
import { useParamsForId } from './stores/useParamsForId'
import { useCalibration, applyBestParams, expandBestFitParams } from './stores/useCalibration'
import { pointToSliderValues } from './lib/pointParams'
import { useEmulator } from './stores/useEmulator'
import { useSensitivity } from './stores/useSensitivity'
import { useUQ } from './stores/useUQ'
import { anyRunEnded, cellmlFile, externalFile, useWorkflow } from './stores/useWorkflow'
import { useParamReduction, useIdentifiabilityAnalysis } from './stores/useIdentifiability'
import {
  startCalibration,
  uploadParamsForId,
  startEmulatorTraining,
  startParamReduction,
  startSensitivity,
  startUQ,
} from './lib/api'
import {
  getVariables,
  getUnitOptions,
  getWarmupWarning,
  // No `simulate`: a run is a protocol run now, because the run window is the
  // protocol's and a single run has no other way to say how long it lasts.
  runProtocol,
  liveRunStopped,
  cancelLiveRun,
  costSensitivity,
  costAtParams,
  getCalibrationDefaults,
  getCalibrationPythons,
  getEmulatorDefaults,
  predictEmulator,
  getSensitivityDefaults,
  getUQDefaults,
  getIdentifiabilityDefaults,
  listSobolRuns,
  adoptReducedParams,
  getConfig,
  setConfig,
  uploadUserInputs,
  exportPipeline,
  exportPlotting,
  saveParams,
  loadParams,
  errorMessage,
  loadWorkingDir,
  openStudyFromOutputs,
  getWorkflowNextStep,
  getWorkflowStepInput,
  getWorkflowStepModel,
  getWorkflowStepVariables,
  openWorkflowView,
  workflowReductionCandidates,
  adoptWorkflowReduction,
  workflowFigureFunctions,
  getWorkflowPythonDerivation,
  openWorkflowFigureScript,
  writeWorkflowFigureScript,
  plotWorkflowFigure,
} from './lib/api'
import {
  overlayItemsFor,
  attachOutputSeries,
  attachModelValues,
  isOnTrace,
  controlledSeries,
  controlledSummary,
  phaseSpans,
  dataTitle,
  isFitted,
  buildExtraPlotCells,
  unitForVars,
  hasMixedUnits,
  withOverlayVars,
  timeUnit,
} from './lib/plot'
import { resolvePlotTypes } from '@physiomelinks/protocol-kit'
import { keepsTimeCourse, nullInputs, pooledCells } from './lib/dataItemPlots'
import { metricCells } from './lib/metricBars'
import { predictionFeatureItems, hasHeldOutData } from './lib/obsDataJson'
import SearchableSelect from './components/SearchableSelect.vue'
import SaveParamsDialog from './components/SaveParamsDialog.vue'
import WorkflowChoiceDialog from './components/WorkflowChoiceDialog.vue'
import WorkingDirSwitchDialog from './components/WorkingDirSwitchDialog.vue'
import WorkflowBringDialog from './components/WorkflowBringDialog.vue'
import { useWorkingDirSwitch } from './stores/useWorkingDirSwitch'
import { requestNotificationPermission } from './lib/notify'
import { useRunNotifications } from './stores/useRunNotifications'
import { useSavedRuns } from './stores/useSavedRuns'
import { useAxisAlign } from './stores/useAxisAlign'
import {
  solversForFormat,
  defaultSolverFor,
  solverFieldsForMethod,
  defaultSolverInfo,
  nonDifferentiableInUse,
  withheldSolverNotes,
} from './lib/solverConfig'

const model = useModel()
const sliders = useSliders()
const sim = useSimResult()
const obs = useObsData()
const paramsForId = useParamsForId(sliders)
const calib = useCalibration()
const sa = useSensitivity()
const emu = useEmulator()
const uq = useUQ()
// The open calibration workflow (CA's libcuflynx.calibration_workflow).
const wf = useWorkflow()
// Identifiability tab: parameter reduction, and CA's identifiability analysis.
const reduction = useParamReduction()
const iaJob = useIdentifiabilityAnalysis()

// The run window is the obs_data's `protocol_info`, and nothing else can set it.
// It used to be settable in two places -- these two values as top-bar spinners,
// or the protocol -- and a calibration then ran over one window while the live
// cost ran over the other, so the same parameters scored two different costs.
// They are derived here, from the one source, for the payload builders that have
// to state a window explicitly (`runTimes()`, the pipeline export, cost_at_params).
//
// The fallbacks are the API's own defaults and apply only where there is no
// protocol -- a state in which nothing can be run at all (`canRun`), so they
// describe no run the user can see; they are here so an export of a
// protocol-less study is no worse than it was.
const DEFAULT_SIM_TIME = 10
const DEFAULT_PRE_TIME = 0
const simTime = computed(() => obs.protocolSimTime.value ?? DEFAULT_SIM_TIME)
const preTime = computed(() => obs.protocolPreTime.value ?? DEFAULT_PRE_TIME)

/**
 * Whether the model can be run at all: something to run, and a window to run it
 * over. Without a `protocol_info` there is no window, so a request would be a
 * guess presented as a result -- the top bar says what is missing instead.
 */
const canRun = computed(() => model.hasModel.value && obs.hasProtocol.value)

// The working dir: every input and output of the study is kept there. Chosen at
// startup (see the working-dir prompt) and remembered across sessions; runs are
// refused until one is set.
const workingDir = ref(workingDirFromUrl() || readStoredWorkingDir())
watch(workingDir, (v) => storeWorkingDir(v), { immediate: true })

// A new working dir while a workflow runs asks first (cancel and switch, or a new window).
const dirSwitch = useWorkingDirSwitch(workingDir, wf)

// The workflow bar shows the working dir's study workflow: a new working dir (or a
// reload with one stored) closes another folder's and opens this one's. Debounced, as
// the field changes on every keystroke; a half-typed relative path is not sent.
let followTimer = null
watch(
  workingDir,
  (v) => {
    clearTimeout(followTimer)
    const dir = (v || '').trim()
    if (dir && !/^([a-zA-Z]:)?[\\/]/.test(dir)) return
    followTimer = setTimeout(() => {
      dirSwitch.follow(dir)
    }, 400)
  },
  { immediate: true },
)

// What the working dir already holds, once someone asks for it (#255).
const loadedOutputs = ref(null)
const loadingOutputs = ref(false)
// What the last load actually found, so an empty panel is never left to be
// interpreted: "there was nothing" and "it could not be read" look identical.
const loadedOutputsSummary = ref('')
// Outputs the opened study wrote outside its working dir, which did not travel with it
// (the load's `warnings`): named in a banner so a missing panel is explained.
const loadedOutputsWarnings = ref([])

/** Show the workflow the server opened; returns what to tell the user about it. */
async function showOpenedWorkflow() {
  const d = await wf.refresh()
  if (!d?.loaded) return ''
  workflowOpen.value = true
  const steps = Object.values(d.status?.steps ?? {})
  const done = steps.filter((row) => row?.status === 'done').length
  const progress = done ? `${done} of ${steps.length} steps done` : 'not run yet'
  return `Opened calibration workflow ${wf.name.value} (${progress})`
}

// A reload of a working dir with several workflows asks which to open
// ({choices, chosen, dir, runDir}; null when not asking).
const workflowChoice = ref(null)

function onChooseWorkflow(path) {
  const { runDir } = workflowChoice.value ?? {}
  workflowChoice.value = null
  loadOutputsFromDirectory(runDir, path)
}

async function loadOutputsFromDirectory(runDir, workflowPath) {
  const dir = workingDir.value.trim()
  if (!dir || loadingOutputs.value) return
  loadingOutputs.value = true
  const modelBefore = model.modelId.value
  try {
    const found = await loadWorkingDir(
      dir, model.filePrefix.value || undefined, runDir, workflowPath)
    // a model loaded while the folder was read is the study now: the answer is too late,
    // but the server may have opened the folder's workflow, which the page then shows
    if (model.modelId.value !== modelBefore) {
      if (found.study_workflow?.opened) await wf.refresh()
      return
    }
    loadedOutputs.value = found
    loadedOutputsWarnings.value = found.warnings ?? []
    // A calibration workflow's run directory holds no one study: its steps each
    // have their own. Reopen it as the workflow, whose tabs load each of them.
    if (found.workflow_run) {
      const opened = await wf.open({ runDir: dir })
      if (opened) {
        workflowOpen.value = true
        loadedOutputsSummary.value = `Reopened calibration workflow ${opened.workflow?.workflow_name ?? ''}`
      } else {
        sim.setError(wf.error.value)
      }
      return
    }
    if (found.error) {
      sim.setError(found.error)
      return
    }
    if (found.study_workflow?.choices) {
      workflowChoice.value = { ...found.study_workflow, dir, runDir }
      return
    }
    // The working dir's workflow, which the server has opened: shown in the Workflow view,
    // whose step tabs load each finished step's results.
    const workflowNote = found.study_workflow?.opened ? await showOpenedWorkflow() : ''
    // A workflow whose folder has no model of its own (a repo root, not run yet or run
    // elsewhere) is what the folder holds: open it on its target, which builds the model,
    // then fill the panels with what its steps left.
    if (workflowNote && !found.study?.model) {
      if (wf.loaded.value && !wf.described.value?.plan_error) await onSelectWorkflowTab('target')
      if (found.found.length) applyLoadedOutputs(found)
      loadedOutputsSummary.value = found.found.length
        ? `Loaded ${found.found.join(', ')}. ${workflowNote}` : workflowNote
      return
    }
    // The study first: installing a model clears the obs_data, the params and
    // every derived store, so results applied before it would be wiped by it.
    const study = await openLoadedStudy(dir, found)
    applyLoadedOutputs(found)
    // Say what was loaded. Empty panels are ambiguous -- "there was nothing" and
    // "it could not be read" look identical until someone is told which.
    const parts = found.found.length
      ? `Loaded ${found.found.join(', ')}`
      : 'Found no results in that directory'
    const which = found.run_dir ? ` from ${found.run_dir.split('/').pop()}` : ''
    // Panels filled from the study workflow's latest step of their kind, by step id.
    const steps = Object.entries(found.study_steps ?? {})
    const fromSteps = steps.length
      ? `. From study workflow steps: ${steps.map(([panel, id]) => `${panel} ${id}`).join(', ')}`
      : ''
    const missed = found.missing?.length ? ` (could not read: ${found.missing.join('; ')})` : ''
    // The study is reported separately from the panels: "which model am I now
    // looking at" is the question a reopened directory raises first, and the
    // answer is not always the model the run started from -- a directory whose
    // only CellML is the calibrated one is reopened at its fitted values.
    const opened = study?.opened
      ? `. Opened ${study.name || 'the study'}${study.calibrated ? ' (calibrated model)' : ''}`
      : ''
    // inputs found but no model: say why, or the load looks like it opened the study
    const noModel = !found.study?.model && found.study?.no_model
      && (found.study.obs_data || found.study.params_for_id)
      ? `. Opened no model: ${found.study.no_model}` : ''
    const studyFailed = study?.error
      ? `. Could not open ${study.opened ? 'part of ' : ''}the study: ${study.error}`
      : ''
    // what opening it changed (the solver settings it carries): said, not reported as a failure
    const studyNotes = study?.notes?.length ? `. ${study.notes.join(' ').replace(/\.$/, '')}` : ''
    const workflowPart = workflowNote ? `. ${workflowNote}` : ''
    loadedOutputsSummary.value = parts + which + fromSteps + missed + opened + noModel
      + studyNotes
      + studyFailed
      + workflowPart
    if (!found.found.length) sim.setError(loadedOutputsSummary.value)
  } catch (e) {
    sim.setError(`Could not read ${dir}: ${errorMessage(e)}`)
  } finally {
    loadingOutputs.value = false
  }
}

/**
 * Install the model, obs_data and params_for_id the run was made from (#255).
 *
 * `/api/working-dir/load` reports these as paths, which fill no panel: reopening a
 * directory gave its results and an empty Parameters tab, and the only way to
 * get the study back was to find the same three files on disk and drop them in
 * -- which cleared the results that had just been loaded.
 *
 * Applied through the very handlers a dropped .omex goes through, in the order
 * that import uses, so a reopened study and a dropped one cannot diverge.
 *
 * Never fatal: results are worth showing even when the model that produced them
 * cannot be opened, so a failure is reported and the panels still fill. A folder with
 * no run has no model to open a study from, which is not a failure (#641).
 */
async function openLoadedStudy(dir, found) {
  const study = found.study || {}
  if (!study.model) return null
  try {
    const opened = await openStudyFromOutputs(dir, found.run_dir ?? null,
                                              model.filePrefix.value || null)
    await onModelLoaded({ ...opened, filename: opened.model_filename })
    if (opened.obs_data && !opened.obs_data.error) {
      onObsDataLoaded({ ...opened.obs_data, model_id: opened.model_id })
    }
    if (opened.params_for_id && !opened.params_for_id.error) {
      onParamsLoaded({
        params: opened.params_for_id.params,
        filename: opened.params_for_id.filename,
      })
    }
    // A part that would not parse is the same failure a dropped archive has,
    // and is reported the same way rather than leaving a tab quietly empty.
    const parts = [opened.obs_data, opened.params_for_id].filter((part) => part?.error)
    return {
      opened: true,
      name: opened.name,
      calibrated: !!opened.model_is_calibrated,
      error: parts.map((part) => `${part.filename}: ${part.error}`).join('; '),
      notes: opened.warnings ?? [],
    }
  } catch (e) {
    return { opened: false, error: errorMessage(e) }
  }
}

function applyLoadedOutputs(found) {
  const best = found.calibration?.best
  if (best?.params && Object.keys(best.params).length) {
    calib.bestParams.value = best.params
    calib.cost.value = best.cost ?? null
    calib.bestModifiers.value = found.calibration.modifiers ?? []
    calib.calibratedModelPath.value = found.calibration.calibrated_model || null
    const errors = found.calibration.error_vectors ?? {}
    calib.percentError.value = errors.percent_error ?? null
    calib.stdError.value = errors.std_error ?? null
    calib.errorLabels.value = errors.error_labels ?? []
    calib.validation.value = found.calibration.validation ?? null
  }

  // Sensitivity is *saved* rather than assigned: the panel reads a selected run
  // out of `results`, and `indices` is a computed over it -- so the assignments
  // this used to make were writes to a read-only ref that changed nothing, and
  // a loaded directory left the heatmap empty while every other panel filled.
  const sobol = found.sensitivity?.sobol
  const local = found.sensitivity?.local
  const where = found.run_dir || found.dir || ''
  if (sobol) {
    sa.addLoadedResult(sobol, {
      label: `Loaded · Sobol${where ? ` · ${where.split('/').pop()}` : ''}`,
      source: `${where}:sobol`,
      method: 'sobol',
    })
  }
  if (local) {
    sa.addLoadedResult(local, {
      label: `Loaded · Local${where ? ` · ${where.split('/').pop()}` : ''}`,
      source: `${where}:local`,
      method: 'local',
    })
  }

  // The per-generation history behind the best fit. Without it a reopened
  // calibration showed its result and an empty Progress tab, which reads as
  // "this run recorded nothing".
  if (found.progress?.cost_history?.length || found.progress?.param_history?.length) {
    calib.applyProgress(found.progress)
  }

  // A posterior and its predictive check arrive together: a step with no posterior of its
  // own leaves both as they are.
  if (found.uq?.params?.length) {
    uq.params.value = found.uq.params
    uq.method.value = found.uq.method ?? 'mcmc'
    // null is "not scored", which the panel says out loud.
    uq.coverage.value = found.uq.coverage ?? null
    // The predictive band the run saved (a reopened direct run's, or a study workflow uq
    // step's), or null when it saved none.
    uq.posteriorPredictive.value = found.uq.posterior_predictive ?? null
  }
  // The chain behind those distributions -- the trace, cumulative-mean and
  // autocorrelation views. Same rule the live poll uses: a payload with no steps
  // in it is not a chain, and must not replace one already on screen.
  if (found.uq?.progress?.steps) uq.progress.value = found.uq.progress

  // A profile-likelihood run's profiles (a workflow identifiability step's), shown as a
  // finished identifiability run's are; never over a run in progress.
  const profiles = found.identifiability?.profiles
  if (profiles?.length && !iaJob.running.value) iaJob.result.value = { profiles }

  if (found.emulator?.metadata) {
    emu.metadata.value = found.emulator.metadata
    emu.errorPoints.value = found.emulator.error_points ?? null
  }
  // CA's progress files of those runs: the Progress tab's Sobol, emulator and profile
  // likelihood sections.
  applyReopenedProgress(found.run_progress, { sa, emu, ia: iaJob })
}
// On open, ask the user for a working dir (the first thing they see). A working dir set
// any other way (a study opened from a cuflynx:// link, a dropped manifest) answers it.
const workingDirSetupOpen = ref(false)
watch(workingDir, () => { workingDirSetupOpen.value = false })

// Raw params_for_id entries (incl. param_type, which the slider store drops) and
// the loaded CSV filename — fed to the params Edit dialog so it can pre-fill rows
// and version the new filename.
const loadedParamsRaw = ref([])
const loadedParamsFilename = ref(null)
// Loaded obs_data filename, for versioning the obs Edit dialog's output. The obs
// content itself already lives in obs.obsData.value.
const loadedObsFilename = ref(null)
// The stored path of an obs_data / params_for_id dropped on a workflow step's tab, while it is
// the one loaded (FileImport labels its row), else null.
const loadedObsDropped = ref(null)
const loadedParamsDropped = ref(null)

// Python interpreter chosen once in the top bar and shared by the Sensitivity,
// Calibration and UQ runs. Blank => backend uses its default interpreter — but
// the packaged desktop app *has* no default (its own executable is the frozen
// bundle, not a Python), so there the choice is required. Hydrated from, and
// persisted back to, /api/config so it survives a restart.
const pythonPath = ref('')
// What the server's "" (default) choice resolves to, so the picker can name it
// and report its MPI support like any other interpreter.
const pythonDefault = ref('')
const pythonBrowserOpen = ref(false)
// True in the packaged desktop app; drives the "Bundled (CUFLynx)" default label.
const packaged = ref(false)

// Whether an MPI launcher is available for the current interpreter. When false,
// a num_cores>1 run would silently drop to a single core server-side, so the
// analysis panels mark the Cores field invalid and block the run until it's set
// back to 1. Tracks the selected interpreter.
const mpiexecAvailable = ref(true)
// Whether the server actually told us. The permissive default above is right for
// *gating* (never block Cores > 1 on a question nobody answered), but wrong for
// *reporting*: a badge claiming "MPI ✓" on no information would be a guess. A
// real server always sends the field, so this is only false in tests and before
// the first /api/config.
const mpiexecKnown = ref(false)
// Whether the installed libcuflynx validates a calibration against held-out data
// (libcuflynx.param_id.validation, CA #535). CUFLynx does no scoring of its own, so
// without it there is no Validation section, only a one-line note.
const heldOutValidationSupported = ref(true)

// circulatory_autogen source directory (top-bar "CA dir"), shared server-side via
// /api/config. Optional since #18 -- the app bundles libCUFLynx -- and set only to
// develop libCUFLynx itself, against the checkout that copy lives in.
const caDir = ref('')
const caExists = ref(true)
const caBrowserOpen = ref(false)

// Backend solver selection (Settings popup). generatedModelFormat is CA's
// model_type; solver + solverInfo are gated by it. solverOpts holds the
// capabilities/schema from /api/config (formats, solvers-per-format, solver_info
// fields, differentiability). adAvailable gates the AD/sp_minimize options.
const solverOpts = ref({})
const generatedModelFormat = ref('cellml')
const solver = ref('CVODE_myokit')
const solverInfo = ref({})
// The top bar's solver chip: what the solver runs and with which settings, on hover.
const solverTitle = computed(() => {
  const info = solverInfo.value ?? {}
  const parts = [`Solver: ${solver.value || 'not set'} (model format ${generatedModelFormat.value})`]
  for (const [key, value] of Object.entries(info)) {
    if (value !== null && value !== undefined && value !== '') parts.push(`${key}: ${value}`)
  }
  parts.push('Click to change it in Settings.')
  return parts.join('\n')
})

// Myokit JIT-compiles each model, so without a C toolchain every simulation
// fails with an opaque 500. The backend detects this (compiler_check.py) and we
// warn up front — it's the most likely first-run stumble in the packaged app,
// which has no compiler of its own to fall back on.
const cppCompiler = ref({ present: true, hint: '' })
// AADC (Matlogica) availability, so Settings can explain a missing aadc_python
// format rather than leaving a silent gap in the menu (#122).
const aadc = ref(null)
const aadcNotice = computed(() => {
  const a = aadc.value
  if (!a) return '' // older API said nothing; don't invent a status
  if (!a.available) {
    return `aadc_python is not listed: AADC is not installed. ${a.hint || ''}`.trim()
  }
  // The two tiers use different interpreters, so AADC in one and not the other
  // half-works — and which half breaks depends on which one is missing it.
  // Saying "available" flatly is what let a user pick the format and hit
  // "aadc is not installed" on the very next simulation.
  if (!a.in_app) {
    return (
      'aadc_python: AADC is installed in the interpreter used for calibration / ' +
      'sensitivity / UQ, so those runs will work — but not in the app’s own ' +
      'Python, which runs the live plots, so simulating with this format will ' +
      'fail. Install aadc alongside the app to plot with it.'
    )
  }
  if (a.in_analysis_python === false) {
    return (
      'aadc_python: AADC is installed for the live plots, but not in the ' +
      'interpreter chosen for analysis runs — calibration / sensitivity / UQ ' +
      'with this format will fail until it is installed there too.'
    )
  }
  return 'aadc_python is available (AADC found in both interpreters).'
})

// Solvers left off the menu because a build tool is missing (BE_batched_c needs
// CMake and a C compiler), each with why and how to install what is missing.
const withheldSolvers = computed(() => withheldSolverNotes(cppCompiler.value))

// "Python (scipy solve_ivp) or CasADi" — the compiler-free backends, named by the
// server so the UI can't drift from CA's solver schema.
const compilerAlternatives = computed(() =>
  (cppCompiler.value.alternatives ?? []).map((a) => a.label).join(' or '),
)

// Global random seed for analysis runs (Settings popup). null = no seed
// (non-deterministic, the default); an integer makes calibration / sensitivity /
// UQ reproducible. Persisted server-side via /api/config, so it survives a restart.
const seed = ref(null)

// Cores (mpiexec -n N) every run uses unless its panel overrides them under Advanced
// settings; a workflow run always uses them. Top bar; persisted server-side like the seed.
const numCores = ref(1)
// The top bar's Cores need an MPI launcher.
const coresBarInvalid = computed(() => (numCores.value || 1) > 1 && !mpiexecAvailable.value)

// Where the "Edit" button sends a study (Settings popup, developer setting).
// Blank = the production PhLynx that `lib/examples.js` names. Persisted
// server-side via /api/config, so it survives a restart.
const phlynxUrl = ref('')

// Module libraries a calibration workflow's library modules are found in (Settings).
// Persisted server-side via /api/config.
const moduleLibraryDirs = ref([])
// The library libcuflynx looks in after those: {tag, downloaded, path}.
const pinnedModuleLibrary = ref(null)
const libraryBrowserOpen = ref(false)
// The LaTeX symbols of the model's variables (Variables panel -> "LaTeX symbols").
const variableMappingOpen = ref(false)

// Last value the server told us about. Hydrating pythonPath from /api/config
// triggers the watch below, and without this it would POST the value straight
// back on every load.
let serverPythonPath = ''
// Same guard for the seed: hydrating it must not immediately POST it back.
let serverSeed = null
// And for the cores.
let serverNumCores = 1
// And for the PhLynx URL.
let serverPhlynxUrl = ''

function applyConfigPayload(c) {
  caDir.value = c.ca_dir
  caExists.value = c.ca_exists
  solverOpts.value = c
  generatedModelFormat.value = c.generated_model_format ?? 'cellml'
  solver.value = c.solver ?? ''
  solverInfo.value = { ...(c.solver_info ?? {}) }
  cppCompiler.value = c.cpp_compiler ?? { present: true, hint: '' }
  aadc.value = c.aadc ?? null
  pythonDefault.value = c.python_default ?? ''
  // The server resolves "" to a concrete interpreter and reports *that*, so
  // taking python_path verbatim silently moved the picker off "Server default"
  // onto the path it resolves to (from source, the serving interpreter). Map it
  // back: an interpreter that *is* the default is the default choice.
  const p = c.python_path ?? ''
  pythonPath.value = p && p === pythonDefault.value ? '' : p
  serverPythonPath = pythonPath.value
  seed.value = c.seed ?? null
  serverSeed = seed.value
  numCores.value = c.num_cores ?? 1
  serverNumCores = numCores.value
  phlynxUrl.value = c.phlynx_url ?? ''
  serverPhlynxUrl = phlynxUrl.value
  moduleLibraryDirs.value = [...(c.module_library_dirs ?? [])]
  pinnedModuleLibrary.value = c.pinned_module_library ?? null
  packaged.value = c.packaged ?? false
  mpiexecAvailable.value = c.mpiexec_available ?? true
  mpiexecKnown.value = c.mpiexec_available !== undefined
  // An API predating the key says nothing, and then no note is invented.
  heldOutValidationSupported.value = c.held_out_validation_supported !== false
}

// Persist the interpreter choice server-side (it's what spawns the runners).
// An empty value is a real choice — "reset to the bundled/default interpreter" —
// so it must POST too, not be skipped; the backend treats "" as reset.
watch(pythonPath, async (p) => {
  if (p === serverPythonPath) return
  try {
    serverPythonPath = p
    // Apply the response: it carries the interpreter the server actually
    // settled on and whether a launcher resolves for it, so the MPI/Cores
    // chips reflect the new pick instead of the one loaded at startup.
    applyConfigPayload(await setConfig({ pythonPath: p }))
    // Re-read the interpreters too: the list includes the configured one, so a
    // browsed venv only gains its version / readiness / MPI status once it has
    // been probed as the current choice (#122 follow-up).
    try {
      calibPythons.value = (await getCalibrationPythons()).pythons ?? []
    } catch {
      /* keep the list we have; the chips just stay as they were */
    }
    // Emulation is judged by importing autoemulate *in the chosen interpreter*,
    // so the Surrogate tab's availability changes with this pick (#261).
    await refreshEmulatorDefaults()
  } catch {
    /* keep the in-session choice even if persisting fails */
  }
})

// Persist the global random seed server-side. Clearing it (null) is a real choice
// — "no seed, non-deterministic" — so it POSTs '' (the backend's clear signal),
// while a number sets it.
watch(seed, async (s) => {
  if (s === serverSeed) return
  try {
    serverSeed = s
    await setConfig({ seed: s == null ? '' : s })
  } catch {
    /* keep the in-session choice even if persisting fails */
  }
})

// Persist the global cores; a blank field means 1.
watch(numCores, async (n) => {
  const cores = Math.max(1, Number(n) || 1)
  if (cores === serverNumCores) return
  try {
    serverNumCores = cores
    await setConfig({ numCores: cores })
  } catch {
    /* keep the in-session choice even if persisting fails */
  }
})

// Persist the PhLynx URL. Clearing it is a real choice -- "back to the production
// PhLynx" -- so an empty string POSTs too rather than being skipped.
watch(phlynxUrl, async (u) => {
  if (u === serverPhlynxUrl) return
  try {
    serverPhlynxUrl = u
    applyConfigPayload(await setConfig({ phlynxUrl: u }))
  } catch {
    /* keep the in-session choice even if persisting fails */
  }
})

async function setModuleLibraryDirs(dirs) {
  try {
    applyConfigPayload(await setConfig({ moduleLibraryDirs: dirs }))
    // The open workflow's steps are resolved against these, so re-read it.
    if (wf.loaded.value) await wf.refresh()
  } catch (e) {
    sim.setError(errorMessage(e))
  }
}

function addModuleLibrary(dir) {
  if (dir && !moduleLibraryDirs.value.includes(dir)) {
    setModuleLibraryDirs([...moduleLibraryDirs.value, dir])
  }
}

function removeModuleLibrary(dir) {
  setModuleLibraryDirs(moduleLibraryDirs.value.filter((d) => d !== dir))
}

// -- calibration workflows ------------------------------------------------------

const workflowStates = computed(() =>
  Object.fromEntries(wf.tabs.value.map((t) => [t.id, wf.stateOf(t.id)])),
)

// What the next run from the open panel will be, for the Workflow bar's highlight: a new
// workflow, a new step, or which step it changes (a panel that makes no steps: calibration).
// the left tabs' names, for the Workflow chart's chip on the step the open tab's Run changes
// (a tab that runs nothing of its own runs as Calibration, as workflowSummary does)
const WORKFLOW_TAB_NAMES = { calibration: 'Calibration', sensitivity: 'Sensitivity', uq: 'UQ',
  emulator: 'Surrogate', ia: 'Identifiability' }
// What the open tab's Run makes: its step kind, and its flavour (main.py's: a method for the
// kinds the server tells apart by one).
const tabRun = computed(() => {
  const kind = PANEL_KINDS[leftTab.value] ?? 'calibration'
  const settings = ['sensitivity', 'uq', 'ia'].includes(leftTab.value)
    ? PANEL_REFS[leftTab.value].value?.currentSettings?.() : null
  if (leftTab.value === 'ia') {
    const made = stepKindOf('ia', settings ?? {})
    return { kind: made, flavour: made === 'uq' ? 'laplace' : made }
  }
  if (kind === 'sensitivity') return { kind, flavour: settings?.method === 'local' ? 'local' : 'sobol' }
  return { kind, flavour: kind === 'uq' ? settings?.method ?? 'mcmc' : kind }
})
// The step a run from the open step of another kind changes: the server's answer, asked again
// when the step, the tab's analysis, the study or the workflow changes.
const nextStep = ref(null)
let nextAsked = null
const workflowSummary = computed(() =>
  modeSummary(wf.target.value, tabRun.value.kind, wf.described.value, nextStep.value),
)
// The Analysis tab's section for the workflow step selected (a step clicked in the workflow):
// only it is open by default. No step selected: every section is.
const ANALYSIS_SECTIONS = { calibration: 'calibration', combine: 'calibration',
  sensitivity: 'sensitivity', uq: 'uq', emulation: 'emulator', reduction: 'reduction',
  identifiability: 'identifiability', figure: 'figures' }
// A section a finished run opens (a parameter reduction's), until a step is selected.
const analysisFocusRun = ref(null)
watch(() => wf.target.value, () => { analysisFocusRun.value = null })
const analysisFocus = computed(() => {
  if (analysisFocusRun.value) return analysisFocusRun.value
  const t = wf.target.value
  if (t?.mode !== 'edit' || !t.step) return null
  const step = workflowFileSteps.value.find((s) => s.id === t.step)
  return step ? (ANALYSIS_SECTIONS[step.kind ?? 'calibration'] ?? null) : null
})
const workflowFileSteps = computed(() =>
  wf.loaded.value ? (wf.described.value?.workflow?.steps ?? []) : [],
)
const workflowDetails = computed(() => Object.fromEntries(wf.tabs.value.map((t) => [t.id, t])))
// CA's status of each step ({status, stale, best_cost, duration_s, ...}), for the chart's boxes.
// with the last run's error and solver warning of each step (useWorkflow.stepResults)
const workflowResults = computed(() => wf.results.value)
// what the workflow's figure steps drew, for the Analysis tab
const workflowFigureList = computed(() => workflowFigures(workflowFileSteps.value, workflowResults.value))

// The panels, so a step clicked in the Workflow view fills its panel's settings.
const calibrationPanel = ref(null)
const sensitivityPanel = ref(null)
const uqPanel = ref(null)
const emulatorPanel = ref(null)
const iaPanel = ref(null)
const PANEL_REFS = { calibration: calibrationPanel, sensitivity: sensitivityPanel, uq: uqPanel,
  emulator: emulatorPanel, ia: iaPanel }

/**
 * A step's settings to change (its details' "Change its settings"): the next run from its
 * panel changes this step (and reruns what takes from it); a run of another kind leaves it
 * alone (runTargetFor). Its panel opens on the left with its settings, and the step loads as
 * the study (loadWorkflowStep). Opening a step (onOpenWorkflowStep) does the same but
 * leaves the left tab as it is.
 */
async function onSelectWorkflowStep(stepId) {
  const step = workflowFileSteps.value.find((s) => s.id === stepId)
  if (step) await editWorkflowStep(step, { showPanel: true })
}
/**
 * `step` marked "Editing" and its panel (kept mounted) filled with its settings at once; its
 * model then loads behind (CA generates it, seconds on a library model), so a click is not
 * held up by it. `showPanel` brings that panel's tab to the front.
 */
async function editWorkflowStep(step, { showPanel = false } = {}) {
  wf.error.value = ''
  leaveBox()
  wf.editStep(step.id)
  const panel = stepPanel(step.kind)
  if (PANEL_REFS[panel] && showPanel) {
    leftTab.value = panel
    await nextTick()
  }
  await fillBox()
  // a study loaded may re-seed a panel's defaults: onSelectWorkflowTab fills it again
  await loadStepOfBox(step)
}

// The step open for editing ("Editing"): the left panel showing its settings runs it with
// them (RunSplitButton's "Run only <step>"), and every workflow run writes them to it first.
const editingStep = computed(() => {
  const t = wf.target.value
  return t?.mode === 'edit' ? workflowFileSteps.value.find((s) => s.id === t.step) ?? null : null
})
const workflowWritesCalibrated = computed(() => {
  const d = wf.described.value
  const target = d?.plan?.target ?? d?.workflow?.target ?? null
  return !!(externalFile(target) || cellmlFile(target))
})
/** The props that tell the panel on left tab `tab` which step it is set to (if any). */
function panelStepProps(tab) {
  const step = editingStep.value
  const mine = !!step && stepPanel(step.kind) === tab
  return {
    step: mine ? step.id : null,
    writeCalibratedDefault: workflowWritesCalibrated.value,
    ...(tab === 'ia' ? { stepKind: mine ? (step.kind ?? 'calibration') : null } : {}),
  }
}
/** The settings `step`'s panel would give it now, or null. */
function panelSettingsNow(step) {
  return PANEL_REFS[stepPanel(step.kind)]?.value?.currentSettings?.(step.kind ?? 'calibration') ?? null
}

// ----- settings changed for a step and not run yet (#833) --------------------------------
// They are kept in the page (lib/keptSettings) when another box is opened, shown again when
// theirs is, and written to the workflow by the next run that covers their step.
const keptSettings = shallowRef({})
// The box whose settings its panel holds: {id, draft, panel, kind, base, filled, loaded}.
// `base`: the panel before the user changed anything, put back when another box takes the
// panel; `filled`: the settings the step's file gives (a change since is the user's);
// `loaded`: its own study is the open one, so the sliders are its. Null while none is.
const openFill = shallowRef(null)
// While above 0 a panel's settings change by themselves (a fill, a model loading): not kept.
const fillHold = ref(0)
let fillSeq = 0
const panelBases = {}
const workflowPath = () => wf.described.value?.path ?? ''
const keptOf = (id) => keptSettings.value[keptKey(workflowPath(), id)] ?? null
/** The box the next panel Run makes or changes, when a panel holds its settings. */
const openBox = computed(() => {
  const t = wf.target.value
  if (t?.mode === 'new_step' && t.draft) {
    const panel = draftPanels.value[t.draft]
    return panel ? { id: t.draft, draft: true, panel, kind: PANEL_KINDS[panel] } : null
  }
  const step = editingStep.value
  const panel = step && stepPanel(step.kind)
  return panel ? { id: step.id, draft: false, panel, kind: step.kind ?? 'calibration' } : null
})
/** openFill, when it is still the open box's. */
const boxFill = () => (openFill.value && openBox.value?.id === openFill.value.id
  && openBox.value.draft === openFill.value.draft ? openFill.value : null)
function keepNow() {
  const fill = boxFill()
  const now = fill && !fillHold.value ? panelSettingsNow(fill) : null
  if (!now) return
  keptSettings.value = keep(keptSettings.value, {
    workflow: workflowPath(), id: fill.id, draft: fill.draft, panel: fill.panel, kind: fill.kind,
    base: fill.base, filled: fill.filled, now,
    params: fill.loaded ? { ...sliders.analysisDict.value } : null })
}
watch(() => {
  const fill = fillHold.value ? null : boxFill()
  return fill && JSON.stringify([fill.filled, panelSettingsNow(fill)])
}, (json) => { if (json) keepNow() })
/** Another box is about to be opened: keep what the open one's panel holds. */
function leaveBox() {
  keepNow()
  if (openFill.value) panelBases[openFill.value.panel] = openFill.value.base
  openFill.value = null
  fillSeq += 1
}
/** Fill the open box's panel: its step's settings, then the ones kept for it. */
async function fillBox() {
  const box = openBox.value
  const panel = box && PANEL_REFS[box.panel].value
  if (!panel) return
  const mine = ++fillSeq
  const before = boxFill()
  const kept = keptOf(box.id)
  const step = box.draft ? null : editingStep.value
  // twice: a form answers some settings (DEBUG, a method) by setting others at the next tick
  const apply = async (...all) => {
    for (let i = 0; i < 2 && mine === fillSeq; i += 1) {
      for (const values of all) if (values) panel.applySettings?.(values)
      await nextTick()
    }
  }
  fillHold.value += 1
  try {
    await apply(before?.base ?? panelBases[box.panel],
      step ? panelSettings(step, wf.described.value) : kept?.base)
    if (mine !== fillSeq) return
    const filled = panelSettingsNow(box)
    if (!filled) return
    const base = before?.base ?? filled
    if (kept) await apply(withEdits(filled, kept.filled, kept.now))
    if (mine !== fillSeq) return
    openFill.value = { ...box, base, filled, loaded: before?.loaded ?? false }
  } finally {
    fillHold.value -= 1
  }
  keepNow()
}
/** Load the open step's study; its slider values are then the step's own. */
async function loadStepOfBox(step) {
  const loaded = await loadWorkflowStep(step)
  if (loaded && boxFill()?.id === step.id) openFill.value = { ...openFill.value, loaded: true }
  return loaded
}
/** The open step's settings were written to it as its panel has them. */
function noteWritten(step) {
  dropKept(step.id)
  const filled = panelSettingsNow(step)
  if (filled && boxFill()?.id === step.id) openFill.value = { ...openFill.value, filled }
}
function dropKept(id) {
  keptSettings.value = drop(keptSettings.value, keptKey(workflowPath(), id))
}
/** Discard the settings kept for a box: a step's panel shows its file's again; a new step
 * forgets the kind chosen for it. */
async function discardKept(id) {
  const kept = keptOf(id)
  const open = boxFill()?.id === id
  dropKept(id)
  if (!kept?.draft) {
    if (open) await fillBox()
    return
  }
  if (open) {
    fillSeq += 1
    openFill.value = null
    PANEL_REFS[kept.panel].value?.applySettings?.(kept.base)
    panelBases[kept.panel] = kept.base
  }
  const { [id]: _, ...rest } = draftPanels.value
  draftPanels.value = rest
  if (wf.target.value?.draft === id) wf.useDefault()
}
/** The kept boxes of the open workflow, `{id: panel}`, for the chart's "unsaved". */
const keptPanels = computed(() => Object.fromEntries(Object.values(keptSettings.value)
  .filter((e) => e.workflow === workflowPath()).map((e) => [e.id, e.panel])))
/** The open box, when the left tab shows its panel and it has settings kept. */
const unsavedOpen = computed(() => {
  const box = openBox.value
  return box && box.panel === leftTab.value && box.id in keptPanels.value ? box : null
})
watch(() => wf.described.value, (d) => { keptSettings.value = dropGone(keptSettings.value, d) })
/** Rename a step: the settings kept for it follow its new name. '' when done, else why not. */
async function renameWorkflowStepKept(stepId, to) {
  keepNow()
  const kept = keptOf(stepId)
  const why = await wf.renameStep(stepId, to)
  if (why) return why
  const id = String(to).trim()
  if (openFill.value?.id === stepId) openFill.value = { ...openFill.value, id }
  if (kept) {
    dropKept(stepId)
    keptSettings.value = keep(keptSettings.value, { ...kept, id })
  }
  return ''
}
/** The model to write a step's kept settings on: the one it was last loaded as, else its own
 * loaded now (not as the study); the open study's for a step with no model (a reduction). */
async function modelOfStep(step) {
  const { model_id: known } = (await getWorkflowStepModel(step.id)) ?? {}
  if (known) return known
  const view = workflowDetails.value[step.id]?.viewable !== false ? step.id
    : step.on_target ? 'target' : null
  if (!view) return model.modelId.value
  const opened = await openWorkflowView(view, workingDir.value.trim(),
    view === 'target' ? { inputsFrom: step.id } : {})
  return opened.model_id
}
/** Write the settings kept for `step`, which is not the open study: it keeps its own
 * obs_data, params_for_id and start point (workflow_target.settings_only). */
async function writeKept(step, kept) {
  const edited = changedKeys(kept.filled, kept.now)
  if (!kept.params && ['start_from', 'nominal'].some((k) => edited.includes(k) && kept.now[k] === 'current')) {
    throw new Error('it starts from the current slider values, which are only known with the '
      + 'step open: open it, then run')
  }
  return writeStepSettings(STEP_FORMS[step.kind ?? 'calibration'], kept.now,
    { mode: 'edit', step: step.id, edited, settings_only: true },
    { modelId: await modelOfStep(step), params: kept.params })
}

// A step that has run, opened: its saved results are what is shown (Progress, Analysis), and
// the Output plots say so (`savedView`, the step's id) rather than starting a live run of
// the model it loaded. `liveHold` keeps the debounced watcher from running while the load
// is in ('loading'), then while the parameters and obs_data are still the ones it loaded
// (`{params, obs}`): a slider moved, a value changed or Simulate runs it as always.
const savedView = ref(null)
// The plots area kept as it is on screen (v-memo) while a step whose last run is kept loads: that
// run's plots replace it in one go.
const plotsHeld = ref(false)
let liveHold = null
let holdSeq = 0
function releaseLiveHold() {
  liveHold = null
  savedView.value = null
  plotsHeld.value = false
}
function liveRunHeld() {
  if (!liveHold) return false
  if (liveHold === 'loading') return true
  if (liveHold.params === JSON.stringify(sliders.paramDict.value)
    && liveHold.obs === obs.obsData.value) return true
  releaseLiveHold()
  return false
}
// The step opened on its saved results ({view, sig}: the values it opened at) and, per step, the
// last live run at those values (`stepRuns`, arrays kept by reference): the step opened again
// shows that run rather than asking for Simulate. A run at other values (a slider moved) is not kept.
let runStep = null
const stepRuns = createStepRuns()
const stepRunSig = () => `${JSON.stringify(sliders.paramDict.value)}\n${JSON.stringify(obs.obsData.value)}`
watch(workingDir, () => {
  stepRuns.clear()
  keptSettings.value = {}
})
/** The Output plots' Simulate, on a step's saved results: the live run at these values. */
function onSimulateSavedStep() {
  releaseLiveHold()
  runSimulation()
}

/**
 * Load a step as the current study, so Imports show its model, obs_data and params_for_id;
 * a sweep or simulation on the target shows the target's model with its own obs_data and
 * params_for_id, and a step with no model at all (a set, a figure, a reduction) has nothing
 * to load. A step that has run (done, or stale) is held from the live run (`liveHold`).
 */
async function loadWorkflowStep(step) {
  const stepId = step.id
  // a shared fit step is viewed a part at a time (CA's "step/part"): the part last open, else its first
  const parts = sharedFitParts(step)
  if (parts.length && !parts.includes(workflowParts.value[stepId])) {
    workflowParts.value = { ...workflowParts.value, [stepId]: parts[0] }
  }
  const view = parts.length ? `${stepId}/${workflowParts.value[stepId]}`
    : workflowDetails.value[stepId]?.viewable !== false ? stepId
      : step.on_target ? 'target' : null
  if (!view) return false
  const mine = ++holdSeq
  const hold = ['done', 'stale'].includes(wf.stateOf(stepId))
  // a step that has run says so at once, so the plots of the step left do not flash up meanwhile;
  // one with a kept run is about to show its own plots, so what is on screen stays until then
  if (hold) {
    liveHold = 'loading'
    plotsHeld.value = stepRuns.has(view)
    if (!plotsHeld.value) savedView.value = stepId
  } else releaseLiveHold()
  let loaded = false
  try {
    // a step run on the target takes the target's model with its own inputs; a shared fit part has its own
    loaded = await onSelectWorkflowTab(view, view === 'target' ? { inputsFrom: stepId } : {})
  } finally {
    if (hold && mine === holdSeq) {
      if (loaded) {
        // the watchers the load set off have run (and been held) by the next tick
        await nextTick()
        if (mine === holdSeq) {
          runStep = { view, sig: stepRunSig() }
          const run = stepRuns.recall(view, runStep.sig)
          if (run) {
            sim.setExperiments(run.experiments, run.warnings, null, run.cost)
            lastRunAt.value = paramSignature()
            releaseLiveHold()
          } else {
            liveHold = { params: JSON.stringify(sliders.paramDict.value), obs: obs.obsData.value }
            savedView.value = stepId
            plotsHeld.value = false
          }
        }
      } else releaseLiveHold()
    }
  }
  return loaded
}

/** "New step": the next run, of whatever kind, is added as a step. */
/** New step: a new box on the workflow chart, which the next run of any kind makes a step. */
async function onNewWorkflowStep() {
  leaveBox()
  if (wf.loaded.value) await wf.addDraft()
  else wf.newStep()
}

/**
 * A model box's choice: the box's model becomes the study -- the model alone, taken from a
 * step already on that model (the target for the target's model), with no obs_data or
 * params_for_id, since a new step brings its own: Imports highlight its obs_data box. The
 * chosen tab opens on the left, and its next run makes the box that step.
 */
async function onWorkflowDraftAction({ draft, model: boxModel, panel, simulation = false,
  chooseParams = false, sweep = false, configure = false }) {
  if (sweep) {
    // a Sweep box runs the merged target over the study's obs_data, set up in its own form in
    // the Workflow view: Imports ask for the obs_data when there is none
    needsObsData.value = !loadedObsFilename.value
    return
  }
  // the new step already open in its panel: nothing to load again
  if (!configure && PANEL_REFS[panel] && boxFill()?.id === draft && openFill.value.panel === panel) {
    leftTab.value = panel
    return
  }
  leaveBox()
  if (PANEL_REFS[panel]) draftPanels.value = { ...draftPanels.value, [draft]: panel }
  const same = (m) => JSON.stringify(m ?? null) === JSON.stringify(boxModel ?? null)
  const step = boxModel ? workflowFileSteps.value.find((s) => s.model && same(s.model)) : null
  const target = wf.described.value?.workflow?.target
  // a new workflow with no step yet (#512) is of the study already loaded, and CA builds no
  // target of it until it has one: the box goes on as the study is
  // a box on a model no step uses and that is not the target (a module of the target, or a
  // library module): a new step on it starts with no obs_data or params_for_id (#647), and a
  // library module's model loads alone, as a new step on it runs it (#649)
  const fresh = !!boxModel && !step && !same(target) && !wf.described.value?.empty
  const module = fresh && boxModel.module_type ? boxModel : null
  const view = wf.described.value?.empty ? null
    : step && workflowDetails.value[step.id]?.viewable !== false ? step.id
      : boxModel && !step && same(target) ? 'target' : module ? 'module' : null
  if (fresh) clearStudyInputs()
  // the view's model without its inputs: a new step brings its own
  const opening = { inputs: false, ...(module ? { module } : {}) }
  if (configure) {
    // the Configure dialog: on the target's model (every step of a working dir's study
    // workflow is), the study stays as it is, its obs_data and params_for_id the step's to
    // take; a box on another model (a library module) loads that model, as the tab would
    if (view && boxModel && !same(target)) await onSelectWorkflowTab(view, opening)
    wf.chooseDraft(draft)
    configureBox.value = { id: draft, form: PANEL_FORMS[panel], mode: 'draft', tab: panel,
      model: boxModel ?? null }
    return
  }
  if (chooseParams) {
    // no panel makes it: Choose parameters in the Workflow view does, from the study's
    // params_for_id. On the target's model the study stays as it is, so its params_for_id is
    // there to choose from and the form opens at once; Imports ask for one only when there is
    // none (or the box is on another model, which loads with none)
    if (view && boxModel && !same(target)) await onSelectWorkflowTab(view, opening)
    needsParams.value = !loadedParamsFilename.value
    reductionDraft.value = draft
    return
  }
  if (view) await onSelectWorkflowTab(view, opening)
  needsObsData.value = !simulation || !loadedObsFilename.value || !!view
  if (simulation) {
    // no panel makes it: Add simulation in the Workflow view does, once it has its obs_data
    simulationDraft.value = draft
    return
  }
  wf.chooseDraft(draft)
  if (!PANEL_REFS[panel]) return
  leftTab.value = panel
  await fillBox()
  // its study is the open one: a start at the slider values is at these
  if (boxFill()?.id === draft) openFill.value = { ...openFill.value, loaded: true }
}

// ----- the Workflow view's Configure dialog: a step set up without running it -----------
// The box whose dialog is open: {id, form, mode: 'draft' | 'step', tab, initial}, or null.
const configureBox = ref(null)
// The dialog's form for each left-hand tab, and for each step kind.
const PANEL_FORMS = { calibration: 'calibration', sensitivity: 'sensitivity', uq: 'uq',
  emulator: 'emulation', ia: 'ia' }
const STEP_FORMS = { calibration: 'calibration', sensitivity: 'sensitivity', uq: 'uq',
  emulation: 'emulation', identifiability: 'identifiability', reduction: 'reduction' }
// The run that makes a step of each form, and whether it takes the slider values.
const FORM_RUNS = {
  calibration: ['calibration', startCalibration, true],
  sensitivity: ['sensitivity', startSensitivity, true],
  uq: ['uq', startUQ, false],
  emulation: ['emulation', startEmulatorTraining, false],
  identifiability: ['ia', startUQ, false],
  reduction: ['reduction', startParamReduction, true],
}
// Each form's props: what its tab gives it.
const configureFormProps = computed(() => ({
  calibration: { defaults: calibDefaults.value, adAvailable: adAvailable.value,
    gradientSources: gradientSources.value, mpiexecAvailable: mpiexecAvailable.value,
    globalCores: numCores.value || 1 },
  sensitivity: { defaults: saDefaults.value, adAvailable: adAvailable.value,
    gradientSources: localGradientSources.value, mpiexecAvailable: mpiexecAvailable.value,
    globalCores: numCores.value || 1,
    predictionFeatureCount: predictionFeatureCount.value },
  uq: { defaults: uqDefaults.value, mpiexecAvailable: mpiexecAvailable.value,
    globalCores: numCores.value || 1 },
  emulation: { defaults: emuDefaults.value, mpiexecAvailable: mpiexecAvailable.value,
    globalCores: numCores.value || 1,
    predictionFeatureCount: predictionFeatureCount.value },
  identifiability: { defaults: iaDefaults.value },
  reduction: { defaults: iaDefaults.value, sobolRuns: sobolRuns.value },
}))
// The arrows drawn into the box being set up: pending on a box, written on a step.
const configureArrows = computed(() => {
  const box = configureBox.value
  if (!box) return []
  if (box.mode === 'draft') {
    return (wf.described.value?.layout?.links ?? [])
      .filter((l) => l.target === box.id).map((l) => ({ key: l.key, source: l.source }))
  }
  const step = workflowFileSteps.value.find((s) => s.id === box.id) ?? {}
  const out = []
  for (const key of ['start_from', 'result_from', 'params_for_id_from', 'emulator_from',
    'sensitivity_from', 'fixed_from', 'priors_from']) {
    const values = key === 'fixed_from' ? fixedFromEntries(step, workflowFileSteps.value)
      : [].concat(step[key] ?? [])
    for (const v of values) {
      out.push({ key, source: typeof v === 'string' ? v : (v.step ?? v.from ?? '') })
    }
  }
  return out
})
const configureFitChoices = computed(() =>
  fitChoices(loadedParamsRaw.value, model.variables.value))
// An existing step's params_for_id as its Configure dialog loaded it: an edit since (its
// Edit) is the study's until Save gives it to the step, which the dialog says.
const configureParamsAtOpen = ref(null)
const configureInputs = computed(() => {
  const box = configureBox.value
  const step = box?.mode === 'step' ? workflowFileSteps.value.find((s) => s.id === box.id) : null
  const file = typeof step?.params_for_id === 'string' ? step.params_for_id : null
  return {
    obsData: loadedObsFilename.value, params: loadedParamsFilename.value,
    fits: calibrationFits.value,
    paramsEdited: !!step && configureParamsAtOpen.value !== null
      && JSON.stringify(loadedParamsRaw.value) !== configureParamsAtOpen.value,
    sharedWith: file ? workflowFileSteps.value
      .filter((s) => s.id !== step.id && s.params_for_id === file).map((s) => s.id) : [],
  }
})

/** A step's "Change its settings" (or its menu's Edit settings) in the Workflow view: the
 * Configure dialog on it, its own obs_data and params_for_id loaded as the study's. */
async function onConfigureStep(stepId) {
  const step = workflowFileSteps.value.find((s) => s.id === stepId)
  if (!step) return
  wf.error.value = ''
  leaveBox()
  wf.editStep(stepId)
  const kept = keptOf(stepId)
  const initial = panelSettings(step, wf.described.value)
  configureParamsAtOpen.value = null
  configureBox.value = { id: stepId, form: STEP_FORMS[step.kind ?? 'calibration'],
    mode: 'step', tab: stepPanel(step.kind),
    initial: kept ? withEdits(initial, kept.filled, kept.now) : initial }
  await fillBox()
  await loadStepOfBox(step)
  if (configureBox.value?.id === stepId) {
    configureParamsAtOpen.value = JSON.stringify(loadedParamsRaw.value)
  }
}

/**
 * The dialog's Save: the run its tab would make, with workflow_target.configure_only, so the
 * step is written and nothing runs; Save and run now then runs it (and a calibration it made
 * first) in the workflow. Either shows the answer's notices (the solver a step was given or
 * lost) in the Workflow view and the step's tab. '' when done, else why not.
 */
async function saveConfigured({ form, settings, run, fit = null }) {
  const box = configureBox.value
  if (!box || !FORM_RUNS[form]) return 'nothing to set up'
  if (!workingDir.value.trim()) return 'choose a working directory first'
  if (fit) {
    // only some entries ticked: the step names a params_for_id of those, stored as the
    // params_for_id editor stores one; the study's own is loaded back after
    return withFitSubset(fit, () => saveConfigured({ form, settings, run }))
  }
  const where = box.mode === 'draft' ? { mode: 'new_step', draft: box.id }
    : { mode: 'edit', step: box.id }
  let steps
  try {
    steps = await writeStepSettings(form, settings, where)
  } catch (e) {
    return errorMessage(e)
  }
  // the box is as the dialog left it: nothing is kept for it, open in its panel or not
  if (openFill.value?.id === box.id) {
    panelBases[openFill.value.panel] = openFill.value.base
    openFill.value = null
  }
  dropKept(box.id)
  wf.useDefault()
  // what setting the step up left out or gave it: in the Workflow view and the step's tab
  noticesStep.value = steps.at(-1) ?? null
  if (run && steps.length) {
    onRunWorkflow({ ...(steps.length === 1 ? { only: steps[0] } : { toStep: steps.at(-1) }),
      notices: stepNotices })
  } else {
    wf.jobNotices.value = stepNotices
  }
  return ''
}

/**
 * Write `settings` (a run of `form`'s) to the step `where` names (a workflow_target), with
 * workflow_target.configure_only, so nothing runs; the workflow is read again. The ids of the
 * steps written (a run that makes a calibration first writes two). Throws when refused.
 * `modelId`, `params`: the model and slider values to write it on, else the open study's.
 */
async function writeStepSettings(form, settings, where,
  { modelId = model.modelId.value, params = { ...sliders.analysisDict.value } } = {}) {
  const [kind, start, slidersToo] = FORM_RUNS[form]
  const target = { ...where, workflow: wf.described.value?.path ?? undefined,
    configure_only: true }
  const made = await start(modelId, runPayload(kind, settings, target),
    slidersToo ? params : null)
  stepNotices = made?.notices ?? []
  await wf.refresh()
  return made?.configured ?? []
}

/** What the last writeStepSettings left out of the step, for the user (`notices`). */
let stepNotices = []
// The step whose run gave the Workflow store's jobNotices: its own tab shows them too (#766).
const noticesStep = ref(null)
const stepJobNotices = computed(() => {
  const step = editingStep.value
  return step && step.id === noticesStep.value && stepPanel(step.kind) === leftTab.value
    ? wf.jobNotices.value : []
})

/**
 * Run `save` with the study's params_for_id cut to the entries `keep` names (a new stored
 * version, as the params_for_id editor saves one), then load the study's full one back, so
 * the left-hand tabs and the next box see what they did. '' when done, else why not.
 */
async function withFitSubset(keep, save) {
  const { full, subset } = fitDocs(loadedParamsRaw.value, model.variables.value, keep)
  const original = loadedParamsFilename.value ?? 'params_for_id.json'
  const stem = original.replace(/\.(csv|json)$/i, '')
  const upload = async (doc, filename) => {
    const file = new File([JSON.stringify(doc, null, 1)], filename, { type: 'application/json' })
    const data = await uploadParamsForId(file, model.modelId.value,
      { filename, workingDir: workingDir.value.trim() })
    onParamsLoaded({ ...data, filename })
  }
  try {
    await upload(subset, `${stem}_${configureBox.value?.id ?? 'step'}.json`)
  } catch (e) {
    return errorMessage(e)
  }
  let why
  try {
    why = await save()
  } finally {
    try {
      await upload(full, original.replace(/\.csv$/i, '.json'))
    } catch (e) {
      why = why || `set up, but the study's params_for_id was not loaded back: ${errorMessage(e)}`
    }
  }
  return why
}

/** The dialog's Edit: the study's obs_data or params_for_id in its editor; saved, the new
 * version is the study's and the dialog shows it. */
function onConfigureEditInput(role) {
  if (rhsCollapsed.value) restoreRhs()
  if (role === 'obs_data') fileImport.value?.openObsEditor()
  else fileImport.value?.openParamsEditor()
}

/** The dialog's Open in the tab: the tab's own flow (run as you go) instead. */
function onConfigureOpenTab() {
  const box = configureBox.value
  configureBox.value = null
  if (!box) return
  if (box.mode === 'draft') {
    onWorkflowDraftAction({ draft: box.id, model: box.model, panel: box.tab })
  } else {
    onSelectWorkflowStep(box.id)
  }
}

/** The dialog's Change…: the file chosen loads as the study's, as a drop on its Imports box
 * would, and the dialog shows it (Save then gives it to the step). */
function onConfigureChangeInput({ role, file }) {
  if (role === 'obs_data') fileImport.value?.loadObsFile(file)
  else fileImport.value?.loadParamsFile(file)
}

/**
 * An orange box's Calibrate these: a model box right of the reduction, taking the parameters it
 * keeps, opened in the Calibration tab as a model box's Calibrate is, with those parameters as
 * the study's params_for_id (what the tab shows and its run needs). '' when done, else why not.
 */
async function onCalibrateReduction(stepId) {
  const made = await wf.calibrateReduction(stepId)
  if (made.why) return made.why
  // the box takes the reduction, so opening it loads the kept parameters (below)
  await onWorkflowDraftAction({ draft: made.draft, model: made.model, panel: 'calibration' })
  return ''
}

/** What the calibration the next run makes or changes fits, when it takes its parameters from
 * a reduction (the Calibration tab's "Fits only ..."): {from, parameters}, else null. */
const calibrationFits = computed(() => {
  const t = wf.target.value
  const steps = workflowFileSteps.value
  let from = null
  if (t?.mode === 'new_step' && t.draft) {
    from = (wf.described.value?.layout?.links ?? [])
      .find((l) => l.target === t.draft && l.key === 'params_for_id_from')?.source ?? null
  } else if (t?.mode === 'edit' && t.step) {
    from = steps.find((s) => s.id === t.step)?.params_for_id_from ?? null
  }
  if (!from) return null
  const options = steps.find((s) => s.id === from)?.settings?.param_reduction_options ?? {}
  return { from, parameters: options.method === 'manual' ? (options.parameters ?? null) : null }
})

// Whenever the calibration the next run makes or changes takes an orange box's parameters --
// by Calibrate these, or an arrow drawn by hand, before or after Calibrate was chosen -- those
// parameters become the study's params_for_id: what the tab shows and the run sends. Once per
// pairing, so a params_for_id loaded by hand afterwards stays.
let adoptedFits = ''
watch(
  () => {
    const t = wf.target.value
    const at = t?.mode === 'new_step' ? t.draft : t?.mode === 'edit' ? t.step : null
    const from = calibrationFits.value?.from
    return at && from && model.modelId.value ? `${at}<-${from}@${model.modelId.value}` : ''
  },
  async (key) => {
    if (!key || key === adoptedFits) return
    adoptedFits = key
    const from = calibrationFits.value.from
    try {
      onParamsLoaded(await adoptWorkflowReduction(model.modelId.value, from))
      needsParams.value = false
    } catch (e) {
      sim.setError(`Could not load the parameters ${from} keeps: ${errorMessage(e)}`)
    }
  },
)

// The Choose parameters box waiting for its params_for_id (the Workflow view's form), or null.
const reductionDraft = ref(null)
// Imports highlight the params_for_id box: a Choose parameters box chooses from its entries.
const needsParams = ref(false)
function onReductionMade() {
  reductionDraft.value = null
  needsParams.value = false
}

// The Simulation box waiting for its obs_data (Add simulation in the Workflow view), or null.
const simulationDraft = ref(null)
/** The study's obs_data in its editor (a Simulate or Sweep box's protocol), the import panel
 * shown if it was hidden. */
function openObsDataEditor() {
  if (rhsCollapsed.value) restoreRhs()
  fileImport.value?.openObsEditor()
}
function onSimulationMade() {
  simulationDraft.value = null
  needsObsData.value = false
}

/**
 * The first box on the blank chart of New workflow: the workflow is written now, with no
 * steps, so the box has somewhere to go (#512). False when it could not be (the workflow
 * store's error says why).
 */
async function startEmptyWorkflow() {
  const refusal = workingDirRefusal(workingDir.value)
  if (refusal || !model.modelId.value) {
    wf.error.value = refusal || "load a model first: it is the new workflow's target"
    return false
  }
  const dir = workingDir.value.trim()
  if (!(await wf.startEmpty(model.modelId.value, dir))) return false
  await wf.listIn(dir)
  return true
}

// The chart's edits, for the Workflow view (each async, '' when done, else why not).
const workflowEditor = {
  link: (arrow) => wf.link(arrow),
  unlink: (arrow) => wf.unlink(arrow),
  place: (node, col, row) => wf.place(node, col, row),
  placeMany: (positions) => wf.placeMany(positions),
  nameColumn: (col, name) => wf.nameColumn(col, name),
  setDescription: (text) => wf.setDescription(text),
  saveParameterSet: (replace) => wf.saveParameterSet(replace),
  shiftColumnNames: (fromCol) => wf.shiftColumnNames(fromCol),
  addDraft: async (col, row, onTarget, boxModel, action) => {
    if (wf.target.value.mode === 'new_workflow') {
      if (!(await startEmptyWorkflow())) return null
      // the blank chart's model box stands for the study's model: the new workflow's target
      if (boxModel) boxModel = wf.described.value?.workflow?.target ?? null
    }
    return wf.addDraft(col, row, onTarget, boxModel, action)
  },
  setValues: (form) => wf.setValues(form),
  setValueOrigin: (form) => wf.setValueOrigin(form),
  // a new calibration step fits the study's obs_data
  calibrateValue: (form) => wf.calibrateValue({ ...form, modelId: model.modelId.value }),
  editValues: (form) => wf.editValues({ ...form, modelId: model.modelId.value }),
  // a Python derivation for a value (Q-0337): read for its form, set, removed
  pythonDerivation: (name) => getWorkflowPythonDerivation(name),
  setPythonDerivation: (form) => wf.setPythonDerivation(form),
  removePythonDerivation: (name) => wf.removePythonDerivation(name),
  combine: (form) => wf.combine(form),
  makeSharedFit: (form) => wf.makeSharedFit(form),
  makeFigure: (form) => wf.makeFigure(form),
  figureFunctions: () => workflowFigureFunctions(),
  // Create your own: a script beside the workflow, opened, saved and plotted
  openFigureScript: (form) => openWorkflowFigureScript(form),
  writeFigureScript: (form) => writeWorkflowFigureScript(form),
  plotFigure: (form) => plotWorkflowFigure(form),
  // a reduction chosen by hand keeps entries of the study's params_for_id
  chooseParameters: (form) => wf.chooseParameters({ ...form, modelId: model.modelId.value }),
  reductionCandidates: (stepId = null) => workflowReductionCandidates(model.modelId.value, stepId),
  calibrateReduction: (stepId) => onCalibrateReduction(stepId),
  // a simulation's protocol is the study's obs_data unless its form names a file
  makeSweep: (form) => wf.makeSweep({ ...form, modelId: model.modelId.value }),
  chooseDraft: (draft) => {
    leaveBox()
    wf.chooseDraft(draft)
  },
  deleteDraft: (draft) => wf.deleteDraft(draft),
}

/**
 * Load one tab of the workflow -- a submodule step, or the supermodule -- as the
 * current study, through the same handlers a dropped archive goes through; then
 * that step's own calibration results, if it has run, as a reopened run's are.
 */
// A new workflow step on the study's model needs an obs_data of its own: Imports highlight
// its obs_data box until one is given (a model box's choice sets it).
const needsObsData = ref(false)

/** Open a workflow tab as the study; `{inputs: false}`: its model only, with no obs_data or
 * params_for_id (a new step on that model brings its own). */
// The latest tab asked for: a slower load of an earlier click is not applied over it.
let selectSeq = 0
// The open tab as it was opened, `{tabId, options, params, obs}`: the study is untouched while
// its sliders and obs_data are still those.
let openTab = null
const studyParams = () => JSON.stringify(sliders.paramDict.value)
// The workflow box whose study is loading, named in Imports until it arrives.
const loadingStudy = ref('')
// Why the open workflow tab's plots will be slow (a long warm-up at the step cap, #735), as
// `{modelId, text}`: shown while that tab's model is the one loaded.
const warmupWarning = ref(null)
/**
 * A tab the user opens (a step's "Open its model", the Target box, a step's obs_data saved in
 * the editor). A step's tab makes that step the one a panel run changes, as opening its box
 * does (editWorkflowStep), so the run never goes to another step of its kind (#824); any
 * other tab leaves no step to change.
 */
async function onOpenStepTab(tabId) {
  const step = workflowFileSteps.value.find((s) => s.id === tabId)
  if (step) return editWorkflowStep(step)
  leaveBox()
  if (wf.target.value.mode === 'edit') wf.useDefault()
  return onSelectWorkflowTab(tabId)
}
/** The panels settle once the loaded model's config is read: the open box's is filled again. */
async function refillAfterLoad() {
  await configRead
  await nextTick()
  fillHold.value -= 1
  if (!fillHold.value && boxFill()) await fillBox()
}
async function onSelectWorkflowTab(tabId, options = {}) {
  runStep = null
  needsObsData.value = false
  tabBehind.value = false
  openTab = null
  const mine = ++selectSeq
  const box = options.inputsFrom || tabId
  loadingStudy.value = box === 'target' ? 'the target' : box
  let opened
  let held = false
  // loading until its model and inputs are in, so what they replace holds its place till then
  try {
    opened = await wf.select(tabId, workingDir.value.trim(), options)
    if (mine !== selectSeq) return false
    if (!opened) {
      if (wf.error.value) sim.setError(wf.error.value)
      return false
    }
    warmupWarning.value = opened.warmup_warning
      ? { modelId: opened.model_id, text: opened.warmup_warning } : null
    // the model and inputs going in change the panels' settings by themselves
    keepNow()
    held = true
    fillHold.value += 1
    await onModelLoaded({ ...opened, filename: opened.model_filename })
    if (opened.obs_data && !opened.obs_data.error) {
      onObsDataLoaded({ ...opened.obs_data, model_id: opened.model_id })
    }
    if (opened.params_for_id && !opened.params_for_id.error) {
      onParamsLoaded({
        params: opened.params_for_id.params,
        filename: opened.params_for_id.filename,
        dropped: opened.params_for_id.dropped,
      })
    }
  } finally {
    if (mine === selectSeq) loadingStudy.value = ''
    if (held) refillAfterLoad()
  }
  // Before the results are read, which changes no slider: one moved meanwhile is the user's.
  await nextTick()
  if (mine === selectSeq) openTab = { tabId, options, params: studyParams(), obs: obs.obsData.value }
  // The step's calibration, and its MCMC run beside it, from CA's param_id dir.
  const runDir = opened.workflow_view?.param_id_output_dir
  if (runDir) {
    try {
      const view = opened.workflow_view
      const found = await loadWorkingDir(
        view.results_dir || runDir, view.step_id || view.view, runDir)
      if (!found.error) applyLoadedOutputs(found)
    } catch {
      /* the step's results are a bonus; the model is what the tab is for */
    }
  }
  // A sensitivity, emulation, identifiability or uq step's own results (read with the tab).
  const stepOutputs = opened.workflow_view?.step_outputs
  if (stepOutputs) applyLoadedOutputs(stepOutputs)
  return true
}

// A workflow run has finished steps since the open tab was opened, so the values fixed in it
// and what it says is not yet calibrated may be out of date. On the chart the tab is opened
// again, as a click on its box would; inside a step that waits for the return to the chart,
// unless the open step is one the run finished, so its Analysis shows the new result (#789). A
// study the user has changed since (a slider, its obs_data) is left until they click a box.
const tabBehind = ref(false)
watch(() => wf.jobState.value, (state, before) => {
  if (before === 'running' && state !== 'running'
    && Object.values(wf.jobStates.value).includes('done')) tabBehind.value = true
})
// 'chart' or 'step' (not true) so that a reopen skipped inside the step is tried again on the chart.
watch(() => tabBehind.value && (workflowLevel.value === 'chart' ? 'chart'
  : !!openTab && wf.jobStates.value[openTab.tabId] === 'done' && 'step'), (reopen) => {
  if (!reopen || !openTab || openTab.options.inputs === false) return
  if (wf.selected.value !== openTab.tabId) return
  if (openTab.params !== studyParams() || openTab.obs !== obs.obsData.value) return
  onSelectWorkflowTab(openTab.tabId, openTab.options)
})

// What the Workflow view is waiting on, said over the chart and in the status bar (#585):
// opening a workflow, then building its target's model, each takes seconds.
const ACTIVITY_SLOW_MS = 3000
const workflowActivity = computed(() => {
  if (wf.opening.value) return `Opening ${wf.opening.value}…`
  if (!loadingStudy.value) return ''
  // a click waits for the box the background build is on
  const behind = wf.warmUp.value?.state === 'building' ? ', after the box being built in the background' : ''
  return `Loading ${loadingStudy.value}: building its model${behind}…`
})
const activityStartedAt = ref(0)
const activityNow = ref(0)
let activityTick = null
watch(
  () => !!workflowActivity.value,
  (on) => {
    clearInterval(activityTick)
    activityTick = null
    if (!on) return
    activityStartedAt.value = activityNow.value = Date.now()
    activityTick = setInterval(() => (activityNow.value = Date.now()), 1000)
  },
)
onBeforeUnmount(() => clearInterval(activityTick))
const showActivity = useLate(workflowActivity)
const workflowActivityLabel = computed(() => {
  if (!showActivity.value) return ''
  const ms = activityNow.value - activityStartedAt.value
  return ms >= ACTIVITY_SLOW_MS ? `${workflowActivity.value} ${Math.floor(ms / 1000)} s` : workflowActivity.value
})

/** Update the workflow the archive was sent from, and open it as onOpenWorkflow does (#640). */
async function onUpdateOfferedWorkflow() {
  const opened = await wf.updateFromOffered(workingDir.value.trim())
  if (opened?.loaded && !opened.plan_error) await onSelectWorkflowTab('target')
}

async function onOpenWorkflow(source) {
  stepRuns.clear()
  const opened = await wf.open({ ...source, workingDir: workingDir.value.trim() })
  // Straight to the supermodule: it is what the workflow is about.
  if (opened?.loaded && !opened.plan_error) await onSelectWorkflowTab('target')
}

// A run keeps every input and output in the working dir, so without one it is
// refused here, in the panel that started it, before anything is sent.
function refuseWithoutWorkingDir(store, stateKey = 'state', errorKey = 'error') {
  const refusal = workingDirRefusal(workingDir.value)
  if (!refusal) return false
  store[stateKey].value = 'error'
  store[errorKey].value = refusal
  return true
}

// The workflow run for the Progress tab: each step it runs, in the workflow's order.
const workflowRun = computed(() => (wf.jobState.value === 'idle' ? null : {
  steps: runSteps(workflowFileSteps.value.map((s) => s.id), wf.jobStates.value, wf.stepInfo.value),
  state: wf.jobState.value,
  error: wf.jobError.value,
}))
// A running calibration step's curves are the Calibration section's (no calibration of the
// panel's can run beside a workflow), except inside another step, which keeps its own (#617).
watch(() => wf.stepProgress.value, (p) => {
  if (showsRunningProgress(workflowLevel.value, workflowStep.value, p)) calib.applyProgress(p)
})

/**
 * Run the workflow (`which`: all of it, or {only | fromStep | toStep | staleOnly}). With a
 * step open for editing, its panel's settings are written to it first when they changed
 * since the panel was filled, or always when that panel's own Run started this (`settings`,
 * its settings then): so the step runs what its panel shows, or the run is refused saying so.
 * Only the settings the user changed are written (`edited`); the app's solver settings never
 * are (the step runs with its own and the workflow's). The settings kept for the other steps
 * the run covers (keptSettings) are written to them before that.
 */
async function onRunWorkflow(which, settings = null) {
  if (refuseWithoutWorkingDir(wf, 'jobState', 'jobError')) return
  keepNow()
  const step = editingStep.value
  const filled = step && boxFill()?.id === step.id ? openFill.value.filled : null
  const now = settings ?? (filled ? panelSettingsNow(step) : null)
  let run = which
  const notices = []
  const written = [] // the steps whose kept settings are in the workflow already
  const refuse = (why) => {
    wf.jobState.value = 'error'
    wf.jobError.value = `Not run: ${why}`
      + (written.length ? `${/[.!?]$/.test(why) ? '' : '.'} Those of ${written.join(', ')} were written to the workflow.` : '')
  }
  // a run that also made the calibration a step starts from wrote two steps: run both
  const wrote = (steps) => {
    if (run.only && run.only === steps.at(-1) && steps.length > 1) run = { ...run, only: '', toStep: steps.at(-1) }
    notices.push(...stepNotices)
  }
  for (const id of coveredSteps(which, workflowFileSteps.value)) {
    const kept = keptOf(id)
    if (!kept || id === step?.id) continue
    try {
      wrote(await writeKept(workflowFileSteps.value.find((s) => s.id === id), kept))
    } catch (e) {
      refuse(`the unsaved settings of ${id} were not written to it: ${errorMessage(e)}`)
      return
    }
    dropKept(id)
    written.push(id)
  }
  if (step && now && (settings || changedKeys(filled, now).length)) {
    try {
      wrote(await writeStepSettings(STEP_FORMS[step.kind ?? 'calibration'], now,
        { mode: 'edit', step: step.id, ...(filled ? { edited: changedKeys(filled, now) } : {}) }))
    } catch (e) {
      refuse(`the settings changed in the ${stepPanel(step.kind)} tab were `
        + `not written to ${step.id}: ${errorMessage(e)}`)
      return
    }
    noteWritten(step)
    noticesStep.value = step.id
  }
  if (notices.length) run = { ...run, notices }
  wf.run(run)
}

/** A left panel's Run with a step open (RunSplitButton): `which` with the panel's settings
 * written to the step first; the panel's cores (if it names any) are the run's. */
function runOpenStep(settings, which) {
  onRunWorkflow({ ...which, numCores: settings?.num_cores || undefined }, settings)
}

// The protocol editor on a workflow step's own obs_data ({stepId, document, preselect,
// variables}); it waits while its variables are null.
const stepEditor = ref(null)

/**
 * Edit a step's obs_data (as the workflow names it, with the target's names) in the
 * protocol editor, with `preselect` parameters given lanes to fill in.
 */
async function onEditStepInput({ stepId, preselect = [] }) {
  try {
    const { content } = await getWorkflowStepInput(stepId, 'obs_data')
    const editor = { stepId, document: content ? JSON.parse(content) : null, preselect, variables: null }
    stepEditor.value = editor
    workflowOpen.value = true
    loadStepVariables(editor)
  } catch (e) {
    sim.setError(errorMessage(e))
  }
}

/**
 * Offer the step's own model's variables once they are known (its model may still have to
 * be built). A step whose model cannot be built yet offers the names its document uses.
 */
async function loadStepVariables(editor) {
  // the editor works without them
  const variables = await getWorkflowStepVariables(editor.stepId).catch(() => ({}))
  if (stepEditor.value?.stepId === editor.stepId) stepEditor.value = { ...stepEditor.value, variables }
}

/** Saving writes the step's obs_data and CA re-plans ... */
async function saveStepObsData(document) {
  const { stepId } = stepEditor.value
  return { ...(await wf.saveStepInput(stepId, 'obs_data', document)), stepId }
}

/**
 * ... then, once the editor has closed, the step's tab opens on it: a parameter still
 * unset opens the editor again rather than being closed with this one.
 */
function onStepObsSaved({ stepId }) {
  setTimeout(() => onOpenStepTab(stepId))
}

/** A file the user picked becomes a step's own obs_data or params_for_id. The step's tab, when
 * it is the open study, is opened again on it, so its editors and runs use the picked file. */
async function onPickStepInput({ stepId, role, file }) {
  try {
    const text = await file.text()
    const saved = await wf.saveStepInput(stepId, role, role === 'obs_data' ? JSON.parse(text) : text)
    const step = workflowFileSteps.value.find((s) => s.id === stepId)
    if (step && (saved.open_in?.includes(model.modelId.value) || loadingStudy.value === stepId)) {
      await loadWorkflowStep(step)
    }
  } catch (e) {
    sim.setError(e instanceof SyntaxError ? `${file.name} is not JSON: ${e.message}` : errorMessage(e))
  }
}

// A step that stopped on parameters nothing gives a value -- on opening its tab or in a
// run -- opens its protocol with them selected.
watch(
  () => wf.unset.value,
  (unset) => {
    if (unset) onEditStepInput({ stepId: unset.step_id, preselect: unset.names })
  },
)

async function applyCaDir(dir) {
  try {
    applyConfigPayload(await setConfig(dir))
    // A different circulatory_autogen can have a different emulation schema, or
    // none at all — re-read it rather than leaving the startup answer up.
    await refreshEmulatorDefaults()
  } catch {
    /* leave previous value on error */
  }
}

/**
 * Go back to the libCUFLynx that ships in the app.
 *
 * The empty string is the backend's reset signal, not a no-op: `POST /api/config`
 * leaves the CA dir alone when the field is absent and clears it only when it is
 * explicitly '' — so this must send it rather than omit it. The setting is
 * persisted and re-applied at every launch, which is what made it a one-way door
 * without this.
 *
 * Takes effect fully on the next launch: Python caches the CA modules after the
 * first simulation, so an already-running engine keeps the modules it imported.
 */
async function resetCaDir() {
  await applyCaDir('')
}

// Set when the user changes the backend solver selection, so closing Settings
// regenerates + re-runs the model for the new backend (see the settingsOpen watch).
const solverConfigDirty = ref(false)

// Persist the current backend-solver selection and re-read the payload (so
// ad_available + any re-gated options refresh).
async function applyBackendSolver() {
  try {
    applyConfigPayload(
      await setConfig({
        generatedModelFormat: generatedModelFormat.value,
        solver: solver.value,
        solverInfo: solverInfo.value,
      }),
    )
    solverConfigDirty.value = true
  } catch {
    /* leave previous value on error */
  }
}

// Re-read the server's config. An imported study can carry its own solver
// settings (a user_inputs yaml), which the server adopts; without this the
// Settings dialog kept showing -- and on its next change, POSTed back -- the old
// ones.
async function refreshConfig() {
  try {
    applyConfigPayload(await getConfig())
  } catch {
    /* keep what is shown; the next Settings open still works */
  }
}

// "Load from user_inputs.yaml" in Settings: the server adopts the file's solver,
// solver_info and dt exactly as if they were set here, and answers with the
// config to show plus what it adopted / could not.
const userInputsInput = ref(null)
const userInputsMessage = ref('')
const userInputsWarnings = ref([])
async function onUserInputsPicked(event) {
  const file = event?.target?.files?.[0]
  if (event?.target) event.target.value = ''
  if (!file) return
  userInputsMessage.value = ''
  userInputsWarnings.value = []
  try {
    const data = await uploadUserInputs(file, workingDir.value)
    applyConfigPayload(data)
    const adopted = data.solver_settings
    userInputsMessage.value = adopted
      ? `Loaded ${file.name}: ${adopted.solver}, dt = ${adopted.dt}`
      : `Loaded ${file.name}`
    userInputsWarnings.value = data.warnings ?? []
    // Same as a solver change in this dialog: closing it re-runs the model.
    solverConfigDirty.value = true
  } catch (e) {
    userInputsWarnings.value = [errorMessage(e)]
  }
}

const solverChoices = computed(() => solversForFormat(solverOpts.value, generatedModelFormat.value))
const solverInfoFields = computed(() =>
  solverFieldsForMethod(solverOpts.value, solver.value, solverInfo.value.method),
)

// The operations actually used by the current obs_data that aren't
// @differentiable — surfaced when casadi_python is selected so the user knows
// exactly which in-use operations block AD (the unused CA registry is ignored).
const nonDifferentiableOps = computed(() =>
  nonDifferentiableInUse(obs.obsData.value, solverOpts.value.differentiable_operations),
)

// AD is valid for casadi_python only, and only when every operation the loaded
// obs_data uses is @differentiable. With no obs_data there's nothing to block it.
const adAvailable = computed(
  () => generatedModelFormat.value === 'casadi_python' && nonDifferentiableOps.value.length === 0,
)

// Gradient sources (FD / AD / FSA) for the current model, from /api/config; the
// calibration panel's gradient menu is populated from this, not hardcoded.
const gradientSources = computed(() => solverOpts.value.gradient_sources ?? [])
// Local sensitivity implements its own gradients — its AD path is CasADi-specific
// — so it gets a list narrowed to what that path can actually do, rather than
// the calibration list, which legitimately includes backends (AADC) whose AD
// only calibration can use.
const localGradientSources = computed(
  () => solverOpts.value.local_gradient_sources ?? gradientSources.value,
)

// Some integrators can't produce their backend's analytic gradient — CasADi AD
// fails with the SUNDIALS adjoint integrators (cvodes/idas); Myokit FSA needs the
// CVODE integrator (CA #298). When the selected integrator is unsuitable, warn and
// name the suitable ones (the analytic source is already dropped from the menus).
const gradientIntegratorWarning = computed(() => {
  const method = solverInfo.value.method
  if (!method) return ''
  const fmt = generatedModelFormat.value
  if (fmt === 'casadi_python') {
    const ok = solverOpts.value.ad_suitable_methods?.[solver.value]
    if (ok && !ok.includes(method))
      return `Automatic differentiation (AD) is not available with the '${method}' integrator ` +
        `(it uses SUNDIALS adjoint sensitivity). For AD, choose one of: ${ok.join(', ')}.`
  } else if (fmt === 'cellml') {
    const ok = solverOpts.value.fsa_suitable_methods?.[solver.value]
    if (ok && !ok.includes(method))
      return `Forward sensitivity (FSA) is not available with the '${method}' integrator. ` +
        `For FSA, choose one of: ${ok.join(', ')}.`
  }
  return ''
})

// Changing the format picks that format's default solver + default solver_info,
// then persists. Changing the solver reseeds solver_info for the new solver. The
// model is (re)generated, cached and run when Settings is closed (see below),
// so the user sees the new backend's outputs immediately on exit.
function onFormatChange(fmt) {
  generatedModelFormat.value = fmt
  solver.value = defaultSolverFor(solverOpts.value, fmt)
  solverInfo.value = defaultSolverInfo(solverOpts.value, solver.value)
  applyBackendSolver()
}
function onSolverChange(s) {
  solver.value = s
  solverInfo.value = defaultSolverInfo(solverOpts.value, s)
  applyBackendSolver()
}

// --- free-form solver_info fields, edited as JSON ---------------------------
// CA types a solver_info field `json` when it is a free-form object it hands to
// the backend untouched — external_python's `user_config`, which is the *whole*
// of an external solver's configuration. There is no schema to build a form
// from, so it is text: the text being typed is kept separately from the parsed
// value, and only a parse writes back, so a half-typed `{"nx":` does not clear
// the setting that is currently in force.
const jsonDrafts = ref({})
const jsonFieldErrors = ref({})

function jsonFieldText(key) {
  if (key in jsonDrafts.value) return jsonDrafts.value[key]
  const v = solverInfo.value[key]
  return v == null ? '' : JSON.stringify(v)
}

function onJsonFieldInput(key, text) {
  jsonDrafts.value = { ...jsonDrafts.value, [key]: text }
  const trimmed = String(text ?? '').trim()
  if (!trimmed) {
    // Empty is a real choice: no user_config at all.
    jsonFieldErrors.value = { ...jsonFieldErrors.value, [key]: '' }
    solverInfo.value[key] = null
    applyBackendSolver()
    return
  }
  try {
    solverInfo.value[key] = JSON.parse(trimmed)
    jsonFieldErrors.value = { ...jsonFieldErrors.value, [key]: '' }
    applyBackendSolver()
  } catch {
    jsonFieldErrors.value = {
      ...jsonFieldErrors.value,
      [key]: 'Not valid JSON yet — the last value that parsed is still in force.',
    }
  }
}

// --- external python models own their backend -------------------------------
// An external python model *is* the solver: there is nothing to generate and no
// choice to make, so the format follows the loaded model rather than the user.
const EXTERNAL_PYTHON = 'external_python'
const isExternalPythonModel = computed(() => model.modelFormat.value === EXTERNAL_PYTHON)

// The formats offered in Settings. `external_python` cannot be generated from a
// CellML model — it only exists because the user dropped a .py — so it is hidden
// unless that is what is loaded, the same rule that keeps unavailable backends
// (OpenCOR, a missing AADC) out of the menu rather than in it and failing.
const formatChoices = computed(() => {
  const all = solverOpts.value.model_formats ?? ['cellml']
  const kept = all.filter((f) =>
    isExternalPythonModel.value ? f === EXTERNAL_PYTHON : f !== EXTERNAL_PYTHON,
  )
  // A backend that predates external python models doesn't list the format; the
  // selector still has to name what the loaded model runs as.
  if (!kept.length && isExternalPythonModel.value) return [EXTERNAL_PYTHON]
  return kept
})

// Bind the backend to whatever model was just loaded: a .py forces
// external_python, and any other model has to leave it, since external_python
// has no model to run once the .py is gone.
function syncFormatToModel() {
  const wanted = isExternalPythonModel.value ? EXTERNAL_PYTHON : null
  if (wanted) {
    if (generatedModelFormat.value !== wanted) onFormatChange(wanted)
  } else if (generatedModelFormat.value === EXTERNAL_PYTHON) {
    onFormatChange(formatChoices.value[0] ?? 'cellml')
  }
}

// Settings popup (CA dir + backend solver + theme).
const settingsOpen = ref(false)

// Closing Settings after a backend-solver change (re)generates + caches the
// model and runs it, so the new backend's outputs show immediately — and any
// later sensitivity/calibration run reuses the cached build instead of
// regenerating. scheduleRun no-ops without a loaded model.
watch(settingsOpen, (open) => {
  if (!open && solverConfigDirty.value) {
    solverConfigDirty.value = false
    scheduleRun()
    refreshWarmupWarning()
  }
})

// The open workflow tab's warm-up warning again, for a Max step changed in Settings.
async function refreshWarmupWarning() {
  const modelId = model.modelId.value
  if (!openTab || !modelId) return
  try {
    const text = await getWarmupWarning(modelId)
    if (model.modelId.value === modelId) warmupWarning.value = text ? { modelId, text } : null
  } catch {
    /* keep what is shown */
  }
}

// Colour scheme: toggles the `.cellml-dark` class PrimeVue keys off. Persisted.
const themeOptions = [
  { label: 'Dark', value: 'dark' },
  { label: 'Light', value: 'light' },
]
const theme = ref(localStorage.getItem('cuflynx-theme') || 'dark')
watch(
  theme,
  (t) => {
    document.documentElement.classList.toggle('cellml-dark', t === 'dark')
    localStorage.setItem('cuflynx-theme', t)
  },
  { immediate: true },
)

// Browser notification when a long run (calibration / sensitivity / UQ) finishes
// (#105). Opt-in and default OFF per the issue discussion — it only pays off for
// runs long enough that the user walks away. Client-side preference, so it lives
// in localStorage like the theme rather than in the backend settings store
// (whose PERSISTED_KEYS are machine-level: ca_dir, python_path, …).
const notifyOnFinish = ref(localStorage.getItem('cuflynx-notify-on-finish') === '1')
// Non-empty when the toggle is on but can't actually deliver, so the Settings row
// says why instead of leaving a switch that silently does nothing.
const notifyWarning = ref('')
watch(notifyOnFinish, async (on) => {
  localStorage.setItem('cuflynx-notify-on-finish', on ? '1' : '0')
  notifyWarning.value = ''
  if (!on) return
  // Browsers only honour a permission request from a user gesture — this switch is it.
  const perm = await requestNotificationPermission()
  if (perm === 'unsupported') notifyWarning.value = 'This browser does not support notifications.'
  else if (perm !== 'granted')
    notifyWarning.value = 'Notifications are blocked — allow them for this site in your browser settings.'
})
useRunNotifications(
  [
    { kind: 'calibration', state: calib.state, detail: () => ({ cost: calib.cost.value }) },
    { kind: 'sensitivity', state: sa.state },
    { kind: 'uq', state: uq.state },
  ],
  notifyOnFinish,
)

// Left column tab: 'params' | 'emulator' | 'ia' | 'sensitivity' | 'calibration' | 'uq'. The
// column has two tabs, Parameters and the Step tab showing one of the others' panels.
const leftTab = ref('params')
watch(() => {
  const sent = wf.runTarget(tabRun.value.kind)
  return [sent.mode === 'from_step' ? sent.step : null, tabRun.value.flavour, model.modelId.value,
    obs.obsData.value, loadedParamsRaw.value, wf.described.value]
}, async ([step, flavour, modelId], before) => {
  if (step !== before?.[0] || flavour !== before?.[1]) nextStep.value = null
  const asked = {}
  nextAsked = asked
  if (!step || !modelId) return
  const found = await getWorkflowNextStep(step, flavour, modelId).catch(() => null)
  if (asked === nextAsked) nextStep.value = found
})
// The Step tab's panels, in its menu's order
const ANALYSIS_TABS = ['emulator', 'ia', 'sensitivity', 'calibration', 'uq']
// The analysis the tab's menu shows outside the Workflow view: the last one open
const analysisKind = ref('calibration')
watch(leftTab, (tab) => { if (tab !== 'params') analysisKind.value = tab })
const analysisRunning = computed(() => ({
  emulator: emu.running.value,
  ia: reduction.running.value || iaJob.running.value,
  sensitivity: sa.running.value,
  calibration: calib.running.value,
  uq: uq.running.value,
}))
const runningAnalyses = computed(() =>
  ANALYSIS_TABS.filter((t) => analysisRunning.value[t]).map((t) => WORKFLOW_TAB_NAMES[t]))

// Every calibration, sensitivity and UQ run is a step of the working dir's study workflow,
// which the server opens in the Workflow tab: re-read it when a run ends and when the tab
// is opened, so the tab shows each run as a step and the provenance drawn after it.
watch(
  () => [calib.state.value, sa.state.value, uq.state.value, emu.state.value,
    iaJob.state.value, reduction.state.value],
  (now, before) => {
    if (anyRunEnded(now, before)) wf.refresh()
  },
)

// A run that was to add a step or start a workflow has started: it is made once, and the
// panel's next run changes it (a run the server refused leaves the choice as it was).
for (const [job, kind] of [[calib, 'calibration'], [sa, 'sensitivity'], [uq, 'uq'],
  [emu, 'emulation'], [iaJob, 'identifiability'], [reduction, 'reduction']]) {
  watch(
    () => job.state.value,
    (state) => {
      if (state === 'running') wf.ranTarget(kind)
    },
  )
}

// The Workflow view's level in the centre column: null (the plain study, with no workflow
// loaded), 'chart' (the whole chart and its run controls, no plots tabs) or 'step' (inside
// one step, `workflowStep`: the bar's breadcrumb, the mini map, and its Output plots,
// Progress and Analysis tabs, which then stay inside the step). While a workflow is loaded
// the column is in it, at the chart or a step: the bar's Step view goes from the chart to a
// step (or, with no steps, to the plain study).
const workflowLevel = ref(null)
const workflowStep = ref(null)
// The part open of each shared fit step, by its id.
const workflowParts = ref({})
/**
 * A shared fit step's part ids, in file order; none for any other step.
 *
 * @param {Object} step - A step as the workflow file has it.
 * @returns {string[]} Its parts' ids.
 */
function sharedFitParts(step) {
  return step?.kind === 'shared_fit' ? (step.parts ?? []).map((p) => p.id).filter(Boolean) : []
}
// The open step's shared fit parts, for the bar's chips.
const workflowStepParts = computed(() =>
  sharedFitParts(workflowFileSteps.value.find((s) => s.id === workflowStep.value)))
/**
 * Open another part of the open shared fit step.
 *
 * @param {string} part - One of the step's parts' ids.
 * @returns {Promise<void>}
 */
async function onOpenWorkflowPart(part) {
  const step = workflowFileSteps.value.find((s) => s.id === workflowStep.value)
  if (!step) return
  workflowParts.value = { ...workflowParts.value, [step.id]: part }
  wf.error.value = ''
  await loadWorkflowStep(step)
}
// The step whose details the chart shows (the bar's Details, inside a step), or null.
const workflowInspect = ref(null)
// Whether the Workflow view is open, at either level: opening it goes to the chart. It is
// closed only with no workflow loaded.
const workflowOpen = computed({
  get: () => workflowLevel.value !== null,
  set: (open) => {
    if (open) workflowLevel.value = workflowLevel.value ?? 'chart'
    else if (!wf.loaded.value) workflowLevel.value = null
  },
})
// A workflow closed (or gone): back to the study. A workflow loaded does not open the view
// by itself: a tab's run makes and reloads the study workflow, and someone working from
// the tabs need never see it (Finbar teaches from them). The view opens when asked: the
// Workflow bar, opening a workflow or its run directory, a study that carries one.
watch(() => wf.loaded.value, (loaded, before) => {
  if (!loaded && before) workflowLevel.value = null
}, { immediate: true })
// The panel each draft box's choice opened (onWorkflowDraftAction), by the draft's id
const draftPanels = ref({})
// The box last clicked in the workflow, until another step is the one a panel Run makes
const pickedStep = ref(null)
watch(() => wf.target.value, (t) => { if (t?.step !== pickedStep.value) pickedStep.value = null })
watch(workflowOpen, (open) => { if (!open) pickedStep.value = null })
/**
 * A box clicked in the workflow is the Step tab's step. One of a kind a panel makes is
 * selected, as its Change its settings does: its panel holds its settings, and its Run
 * changes it.
 */
async function onPickWorkflowStep(stepId) {
  const step = workflowFileSteps.value.find((s) => s.id === stepId)
  if (step && stepPanel(step.kind) && wf.target.value?.step !== stepId) await editWorkflowStep(step)
  pickedStep.value = stepId
}
/**
 * The Step tab in the Workflow view, which has no menu: the step selected in the workflow
 * (a box clicked, the one a panel Run changes, or the draft box it makes),
 * `{panel, name, kind}`. `panel` is null with no step selected, or for a kind no panel
 * makes (a sweep, a figure).
 */
const stepTab = computed(() => {
  const t = wf.target.value
  const id = pickedStep.value ?? (t?.mode === 'edit' ? t.step : null)
  if (id) {
    const step = workflowFileSteps.value.find((s) => s.id === id)
    if (step) {
      const kind = step.kind ?? 'calibration'
      const panel = stepPanel(kind)
      const words = kind.replaceAll('_', ' ')
      return { panel, kind, name: panel ? WORKFLOW_TAB_NAMES[panel] : words[0].toUpperCase() + words.slice(1) }
    }
  }
  if (t?.mode === 'new_step') {
    const panel = t.kind ? stepPanel(t.kind) : (draftPanels.value[t.draft] ?? null)
    if (panel) return { panel, kind: PANEL_KINDS[panel], name: WORKFLOW_TAB_NAMES[panel] }
  }
  return { panel: null, kind: null, name: 'Step' }
})
// In the Workflow view with no step (of a panel's kind) selected the tab shows no panel
const analysisEmpty = computed(() => workflowOpen.value && !stepTab.value.panel)
// a step selected in the view brings its panel to the front of the Step tab
watch(() => workflowOpen.value && stepTab.value.panel, (panel) => {
  if (panel && leftTab.value !== 'params') leftTab.value = panel
})
/** The Step tab clicked: the selected step's panel in the Workflow view, else the menu's. */
function openAnalysisTab() {
  if (leftTab.value !== 'params') return
  leftTab.value = (workflowOpen.value && stepTab.value.panel) || analysisKind.value
}

/**
 * The bar's Step view, at the chart: the step view of the box last clicked, else the step last
 * open, else the one being edited, else the first. With no workflow, or one with no steps, the
 * plain study.
 */
async function onStepView() {
  const ids = workflowFileSteps.value.map((s) => s.id)
  const t = wf.target.value
  const id = [pickedStep.value, workflowStep.value, t?.mode === 'edit' ? t.step : null, ids[0]]
    .find((i) => i && ids.includes(i))
  if (wf.loaded.value && id) await onOpenWorkflowStep(id)
  else workflowLevel.value = null
}
/**
 * Into a step (a double-click in the workflow, a box's view button with its `tab`, a dot of the
 * mini map): it opens as the study, once, marked "Editing" with its panel holding its
 * settings, so the panel shows and a panel Run changes the step that is open
 * (editWorkflowStep); one that has run shows its saved results with no live run
 * (loadWorkflowStep).
 */
async function onOpenWorkflowStep(stepId, tab = null) {
  // a box's view button: that tab of the step (its Output plots, Progress or Analysis)
  if (tab) centerTab.value = tab
  // the step already open: nothing to load again
  if (workflowLevel.value === 'step' && workflowStep.value === stepId) return
  workflowInspect.value = null
  workflowStep.value = stepId
  workflowLevel.value = 'step'
  const step = workflowFileSteps.value.find((s) => s.id === stepId)
  if (step) await editWorkflowStep(step)
}
/** The bar's Details, inside a step: back to the chart, with the step's details open. */
function onWorkflowStepDetails() {
  workflowInspect.value = workflowStep.value
  workflowLevel.value = 'chart'
}
// a step gone (deleted, another workflow opened): back to the chart
watch(workflowFileSteps, (steps) => {
  if (workflowLevel.value === 'step' && !steps.some((st) => st.id === workflowStep.value)) {
    workflowLevel.value = 'chart'
  }
})
watch(workflowOpen, async (open) => {
  if (open) {
    await wf.refresh()
    await wf.listIn(workingDir.value.trim(), { reopen: true })
  }
})
// A run of a new step or workflow, a delete or another workflow opened: list them again.
watch(
  () => [wf.described.value?.path, wf.described.value?.workflow?.steps?.length],
  () => {
    if (workflowOpen.value) wf.listIn(workingDir.value.trim())
  },
)

// Emulator (CA #333). `emuDefaults` is CA's emulation settings schema;
// `emuSettings` mirrors the panel's live values so a run can carry them.
const emuDefaults = ref({})
const emuSettings = ref({})
// The emulator's predicted features at the current slider values, keyed by CA's
// own feature label. Null when no emulator is in use — which is what makes the
// third reference line appear and disappear with the tick box.
const emulatorFeatureMap = ref(null)
// The emulator's features are drawn while either switch is on: Use emulator (the analyses use it) or
// Emulator only (#361, the sliders use it instead of the model).
const emulatorOverlay = computed(() => emu.useEmulator.value || emu.emulatorOnly.value)
// What those predicted features cost, from the same request and scored by the
// same CA path the displayed cost is (#333). With the tick box on, this is the
// cost a calibration actually minimises, so the gap between it and the solver's
// is the surrogate's error — which is the question "why doesn't the calibration
// cost match the panel?" turns out to be.
const emulatorCost = ref(null)
// The parameters each figure was measured at, serialised. Two costs are only
// comparable at one point, and the prediction and the run are separate requests:
// mid-drag one can land before the other, and a number from the previous slider
// position beside one from the current is exactly the confusion this feature
// exists to remove. Unequal keys mean the em cost simply is not shown yet.
const emulatorCostAt = ref('')
// Why the em cost is missing, when it is. Rendered beside the cost line so the
// absence is diagnosable rather than silent.
const emulatorCostWhy = ref('')
const lastRunAt = ref('')
// Which prediction request is the current one. `refreshEmulatorFeatures` is async and
// unguarded: two overlapping calls could land in either order, and the *earlier* one
// landing last wrote its own (older) signature into `emulatorCostAt`. That never matched
// `lastRunAt` again, so the em cost vanished until something triggered another refresh --
// the "about one run in ten it does not come back" case. Only the newest request may write.
let emulatorRequestSeq = 0
function paramSignature() {
  return JSON.stringify(sliders.analysisDict.value)
}
// The right-hand import column is resizable via a draggable vertical divider:
// drag it left/right to resize, drag it fully to the right edge to hide the column
// (giving the plots/analysis more room). When hidden, a tab sits on the right edge
// and can be dragged back out (or double-clicked to restore the default width). The
// chosen width persists across reloads.
const RHS_DEFAULT_WIDTH = 300
const RHS_MIN_WIDTH = 200 // narrowest expanded width
const RHS_MAX_WIDTH = 640
const RHS_SNAP_WIDTH = 120 // dragged narrower than this -> collapse to 0
const rhsWidth = ref(Math.max(0, Number(localStorage.getItem('cuflynx-rhs-width') ?? RHS_DEFAULT_WIDTH)))
const rhsCollapsed = computed(() => rhsWidth.value <= 0)
const rhsDragging = ref(false)
watch(rhsWidth, (w) => localStorage.setItem('cuflynx-rhs-width', String(w)))

function _rhsWidthFromEvent(e) {
  // Distance from the pointer to the right edge of the viewport = the column width.
  const w = window.innerWidth - e.clientX
  if (w < RHS_SNAP_WIDTH) return 0 // snap closed
  return Math.min(Math.max(w, RHS_MIN_WIDTH), RHS_MAX_WIDTH)
}
function onRhsDrag(e) {
  rhsWidth.value = _rhsWidthFromEvent(e)
}
function endRhsDrag() {
  rhsDragging.value = false
  window.removeEventListener('mousemove', onRhsDrag)
  window.removeEventListener('mouseup', endRhsDrag)
  document.body.style.userSelect = ''
  document.body.style.cursor = ''
}
function startRhsDrag(e) {
  e.preventDefault()
  rhsDragging.value = true
  window.addEventListener('mousemove', onRhsDrag)
  window.addEventListener('mouseup', endRhsDrag)
  document.body.style.userSelect = 'none'
  document.body.style.cursor = 'col-resize'
}
// ---------------------------------------------------------------------------
// A study can be dropped anywhere on the page
//
// An archive *is* the study -- model, observations and parameters at once -- so
// there is no box it belongs to more than another, and requiring the user to
// find the CellML one is a rule they have to learn for no reason. Every other
// kind of file still goes to its own box, because for those the box is the only
// thing that says what the file is *for*: the same .json can be an obs_data or a
// params_for_id.
//
// Without a window-level handler the browser handles the drop itself and
// navigates away from the app, which looks exactly like nothing happening.
const fileImport = ref(null)
const draggingFile = ref(false)
const dropHint = ref('')
let dragDepth = 0

function dropHasFiles(event) {
  const types = event?.dataTransfer?.types
  return !!types && Array.from(types).includes('Files')
}

function onWindowDragEnter(event) {
  if (!dropHasFiles(event)) return
  dragDepth += 1
  draggingFile.value = true
}

function onWindowDragLeave(event) {
  if (!dropHasFiles(event)) return
  // dragenter/dragleave fire for every element crossed, so a counter is what
  // distinguishes "left the window" from "moved onto a child".
  dragDepth = Math.max(0, dragDepth - 1)
  if (dragDepth === 0) draggingFile.value = false
}

function onWindowDragOver(event) {
  if (!dropHasFiles(event)) return
  // Both required: without preventDefault the drop event never fires, and the
  // browser opens the file in place of the app.
  event.preventDefault()
}

async function onWindowDrop(event) {
  if (!dropHasFiles(event)) return
  dragDepth = 0
  draggingFile.value = false
  // A box already took it -- including a file the box rejected, which is its
  // business to report and not ours to second-guess. Read from an explicit mark
  // rather than `defaultPrevented`: anything on the way up may set that, and it
  // cannot say *who* handled the drop.
  if (event.cuflynxHandledByBox) return
  event.preventDefault()

  const files = Array.from(event.dataTransfer?.files || [])
  const importer = fileImport.value
  // The ref can be empty or half-built -- a drop landing during teardown, or
  // before the child has mounted -- and a page-wide listener is exactly the
  // place that shows up.
  if (!files.length || typeof importer?.isOmexName !== 'function') return
  if (files.some((f) => importer.isOmexName(f.name))) {
    dropHint.value = ''
    await importer.handleOmex(files)
    return
  }
  if (files.some((f) => importer.isZipName?.(f.name))) {
    dropHint.value = ''
    await importer.handleWorkingDirZip(files)
    return
  }
  if (files.some((f) => importer.isStudyManifestName?.(f.name))) {
    dropHint.value = ''
    await importer.handleStudyManifest(files)
    return
  }
  // Deliberately not guessed at. A .cellml could be the model or a sister file,
  // and a .json could be either of the two studies files -- the box is what says
  // which, so the honest answer is to name the box rather than pick one.
  dropHint.value =
    `Only a .omex study, a .zip of a working dir or a *_cuflynx_study.json can be ` +
    `dropped anywhere on the page. Drop ` +
    `${files.length > 1 ? 'these files' : `"${files[0].name}"`} on the model, ` +
    `obs_data or params box to say which it is.`
}

onMounted(() => {
  window.addEventListener('dragenter', onWindowDragEnter)
  window.addEventListener('dragleave', onWindowDragLeave)
  window.addEventListener('dragover', onWindowDragOver)
  window.addEventListener('drop', onWindowDrop)
})

onBeforeUnmount(() => {
  clearTimeout(timer)
  clearTimeout(followTimer)
  window.removeEventListener('dragenter', onWindowDragEnter)
  window.removeEventListener('dragleave', onWindowDragLeave)
  window.removeEventListener('dragover', onWindowDragOver)
  window.removeEventListener('drop', onWindowDrop)
})

function restoreRhs() {
  rhsWidth.value = RHS_DEFAULT_WIDTH
}

// The left column (params / sensitivity / calibration / uq) is resizable the same
// way: a draggable divider on its right edge; drag fully left to hide it, drag the
// tab (or double-click) to bring it back. Width persists across reloads.
const LHS_DEFAULT_WIDTH = 320
const LHS_MIN_WIDTH = 240
const LHS_MAX_WIDTH = 680
const LHS_SNAP_WIDTH = 130 // dragged narrower than this -> collapse to 0
const lhsWidth = ref(Math.max(0, Number(localStorage.getItem('cuflynx-lhs-width') ?? LHS_DEFAULT_WIDTH)))
const lhsCollapsed = computed(() => lhsWidth.value <= 0)
const lhsDragging = ref(false)
watch(lhsWidth, (w) => localStorage.setItem('cuflynx-lhs-width', String(w)))

function _lhsWidthFromEvent(e) {
  // The left column is flush to the left edge, so its width is the pointer's x.
  const w = e.clientX
  if (w < LHS_SNAP_WIDTH) return 0
  return Math.min(Math.max(w, LHS_MIN_WIDTH), LHS_MAX_WIDTH)
}
function onLhsDrag(e) {
  lhsWidth.value = _lhsWidthFromEvent(e)
}
function endLhsDrag() {
  lhsDragging.value = false
  window.removeEventListener('mousemove', onLhsDrag)
  window.removeEventListener('mouseup', endLhsDrag)
  document.body.style.userSelect = ''
  document.body.style.cursor = ''
}
function startLhsDrag(e) {
  e.preventDefault()
  lhsDragging.value = true
  window.addEventListener('mousemove', onLhsDrag)
  window.addEventListener('mouseup', endLhsDrag)
  document.body.style.userSelect = 'none'
  document.body.style.cursor = 'col-resize'
}
function restoreLhs() {
  lhsWidth.value = LHS_DEFAULT_WIDTH
}

// Center column tab: 'plots' | 'progress' | 'analysis'
const centerTab = ref('plots')

/* ------------------------------------------------------------------ *
 * Guided tour
 * ------------------------------------------------------------------ */

// TourOverlay only ever *reads* the app: it waits for the user to click the
// real control, so a wrong click can never strand them, and nothing here can
// be driven from a step definition.
const tourOpen = ref(false)
const tourStep = ref(0)
// Only "have they met it", so the button stops asking. Same `cuflynx-` key
// convention as the theme, and read the same way (no try/catch, because
// nothing else here guards localStorage either).
const tourSeen = ref(localStorage.getItem('cuflynx-tour-seen') === '1')

// A stable plain object of *getters*, not a computed and not watchers: the
// overlay reads it on a 200 ms tick, and a reactive wrapper would turn every
// tick into a dependency and a re-render.
//
// What is deliberately NOT here: whether the obs_data / params_for_id /
// custom-funcs dialogs are open. Those are local refs inside FileImport and
// EditObsDataDialog with no exposed method, and lifting them into App.vue to
// serve a tour would invert the ownership this codebase has settled on — for a
// 200 ms-granularity signal the DOM already carries. Those steps read the DOM
// instead (`gone('[data-testid="edit-obs"]')`).
const tourCtx = {
  hasModel: () => model.hasModel.value,
  settingsOpen: () => settingsOpen.value,
  leftTab: () => leftTab.value,
  centerTab: () => centerTab.value,
  hasObsData: () => obs.hasObsData.value,
  hasEmulator: () => emu.trained.value,
  // The one writer, for the "close Settings to carry on" step's Next button
  // (TourOverlay's `onNext`). Setting the ref is exactly what closing the
  // dialog does -- the regenerate-and-re-run is driven by the `settingsOpen`
  // watch, not by the close handler -- so this is the real close, not a
  // second path that skips half of it.
  closeSettings: () => {
    settingsOpen.value = false
  },
  // Closing a dialog whose open flag belongs to a child component (the
  // operation-funcs editor's lives in EditObsDataDialog). Rather than lifting
  // that flag into App just so a tour step can reach it, press the dialog's own
  // close button: the same element the user would click, running the same
  // handler, so there is no second close path to keep in step with the first.
  closeDialog: (selector) => {
    const dialog = document.querySelector(selector)
    if (!dialog) return
    // Several selectors because PrimeVue has spelled this differently across
    // versions; the header's own button is the last-resort match. If none hit,
    // nothing happens and the step's waitFor still ends it when the user
    // closes the dialog themselves.
    const close = dialog.querySelector(
      '[data-pc-name="pcclosebutton"], [data-pc-section="closebutton"],' +
        '.p-dialog-close-button, .p-dialog-header button',
    )
    if (close) close.click()
  },
}

function markTourSeen() {
  tourSeen.value = true
  localStorage.setItem('cuflynx-tour-seen', '1')
}
function startTour() {
  // Resumes where it was left. Skipping is usually "not now" rather than "never
  // again", and restarting at 1 then replayed the whole run -- and, with a model
  // already loaded, silently skipped forward past every step about getting one,
  // landing somewhere in the middle with no way back to what had just been read.
  //
  // Deliberately session state and not localStorage: a *reload* starts over,
  // because resuming at step 19 into an empty app describes controls that are no
  // longer there. `onTourClose` resets it when the run actually finished, so
  // pressing Tutorial again after the end starts from the beginning.
  tourOpen.value = true
  markTourSeen()
}
function onTourClose(reason) {
  tourOpen.value = false
  if (reason === 'finish') tourStep.value = 0
  markTourSeen()
}

// Individual-plot maximize (issue #115): the key of the output plot expanded to
// fill the middle window, or null for the normal grid. Toggled per plot.
const maximizedPlot = ref(null)
function toggleMaximizePlot(key) {
  maximizedPlot.value = maximizedPlot.value === key ? null : key
}
// Self-correcting: if the maximized plot disappears (removed, or the sim
// regenerates cells) fall back to the normal grid instead of showing nothing.
// (Getter is lazy, so referencing plotGroups declared later is safe.)
const effectiveMaximized = computed(() =>
  maximizedPlot.value &&
  plotGroups.value.some((g) => g.cells.some((c) => c.key === maximizedPlot.value))
    ? maximizedPlot.value
    : null,
)

// User-added output plots. Each plot is scoped to one experiment group via
// `groupKey` (e.g. 'exp0', 'data-only', 'single') so the "+ Add plot" button at
// the bottom of an experiment creates a plot for that experiment's run only.
// { id, groupKey, expIdx, qname, xqname, label }
// `xqname` (issue #124) is the variable on the x axis; null/absent means time,
// which is the plain time-series plot.
const extraPlots = ref([])
let nextPlotId = 1

// Model variables that can be plotted as time series (states + algebraic);
// params are constants set via sliders, so they're excluded.
const plottableVariables = computed(() => {
  const v = model.variables.value
  return [...(v.odes ?? []), ...(v.algebraic ?? [])]
})

// CellML units per variable (qname -> units identifier), used to label plot
// axes (#125). The x-axis unit is the model's time variable's unit.
const modelUnits = computed(() => model.variables.value.units ?? {})
// The unit the model declares for its time variable, when it declares one. A
// Myokit .mmt with a bare `time = 0 bind time` declares none, and a CellML
// converted from it reports `dimensionless` — so this is often empty (#27).
// Issue #159: the cost of whatever the sliders currently say, computed by the
// backend from the run it already did. null when it cannot be known -- no
// obs_data, no CA -- which must not read as a perfect fit of zero.
const currentCost = computed(() => sim.cost.value ?? null)
// The same parameters as seen by the emulator (#333). Shown only with the tick
// box on -- with the emulator off there is nothing the calibration would have
// minimised instead -- and only while both figures are of the same point.
const emCostWhy = computed(() => {
  if (!emulatorOverlay.value) return ''
  if (emCost.value !== null) return ''
  return emulatorCostWhy.value
})
const emCostStaleTitle =
  'this em cost is of the previous parameters and is being recomputed — it is shown ' +
  'rather than blanked so the figure does not flicker on every run'
// The em cost we have, whether or not it is of the parameters currently on screen.
// Withholding it entirely -- which is what this did -- meant every re-run blanked the
// figure and then brought it back a moment later, a flicker on a number that had not
// actually become unknown. It is shown, and marked, instead.
const emCost = computed(() => {
  if (!emulatorOverlay.value) return null
  return emulatorCost.value ?? null
})
// True while the figure describes an earlier set of parameters than the run beside it.
// The original reason for withholding stands -- two costs of two different parameter sets
// are not a comparison -- but "not current" is a thing to say about a number, not a reason
// to remove it. Mid-drag it reads as trailing; on a re-run it reads as recomputing.
const emCostStale = computed(
  () => emCost.value !== null && emulatorCostAt.value !== lastRunAt.value,
)
// Whether the last calibration was run on the emulator. The cost it reports is
// then an *em cost*, which is the whole reason it can disagree with the number
// above the plots -- so the tooltip that explains the gap says so.
const lastCalibrationUsedEmulator = ref(false)
const emCostTitle = computed(() => {
  const base =
    'cost is the solver\'s, em cost the emulator\'s — same parameters, same cost function, ' +
    'different features. With "use the emulator" ticked a calibration minimises the em cost, ' +
    'so a gap between the two is the surrogate\'s error rather than a bug.'
  return lastCalibrationUsedEmulator.value
    ? `${base} The last calibration ran on the emulator, so its reported best cost is an em cost.`
    : base
})
// A snapshot to compare against. The comparison is the point -- a cost alone
// says little, a cost next to the one you started from says whether you are
// winning.
const compareCosts = ref(false)

// A cost spans orders of magnitude between models, so a fixed number of decimal
// places is either noise or nothing. Significant figures read the same either way.
function formatCost(value) {
  if (value == null || !Number.isFinite(value)) return '—'
  const abs = Math.abs(value)
  if (abs !== 0 && (abs < 1e-3 || abs >= 1e5)) return value.toExponential(3)
  return value.toPrecision(4).replace(/\.?0+$/, '')
}

// How many observables actually contributed. An unscored one -- an operand the
// run did not record, an operation that returns a series -- is not a zero, and
// saying "6 of 8" is the difference between a cost and a misleading one.
function scoredCount(cost) {
  return (cost?.items ?? []).filter((i) => i.cost != null).length
}

// The observables the cost is a mean over: weight-0 items are switched off, and
// counting them here would read as a failure to score rather than a choice
// (#181). Falls back to the item count for a payload from an older backend.
function weightedCount(cost) {
  return cost?.n_weighted ?? (cost?.items ?? []).length
}

// "1 of 2 observables", or both coverages where the emulator's cost is shown
// beside the model's: each figure is a mean over the observables it could
// score, and they need not be the same ones -- so the note has to say which
// count belongs to which number rather than appearing to describe both (#333).
const costNote = computed(() => {
  const cost = currentCost.value
  if (!cost) return ''
  const model = `${scoredCount(cost)} of ${weightedCount(cost)} observables`
  const em = emCost.value
  if (!em) return model
  return `cost: ${model}, em cost: ${scoredCount(em)} of ${weightedCount(em)}`
})

// The calibration's own error vectors, offered as the baseline once a run has
// produced them, so "current vs best fit" needs no extra simulation. Reads the
// composable's refs rather than a result object -- that is the shape the
// Analysis panel is already given.
const bestFitBaseline = computed(() => {
  const labels = calib.errorLabels.value ?? []
  const percent = calib.percentError.value
  if (!percent?.length) return null
  const history = calib.costHistory.value ?? []
  const last = history[history.length - 1]
  return {
    label: 'calibration best fit',
    // CA's best cost. A run stopped early has none: the best of its last generation.
    // (The history can end before the best point, so it is only the fallback.)
    cost: calib.cost.value ?? (Array.isArray(last) ? last[0] : null),
    items: labels.map((label, i) => ({
      label,
      percent_error: percent[i] ?? null,
      std_error: calib.stdError.value?.[i] ?? null,
    })),
  }
})

// The baseline the Analysis tab compares against: the best fit, once a
// calibration has produced one.
const activeBaseline = computed(() => bestFitBaseline.value)

// ---------------------------------------------------------------------------
// Cost sensitivities (#188)
// ---------------------------------------------------------------------------
// The cost says the parameters are worth 36.8; this says which of them the 36.8
// is about. Off by default and remembered, because it is not free: 2M+1
// simulations for M parameters, every time the parameters settle. A user who
// never asks for it pays nothing, which is the only way this can sit on the
// panel a slider drag redraws.
const costSensOn = ref(localStorage.getItem('cuflynx-cost-sensitivity') === '1')
const costSens = ref(null)
// 'ready' | 'running' | 'error'; staleness is derived, not stored.
const costSensStatus = ref('ready')
const costSensError = ref('')
// The parameters the shown numbers were measured at, serialised for comparison.
const costSensAt = ref('')
let costSensTimer = null
let costSensAbort = null
// Discards a reply whose request has been superseded: the run that answers last
// is not necessarily the run that was asked for last.
let costSensToken = 0

// A gradient of the displayed cost is a run like any other -- 2M+1 of them --
// so it needs the same window the run needs (`canRun`), not merely an obs_data.
const costSensAvailable = computed(
  () => canRun.value && sliders.count.value > 0,
)
const costSensState = computed(() => {
  if (costSensStatus.value !== 'ready') return costSensStatus.value
  if (!costSens.value) return 'ready'
  return costSensAt.value === paramKey() ? 'ready' : 'stale'
})

function paramKey() {
  return JSON.stringify(sliders.paramDict.value)
}

/** The slider ranges, which matter only where a parameter sits at exactly 0.
 *  Free sliders only: a modifier's bounds are θ's and travel in the modifiers
 *  block, not here. */
function costSensBounds() {
  const out = {}
  for (const [qname, s] of Object.entries(sliders.sliders)) {
    if (s.kind !== 'modifier') out[qname] = [s.min, s.max]
  }
  return out
}

/** The parameters the cost-sensitivity bars difference individually: free
 *  sliders. Modifier sliders are differenced in θ via the modifiers block. */
function costSensParamNames() {
  return sliders.order.value.filter((q) => sliders.sliders[q]?.kind !== 'modifier')
}

/**
 * The outputs a live run asks for, in one place: the sensitivity runs must
 * request exactly these or they would score a different set of observables, and
 * the gradient would belong to a number other than the one on the panel.
 */
function liveOutputs() {
  return [
    ...new Set([
      ...obs.plotVariables.value.map((v) => v.qname),
      ...extraOutputNames.value,
      ...nullInputs(obs.obsData.value?.protocol_info),
    ]),
  ]
}

/**
 * Re-measure once the parameters have settled — never during the drag itself.
 *
 * Dragging is a pixel-rate event, and even one solve per frame would queue work
 * behind the plot the user is watching (and far more than one where the gradient
 * has to be differenced). So the plot run is debounced as before and this waits
 * again after it, with any in-flight computation aborted the moment a new drag
 * starts. Between the two the last measured ranking stays on screen, dimmed and
 * labelled stale — briefly, since this runs after every completed live run.
 */
function scheduleCostSensitivity() {
  clearTimeout(costSensTimer)
  if (!costSensOn.value || !model.hasModel.value || !costSensAvailable.value) return
  costSensTimer = setTimeout(runCostSensitivity, 600)
}

function cancelCostSensitivity() {
  clearTimeout(costSensTimer)
  costSensToken += 1
  costSensAbort?.abort()
  costSensAbort = null
  if (costSensStatus.value === 'running') costSensStatus.value = 'ready'
}

async function runCostSensitivity() {
  if (!costSensOn.value || !model.hasModel.value || !costSensAvailable.value) return
  const params = { ...sliders.paramDict.value }
  const key = paramKey()
  const token = ++costSensToken
  const controller = new AbortController()
  costSensAbort = controller
  costSensStatus.value = 'running'
  costSensError.value = ''
  try {
    // No sim_time/pre_time: the obs_data paths do not send them either, and a
    // different run length would be a different cost.
    const data = await costSensitivity(model.modelId.value, params, {
      paramNames: costSensParamNames(),
      bounds: costSensBounds(),
      modifiers: sliders.modifierSpecs.value,
      outputs: liveOutputs(),
      workingDir: workingDir.value.trim() || undefined,
      signal: controller.signal,
    })
    if (token !== costSensToken) return
    costSens.value = data
    costSensAt.value = key
    costSensStatus.value = 'ready'
  } catch (e) {
    // An abort is this app superseding itself, not a failure to report.
    if (token !== costSensToken || controller.signal.aborted) return
    costSensStatus.value = 'error'
    costSensError.value = errorMessage(e)
  } finally {
    if (costSensAbort === controller) costSensAbort = null
  }
}

watch(costSensOn, (on) => {
  localStorage.setItem('cuflynx-cost-sensitivity', on ? '1' : '0')
  if (on) {
    scheduleCostSensitivity()
  } else {
    cancelCostSensitivity()
    costSens.value = null
    costSensError.value = ''
  }
})

// A new model or new obs_data is a different cost; the old ranking is about
// neither of them.
watch([() => model.modelId.value, () => obs.obsData.value], () => {
  cancelCostSensitivity()
  costSens.value = null
  costSensError.value = ''
})

const modelTimeUnit = computed(() => timeUnit(modelUnits.value))
// User-supplied time unit, for a model that does not state its own. Persisted,
// because it is a property of the model the user is working on rather than a
// per-session choice. Guessing (ms for electrophysiology, s for haemodynamics)
// would be putting a unit on the user's model that the model never claimed.
const timeUnitOverride = ref(localStorage.getItem('cuflynx-time-unit') || '')
watch(timeUnitOverride, (v) => localStorage.setItem('cuflynx-time-unit', (v || '').trim()))
// What the model says, else what the user told us.
const timeUnitLabel = computed(
  () => modelTimeUnit.value || timeUnitOverride.value.trim(),
)

// Variables the user has overlaid onto an existing plot (issue #196), as
// cellKey -> [qname]. Keyed by the *cell* rather than by an id of its own
// because every kind of plot can take an overlay — an obs-derived cell, the
// combined manual run, an added "Add plot" cell — and their keys are already
// stable across runs (`exp0:heart/P_lv`, `single`, `extra:3`). That stability
// is the point: a re-run must not quietly drop what the user chose to compare,
// and only a change of model or obs_data (below) invalidates the keys.
const plotVars = ref({})

// Extra-plot qnames to append to a run's requested outputs so the chosen
// variables come back from the engine — the x variable of a phase-plane plot
// included, else the engine never returns that series. Overlaid variables
// (#196) are requested the same way, for the same reason.
const extraOutputNames = computed(() => [
  ...new Set([
    ...extraPlots.value.flatMap((p) => (p.xqname ? [p.qname, p.xqname] : [p.qname])),
    ...Object.values(plotVars.value).flat(),
  ]),
])

// Add-plot dialog state. `addPlotXVar` is the x axis: 'time' (the default) for a
// time series, or another variable for a phase-plane plot (issue #124).
const addPlotOpen = ref(false)
const addPlotTarget = ref({ groupKey: null, expIdx: 0, label: '' })
const addPlotVar = ref(null)
const addPlotXVar = ref('time')

// x-axis choices: time plus every plottable variable (a variable already on a
// y axis is still a valid x axis).
const addPlotXChoices = computed(() => [
  { label: 'time', value: 'time' },
  ...plottableVariables.value.map((q) => ({ label: q, value: q })),
])

// Variables offered in the dialog: plottable vars not already shown in the
// target group (neither an obs-derived nor an already-added plot). "Already
// shown" is per x axis — the same y against a different x is a different plot.
const addPlotChoices = computed(() => {
  const key = addPlotTarget.value.groupKey
  const xq = addPlotXVar.value || 'time'
  const taken = new Set(
    extraPlots.value
      .filter((p) => p.groupKey === key && (p.xqname || 'time') === xq)
      .map((p) => p.qname),
  )
  if (xq === 'time' && (key === 'data-only' || (key && key.startsWith('exp')))) {
    // Obs-derived cells are time series, so they only collide on the time axis.
    for (const v of obs.plotVariables.value) taken.add(v.qname)
  }
  return plottableVariables.value
    .filter((q) => !taken.has(q))
    .map((q) => ({ label: q, value: q }))
})

function openAddPlot(group) {
  addPlotTarget.value = {
    groupKey: group.key,
    expIdx: group.expIdx ?? 0,
    label: group.label || '',
  }
  addPlotVar.value = null
  addPlotXVar.value = 'time'
  addPlotOpen.value = true
}

function confirmAddPlot() {
  const qname = addPlotVar.value
  if (!qname) return
  const xqname = addPlotXVar.value && addPlotXVar.value !== 'time' ? addPlotXVar.value : null
  extraPlots.value.push({
    id: nextPlotId++,
    groupKey: addPlotTarget.value.groupKey,
    expIdx: addPlotTarget.value.expIdx,
    qname,
    xqname,
    // The title names the y variable only — it reads as the y-axis label, and
    // the x variable is named under the x axis (#124/#125).
    label: qname,
  })
  addPlotOpen.value = false
  // Re-run so the newly requested variable is fetched for this experiment.
  runSimulation()
}

function removeExtraPlot(id) {
  extraPlots.value = extraPlots.value.filter((p) => p.id !== id)
}

// Swap a phase-plane plot's axes (issue #124): the y variable goes on the x
// axis and vice versa. Both series are already requested from the engine, so
// this is a relabelling — no re-run.
function switchExtraPlotAxes(id) {
  const p = extraPlots.value.find((e) => e.id === id)
  if (!p?.xqname) return
  const qname = p.xqname
  p.xqname = p.qname
  p.qname = qname
  p.label = qname
}

// Extra-plot cells for a group, each a single-variable plot built from that
// group's own simulation outputs.
function extraCellsFor(groupKey, time, outputs, expIdx = null) {
  return buildExtraPlotCells(
    extraPlots.value, groupKey, time, outputs, modelUnits.value,
  ).map((cell) => ({
    // Single-variable cells, so each takes the shown runs' trace for its own
    // variable (#126). A phase-plane cell also asks for the run's own x series,
    // so it is drawn against that rather than dropped (#150).
    ...cell,
    savedSeries: savedRuns.seriesFor(cell.qname, expIdx, cell.xqname),
  }))
}

/**
 * Apply the user's overlaid variables to a plot cell (issue #196).
 *
 * Every cell goes through this on its way out of `plotGroups`, so the "+"
 * affordance means the same thing on an obs-derived plot as on an added one.
 *
 * An overlaid variable brings its saved-run traces (#126) with it — otherwise
 * ticking a saved run would redraw only half of a two-variable comparison.
 */
function withUserVars(cell, outputs, expIdx = null) {
  // A feature cell plots values, not a model variable over time: nothing to add.
  if (cell.featureItems) return cell
  const added = plotVars.value[cell.key]
  const merged = withOverlayVars(cell, added, outputs, modelUnits.value)
  if (merged === cell) return { ...cell, addable: true }
  return {
    ...merged,
    addable: true,
    savedSeries: [
      ...(cell.savedSeries ?? []),
      ...merged.overlayVars.flatMap((q) => savedRuns.seriesFor(q, expIdx, cell.xqname)),
    ],
  }
}

// --- add/remove a variable on a plot (#196) --------------------------------
// One dialog does both: a picker adds, and the list of what is already drawn
// removes. Splitting them would leave "how do I take that line off again?"
// answered only by deleting the whole plot.
const plotVarsOpen = ref(false)
const plotVarsKey = ref(null)
const plotVarsPick = ref('')

// Read back from `plotGroups` rather than captured at open time, so the dialog
// keeps up with what it is itself changing. (Lazy getter, so referencing
// plotGroups — declared later — is safe.)
const plotVarsCell = computed(
  () =>
    plotGroups.value.flatMap((g) => g.cells).find((c) => c.key === plotVarsKey.value) ??
    null,
)
// Everything drawn on the plot, the cell's own variables first.
const plotVarsDrawn = computed(() =>
  Object.keys(plotVarsCell.value?.simResult?.outputs ?? {}),
)
const plotVarsAdded = computed(() => plotVars.value[plotVarsKey.value] ?? [])
const plotVarsChoices = computed(() =>
  plottableVariables.value.filter((q) => !plotVarsDrawn.value.includes(q)),
)
// Warn *before* the overlay is drawn, naming both units: after the fact the
// axis simply loses its label, which is a much quieter signal than it deserves.
const plotVarsUnitWarning = computed(() => {
  const q = plotVarsPick.value
  if (!q) return ''
  if (!hasMixedUnits(modelUnits.value, [...plotVarsDrawn.value, q])) return ''
  const theirs = modelUnits.value[q] || 'unknown'
  const ours = unitForVars(modelUnits.value, plotVarsDrawn.value) || 'mixed'
  return `${q} is in ${theirs}, this plot is in ${ours}. They will share one axis and the unit label is dropped.`
})

function openPlotVars(cell) {
  plotVarsKey.value = cell.key
  plotVarsPick.value = ''
  plotVarsOpen.value = true
}

function confirmPlotVar() {
  const qname = plotVarsPick.value
  if (!qname || !plotVarsKey.value) return
  plotVars.value = {
    ...plotVars.value,
    [plotVarsKey.value]: [...(plotVars.value[plotVarsKey.value] ?? []), qname],
  }
  plotVarsPick.value = ''
  // Re-run so the newly requested variable is fetched, exactly as adding a plot
  // does — until then the cell would draw an empty series.
  runSimulation()
}

// Removing needs no re-run: the series is already in hand, it just stops being
// drawn. The next run stops asking for it.
function removePlotVar(qname) {
  const key = plotVarsKey.value
  if (!key) return
  const rest = (plotVars.value[key] ?? []).filter((q) => q !== qname)
  const next = { ...plotVars.value }
  if (rest.length) next[key] = rest
  else delete next[key]
  plotVars.value = next
}

// Calibration / sensitivity
const calibDefaults = ref({})
const calibPythons = ref([])
const saDefaults = ref({})
const uqDefaults = ref({})
const iaDefaults = ref({})
const sobolRuns = ref([])
onMounted(() => {
  // Ask for a working dir, and mean "first": this line used to sit at the
  // *end* of six sequential round trips below, one of which walks the filesystem
  // looking for Python interpreters. So the one thing the user is actually
  // waiting on arrived last, after everything they could not see. Nothing below
  // feeds this dialog -- it opens at $HOME and only ever *writes* workingDir --
  // so it does not have to wait for any of it.
  // A window opened on a working dir (New window, ?working_dir=) has its answer already,
  // and opens what is there as its Load would.
  workingDirSetupOpen.value = !workingDirFromUrl()
  if (workingDirFromUrl()) loadOutputsFromDirectory()

  // ...and the six are independent of each other too, so they go out together
  // rather than in a chain: the wait is now the slowest one, not the sum. Each
  // keeps its own failure handling, because a backend that is not up yet should
  // leave one panel on its built-in defaults rather than abandoning the rest.
  const settle = (promise, apply) => promise.then(apply).catch(() => {})

  settle(getCalibrationDefaults(), (v) => (calibDefaults.value = v))
  settle(getSensitivityDefaults(), (v) => (saDefaults.value = v))
  settle(getUQDefaults(), (v) => (uqDefaults.value = v))
  settle(getIdentifiabilityDefaults(), (v) => (iaDefaults.value = v))
  refreshSobolRuns()
  settle(getCalibrationPythons(), (v) => (calibPythons.value = v.pythons ?? []))
  settle(getConfig(), applyConfigPayload)
  // A workflow the server still has open (the page was reloaded).
  wf.refresh({ onLoad: true })
  refreshEmulatorDefaults()
})

const pythonOptions = computed(() => {
  // Blank = the server default. In the packaged app that's the bundled
  // interpreter (analysis runs in-app, no external Python needed); from source
  // it's the serving interpreter. Switching to a discovered/browsed Python is for
  // pointing at a local circulatory_autogen checkout during CA development.
  // Name the interpreter the default resolves to, and mark its MPI support the
  // same way as the rest: "Server default" alone said nothing about either, so
  // choosing it looked like losing MPI even when it is the same interpreter.
  const defaultProbe = calibPythons.value.find((x) => x.path === pythonDefault.value)
  const defaultLabel = packaged.value
    ? 'Bundled (CUFLynx) — runs analysis in-app'
    : 'Server default' +
      (pythonDefault.value ? ` — ${pythonDefault.value}` : '') +
      (defaultProbe?.mpi ? ' — MPI ✓' : '')
  const opts = [
    { label: defaultLabel, value: '' },
    // "MPI ✓" marks the interpreters whose own environment ships an MPI
    // launcher, i.e. the ones that un-gate Cores > 1 — otherwise nothing tells
    // the user which interpreter to pick for a multi-core run.
    ...calibPythons.value.map((p) => ({
      label:
        `Python ${p.version} — ${p.path}` +
        (p.mpi ? ' — MPI ✓' : '') +
        (p.libcellml_too_old ? ` — libCellML ${p.libcellml_version} (BE_batched_c needs ≥ ${p.libcellml_min})` : '') +
        (p.ready ? '' : ` (missing: ${(p.missing || []).join(', ')})`),
      value: p.path,
    })),
  ]
  // Show a browsed interpreter that isn't among the auto-discovered ones.
  if (pythonPath.value && !opts.some((o) => o.value === pythonPath.value)) {
    opts.push({ label: `Custom — ${pythonPath.value}`, value: pythonPath.value })
  }
  return opts
})

// The interpreter the runners will actually use: an explicit pick, else
// whatever the server's default resolves to. The default is a real interpreter,
// so it gets the same probe-backed chips as any other choice.
const selectedPython = computed(() =>
  calibPythons.value.find((x) => x.path === (pythonPath.value || pythonDefault.value)),
)

// Missing required deps for the chosen interpreter (shown as a warning chip).
const pythonNotReady = computed(() => {
  const p = selectedPython.value
  return p && !p.ready ? p.missing : null
})

// BE_batched_c on an interpreter whose libCellML is older than CA needs: the run
// would fail deep in the build, so the bar says so before it starts.
const pythonLibcellmlWarning = computed(() => {
  const p = selectedPython.value
  if (solver.value !== 'BE_batched_c' || !p?.libcellml_too_old) return null
  return `libCellML ${p.libcellml_version} in this interpreter is older than BE_batched_c needs (≥ ${p.libcellml_min}).`
})

// The chosen interpreter's MPI launcher status, so the bar says whether this
// pick enables Cores > 1 (and, in the tooltip, which launcher it would use).
// Null only for a browsed path we never probed — say nothing rather than imply
// "no MPI".
//
// Three states, not two: a launcher found on PATH rather than in the
// interpreter's own environment still runs (resolve_mpiexec falls back to it),
// so calling that "MPI ✗ / unavailable" contradicts a machine where multi-core
// demonstrably works. It is flagged separately instead, because it is the
// configuration that can mismatch mpi4py's runtime.
const pythonMpi = computed(() => {
  const p = selectedPython.value
  if (!p) {
    // No *probed* entry for the selection. That is not the rare case it reads
    // as: it is the packaged app's default, where no interpreter is configured
    // and analyses run in the bundle itself, and it is also any path the user
    // browsed to rather than picked from the list. Showing nothing there meant
    // the badge vanished on a machine whose multi-core runs work perfectly --
    // reported as "I don't have the MPI tick, but MPI is working fine".
    //
    // The server has already answered this: `mpiexec_available` resolves the
    // launcher for the *selected* interpreter, by the same `resolve_mpiexec`
    // the run itself calls. So defer to it rather than staying silent. It
    // cannot distinguish the environment's own launcher from a PATH one, so
    // this arm has two states where the probed arm has three.
    if (!mpiexecKnown.value) return null
    return mpiexecAvailable.value
      ? {
          mpi: true,
          label: 'MPI ✓',
          title:
            'An MPI launcher resolves for the interpreter analyses run in: ' +
            'Cores > 1 available.',
        }
      : {
          mpi: false,
          label: 'MPI ✗',
          title: 'No MPI launcher resolves for this interpreter: Cores > 1 unavailable.',
        }
  }
  if (p.mpi) {
    return {
      mpi: true,
      label: 'MPI ✓',
      title: `MPI launcher in this environment (${p.mpiexec}): Cores > 1 available`,
    }
  }
  if (p.mpiexec) {
    return {
      mpi: true,
      label: 'MPI (system)',
      title:
        `No launcher in this interpreter's own environment; runs would use ${p.mpiexec} ` +
        'from PATH. Cores > 1 works when that MPI matches the mpi4py this ' +
        'interpreter imports — install mpi4py + an MPI into the environment itself ' +
        'to be sure.',
    }
  }
  return {
    mpi: false,
    label: 'MPI ✗',
    title: 'No MPI launcher in this environment or on PATH: Cores > 1 unavailable',
  }
})

// Keep the top bar compact by showing only the tail of a long path.
function pathTail(value) {
  const s = String(value || '')
  return s.length > 20 ? '…' + s.slice(-20) : s
}

// Collapsed Python display (the full label still shows in the dropdown).
function shortPython(value) {
  return value ? pathTail(value) : 'Server default'
}

const canCalibrate = computed(
  () =>
    model.hasModel.value &&
    obs.hasObsData.value &&
    paramsForId.importedKeys.value.length > 0,
)

// qname -> plotting/LaTeX name, for the Analysis-tab heatmap row labels.
const paramLabels = computed(() => {
  const out = {}
  for (const [qname, spec] of Object.entries(paramsForId.paramSpecs.value || {})) {
    out[qname] = spec.name_for_plotting ?? qname
  }
  return out
})

// The protocol's window travels with every analysis run. The runner takes its
// timing from the obs_data's protocol_info (#13), so these are the same numbers
// stated explicitly — sent because a runner handed neither silently fell back to
// sim_time=2.0 while the Output-plots cost ran at the top bar's t₁, and the same
// best-fit parameters then scored two different costs. Now that both come from
// protocol_info the two cannot disagree.
function runTimes() {
  return { sim_time: simTime.value, pre_time: preTime.value }
}

/** The study-workflow step kind a panel's run of `kind` makes (a Laplace identifiability
 * analysis is a uq step, a profile likelihood an identifiability step). */
function stepKindOf(kind, settings) {
  if (kind === 'ia') {
    return settings.ia_options?.method === 'profile_likelihood' ? 'identifiability' : 'uq'
  }
  return kind
}

/**
 * What a run of `kind` (calibration, sensitivity, reduction, ia, uq, emulation) sends: the
 * panel's settings with what every run carries. One assembly for the panels' runs and the
 * Workflow view's Configure dialog. `target`: the workflow_target, else the panel's
 * (wf.runTarget). A step only set up (`target.configure_only`) runs on the solver: an
 * emulator is a drawn emulator_from arrow there.
 */
function runPayload(kind, settings, target = null) {
  const configuring = !!target?.configure_only
  let extra = {}
  if (kind === 'sensitivity' && settings.run_calibration_first) {
    // 'run calibration first' takes the Calibration panel's GA settings rather than
    // duplicating those controls in the sensitivity panel
    extra = {
      param_id_method: calibSettings.value.param_id_method,
      num_calls_to_function: calibSettings.value.num_calls_to_function,
      max_patience: calibSettings.value.max_patience,
      cost_convergence: calibSettings.value.cost_convergence,
    }
  }
  // "Run a Sobol analysis first" takes the Sensitivity tab's Sobol settings (num_samples,
  // sample_type, cores); the backend sets the method to sobol
  const body = kind === 'reduction'
    ? { ...(settings.source === 'sobol_first' ? { ...saSettings.value } : {}), ...settings }
    : { ...settings, ...extra }
  let emulator = {}
  if (kind !== 'emulation') {
    // Evaluate the trained emulator instead of the solver (Surrogate tab); which bundle,
    // when the study holds several, sent with the run: a run that silently evaluated a
    // different one would be reported against the wrong R2
    emulator = { use_emulator: configuring ? false : emu.useEmulator.value }
    if (['calibration', 'sensitivity', 'uq'].includes(kind) && !configuring) {
      emulator.emulator_dir = emu.selectedDir.value || undefined
    }
  }
  return {
    ...body,
    ...runTimes(),
    workflow_target: target ?? wf.runTarget(stepKindOf(kind, settings)),
    python_path: pythonPath.value,
    working_dir: workingDir.value.trim() || undefined,
    ...emulator,
  }
}

function onRunCalibration(settings, which = null) {
  if (which) return runOpenStep(settings, which)
  if (refuseWithoutWorkingDir(calib)) return
  // Remembered because the cost it reports is only interpretable with it: a
  // calibration on the emulator minimises the em cost, and the Output plots'
  // cost is the solver's (#333).
  lastCalibrationUsedEmulator.value = emu.useEmulator.value
  calib.start(
    model.modelId.value,
    runPayload('calibration', settings),
    // Live slider values, so gradient descent can start from the user's current
    // parameter values when "start from current" is enabled (#65). The θ-aware
    // analysisDict, not paramDict: a modifier's start point is θ at its anchor
    // (CA samples θ there), never an expanded physical value (#208).
    { ...sliders.analysisDict.value },
  )
}

// Whether the cost scores each observable of the calibration's error vectors (the data_item's
// weight is not 0), in data_items order, which CA's vectors follow: the Analysis tab leaves the
// rest (a reference another item divides by) out of its error charts. Null when the counts
// differ, so nothing is matched up wrongly.
const errorScored = computed(() => {
  const items = obs.obsData.value?.data_items ?? []
  const n = (calib.percentError.value ?? []).length
  if (!n || items.length !== n) return null
  return items.map((item) => Number(item?.weight ?? 1) !== 0)
})

const observableItems = computed(() => Object.fromEntries(
  (obs.obsData.value?.data_items ?? []).map((item) => [item.data_item_name, item])))

// Live calibration settings, mirrored from the Calibration panel so the
// sensitivity tab's "run calibration first" can reuse the same configuration.
const calibSettings = ref({})
// Live sensitivity / UQ settings, mirrored so the pipeline export can capture
// the current configuration without needing a run first.
const saSettings = ref({})
const uqSettings = ref({})

// The prediction_items "Include prediction items" (Sensitivity / Emulator) can use:
// those with an operation. Only gates the checkbox; libcuflynx picks the features.
const predictionFeatureCount = computed(
  () => predictionFeatureItems(obs.predictionItems.value).length,
)
const validationNote = computed(() =>
  !heldOutValidationSupported.value && hasHeldOutData(obs.predictionItems.value)
    ? 'Validation against the held-out data in prediction_items needs a newer libcuflynx (one with param_id.validation).'
    : '',
)

// ----- Pipeline export ----------------------------------------------------
const exportPromptOpen = ref(false)
const exportNotice = ref('')
const CUFLYNX_ISSUES_URL = 'https://github.com/physiomelinks/CUFLynx/issues/new'

// Which stages the exported pipeline should run, from the current UI state.
const exportEnabled = computed(() => ({
  do_simulation: true,
  do_calibration: canCalibrate.value,
  do_sensitivity: canCalibrate.value,
  do_uq: canCalibrate.value && uqSettings.value.method === 'mcmc',
  do_ia: canCalibrate.value && uqSettings.value.method === 'laplace',
}))

function exportPayload() {
  return {
    model_id: model.modelId.value,
    file_prefix: model.filePrefix.value || undefined,
    sim_time: simTime.value,
    pre_time: preTime.value,
    calibration: { ...calibSettings.value },
    sensitivity: { ...saSettings.value },
    uq: { ...uqSettings.value },
    enabled: exportEnabled.value,
    working_dir: workingDir.value.trim() || undefined,
    // The Emulator tab: the bundle carries the emulator the analyses use, or trains
    // one with the panel's settings when none is trained.
    use_emulator: emu.useEmulator.value,
    emulator_dir: emu.selectedDir.value || undefined,
    emulator: { ...emuSettings.value },
  }
}

// Clicking "export pipeline" first prompts the user to file an issue for gaps.
function onExportPipeline() {
  if (!model.hasModel.value) return
  exportPromptOpen.value = true
}

async function confirmExportPipeline() {
  exportPromptOpen.value = false
  try {
    const res = await exportPipeline(exportPayload())
    exportNotice.value = `Exported pipeline to ${res.export_dir}`
  } catch (e) {
    exportNotice.value = `Export failed: ${errorMessage(e)}`
  }
}

async function onExportPlotting() {
  if (!model.hasModel.value) return
  try {
    const res = await exportPlotting({
      working_dir: workingDir.value.trim() || undefined,
      // Names the panels after the loaded obs_data, so the script is something
      // you edit rather than something you read around (#144).
      model_id: model.modelId.value || undefined,
    })
    exportNotice.value = `Exported plotting script to ${res.path}`
  } catch (e) {
    exportNotice.value = `Export failed: ${errorMessage(e)}`
  }
}

// Sensitivity reuses the same prerequisites as calibration (model + obs + params).
// When 'run calibration first' is set, fold in the calibration panel's GA
// settings rather than duplicating those controls in the sensitivity panel.
function onRunSensitivity(settings, which = null) {
  if (which) return runOpenStep(settings, which)
  if (refuseWithoutWorkingDir(sa)) return
  sa.start(
    model.modelId.value,
    runPayload('sensitivity', settings),
    // Live slider values, so local SA with nominal="current" linearises about the
    // user's current parameter values rather than the model defaults (#65). The
    // θ-aware analysisDict: a modifier's nominal is θ at its anchor (#208).
    { ...sliders.analysisDict.value },
  )
}

// When a sensitivity run finishes, surface the heatmap automatically.
watch(
  () => sa.state.value,
  (state) => {
    if (state === 'done') centerTab.value = 'analysis'
  },
)

// ----- Identifiability tab -----------------------------------------------
// The Sobol runs a reduction can read: under the outputs directory, and the
// session's last finished Sobol run.
async function refreshSobolRuns() {
  try {
    const { runs } = await listSobolRuns(workingDir.value.trim())
    sobolRuns.value = runs ?? []
  } catch {
    sobolRuns.value = []
  }
}
watch(workingDir, refreshSobolRuns)
watch(
  () => [sa.state.value, reduction.state.value],
  ([saState, rdState]) => {
    if (saState === 'done' || rdState === 'done') refreshSobolRuns()
  },
)

// "Run a Sobol analysis first" takes the Sensitivity tab's Sobol settings
// (num_samples, sample_type, cores); the backend sets the method to sobol.
function onRunReduction(settings, which = null) {
  if (which) return runOpenStep(settings, which)
  // a reduction step of the Sobol step's workflow (or of a Sobol step made first)
  reduction.start(
    model.modelId.value,
    runPayload('reduction', settings),
    { ...sliders.analysisDict.value },
  )
}

// "Calibrate these": the reduced params_for_id becomes the study's, through the
// same path as an uploaded one, and the Calibration tab opens on it.
async function onAdoptReduction(reportDir) {
  try {
    const data = await adoptReducedParams(model.modelId.value, reportDir)
    onParamsLoaded(data)
    leftTab.value = 'calibration'
  } catch (e) {
    reduction.error.value = errorMessage(e)
  }
}

// CA's identifiability analysis runs through the UQ runner's laplace method.
function onRunIA(settings, which = null) {
  if (which) return runOpenStep(settings, which)
  // a Laplace analysis is a uq step of the study workflow; a profile likelihood an
  // identifiability step
  iaJob.start(model.modelId.value, runPayload('ia', settings))
}

// UQ reuses the same prerequisites as calibration (model + obs + params).
function onRunUQ(settings, which = null) {
  if (which) return runOpenStep(settings, which)
  if (refuseWithoutWorkingDir(uq)) return
  uq.start(model.modelId.value, runPayload('uq', settings))
}

/**
 * Read the study through a different trained emulator.
 *
 * Everything downstream follows because the store reloads: the panel's per-feature
 * table, the Analysis view's held-out points, and the `emulator_dir` sent with the
 * next run all come from the bundle picked here.
 */
function onSelectEmulatorBundle(dir) {
  emu.select(dir, model.modelId.value, workingDir.value.trim() || '')
}

function onTrainEmulator(settings, which = null) {
  if (which) return runOpenStep(settings, which)
  if (refuseWithoutWorkingDir(emu)) return
  // The SAME window every other analysis uses (runPayload's runTimes). CA's staleness
  // fingerprint covers protocol_info's sim_times, so an emulator trained on the runner's
  // fallback and then used by a calibration running over a different window is rejected
  // as stale. One source for the window is what keeps every side equal.
  emu.train(model.modelId.value, runPayload('emulation', settings))
}

/**
 * Refresh the emulator's predicted features for the current slider values.
 *
 * Only while the tick box is on: the prediction costs a round trip to the
 * simulation worker, and with no emulator in use there is nothing to compare.
 * A failure clears the overlay rather than surfacing an error — the model's own
 * trace is still correct, and a missing dotted line is the honest way to say the
 * surrogate could not answer here.
 */
async function refreshEmulatorFeatures() {
  if (!emulatorOverlay.value || !model.modelId.value) {
    emulatorFeatureMap.value = null
    emulatorCost.value = null
    emulatorCostWhy.value = ''
    emulatorCostAt.value = ''
    return
  }
  // Stamped before the request, not after: what came back describes the
  // parameters it was asked about, whatever they are by the time it arrives.
  const at = paramSignature()
  const seq = ++emulatorRequestSeq
  try {
    const res = await predictEmulator(
      model.modelId.value,
      { ...sliders.analysisDict.value },
      { working_dir: workingDir.value.trim() || undefined },
    )
    const map = {}
    ;(res.labels ?? []).forEach((label, i) => {
      map[label] = res.values?.[i]
    })
    // A newer request is already in flight; this answer is about parameters that are no
    // longer the ones on screen. Dropping it is what keeps `emulatorCostAt` converging on
    // the latest signature instead of being overwritten by whichever reply happened to be
    // slowest.
    if (seq !== emulatorRequestSeq) return
    emulatorFeatureMap.value = map
    // Comes back with the prediction, so no second round trip on a slider
    // settle. Null on a backend that predates it, or an obs_data CA cannot
    // score — the line then shows the one cost it always showed.
    emulatorCost.value = res.cost ?? null
    // Why there is no number, when there is none. The dotted overlay still draws from
    // the same response, so a silent null left lines on the plot with nothing beside
    // them and nothing to act on.
    emulatorCostWhy.value = res.cost ? '' : (res.cost_unavailable ?? '')
    emulatorCostAt.value = at
  } catch (e) {
    if (seq !== emulatorRequestSeq) return
    emulatorFeatureMap.value = null
    emulatorCost.value = null
    emulatorCostWhy.value = errorMessage(e)
    emulatorCostAt.value = ''
  }
}

// Follow the sliders, and the tick box itself, so the comparison is live while a
// parameter is dragged — which is the only way to see where the surrogate starts
// disagreeing with the model.
watch(
  () => [emulatorOverlay.value, JSON.stringify(sliders.analysisDict.value)],
  () => {
    refreshEmulatorFeatures()
  },
)

/**
 * Re-read CA's emulation schema, and with it whether emulation is possible at
 * all. It is not a constant of the session: `available` is answered by probing
 * the interpreter chosen in Settings, so switching interpreter or CA directory
 * can turn emulation on or off and the tab has to follow without a restart.
 */
async function refreshEmulatorDefaults() {
  try {
    emuDefaults.value = await getEmulatorDefaults()
  } catch {
    /* backend not up yet; panel falls back to built-in defaults */
  }
}

/**
 * Whether emulation can be done at all with the current interpreter and CA.
 *
 * `available: false` is the backend saying the interpreter that would train
 * cannot `import autoemulate` (it also sends `unavailable_reason`); `supported:
 * false` is the older "this circulatory_autogen has no emulators" case. Either
 * way there is nothing to configure, so the tab says so instead of degrading its
 * form into controls that cannot work (#261). A CA that sends neither key reads
 * as available, which is the behaviour that predates this.
 */
const emuUnavailable = computed(
  () => emuDefaults.value?.available === false || emuDefaults.value?.supported === false,
)
const emuUnavailableTitle = computed(() =>
  emuDefaults.value?.unavailable_reason ||
  'Emulation is unavailable — open the Surrogate tab for how to enable it.',
)

// ...and nothing downstream may keep evaluating a surrogate that cannot be
// loaded. The tick box is hidden while unavailable, so leaving the flag on would
// be a setting with no visible control: sensitivity, calibration and UQ would
// keep asking for an emulator and fail inside CA. Force it off; the panel says
// that the analyses are back on the solver.
watch(
  emuUnavailable,
  (unavailable) => {
    if (unavailable) emu.useEmulator.value = false
  },
  { immediate: true },
)

// A newly trained emulator becomes the one the overlay uses.
watch(
  () => emu.state.value,
  (state) => {
    if (state === 'done') refreshEmulatorFeatures()
  },
)

// ---------------------------------------------------------------------------
// The calibration best fit, scored by the model and by the emulator (#333)
// ---------------------------------------------------------------------------
// The Analysis tab's per-observable errors come from the calibration's own
// vectors, and a calibration on the emulator wrote the *emulator's*. Which of
// the two is on screen is now the user's choice, so both have to exist —
// measured once, at the best fit, and kept: the forward-model side is a solver
// run, and a tick box that re-ran it on every click would be unusable.
const bestFitScores = ref(null) // { model, emulator }
// The best fit they were measured at, so a *new* calibration refetches and the
// same one never does.
const bestFitScoresAt = ref('')

async function refreshBestFitScores() {
  const best = calib.bestParams.value
  // Only where the choice can mean something: an emulator that exists and can
  // be loaded, and a calibration to describe. Otherwise the section stays
  // exactly as it was, with nothing to tick.
  if (!best || !model.hasModel.value || !obs.hasObsData.value ||
      !emu.trained.value || emuUnavailable.value) {
    bestFitScores.value = null
    bestFitScoresAt.value = ''
    return
  }
  const at = JSON.stringify(best)
  if (at === bestFitScoresAt.value) return
  try {
    const res = await costAtParams(
      model.modelId.value,
      // Physical values for the solver, θ for the emulator — one best fit
      // written the two ways its two consumers need, so both are scored at the
      // same point (#208).
      { ...expandBestFitParams(best, calib.bestModifiers.value) },
      {
        analysisParams: { ...best },
        outputs: liveOutputs(),
        simTime: simTime.value,
        preTime: preTime.value,
        workingDir: workingDir.value.trim() || undefined,
        emulatorDir: emu.selectedDir.value || undefined,
      },
    )
    bestFitScores.value = { model: res.cost ?? null, emulator: res.emulator_cost ?? null }
    bestFitScoresAt.value = at
  } catch {
    // A failed run leaves the section as it was: the calibration's own vectors
    // are still there, and an error banner over an optional comparison would be
    // noise about something the user did not ask for.
    bestFitScores.value = null
    bestFitScoresAt.value = ''
  }
}

// A new best fit, or an emulator that has only just appeared, is the only thing
// that can change the answer — so this is what it follows, and nothing else.
watch(
  () => [calib.bestParams.value, emu.trained.value, emuUnavailable.value],
  () => {
    refreshBestFitScores()
  },
)

// Look for an already-trained emulator whenever the study or its outputs
// directory changes: an emulator outlives the session that trained it, and one
// trained by circulatory_autogen's own script counts too.
watch(
  () => [model.modelId.value, workingDir.value],
  () => {
    emu.refresh(model.modelId.value, workingDir.value.trim() || '')
  },
  { immediate: true },
)

// When a parameter reduction finishes, show what it kept: the Analysis tab, its section open.
watch(
  () => reduction.state.value,
  (state) => {
    if (state !== 'done') return
    analysisFocusRun.value = 'reduction'
    centerTab.value = 'analysis'
  },
)

// When a UQ run finishes, surface the posterior distributions automatically.
watch(
  () => uq.state.value,
  (state) => {
    if (state === 'done') centerTab.value = 'analysis'
  },
)

// When calibration finishes, write best-fit params into the sliders and re-run.
watch(
  () => calib.state.value,
  (state) => {
    if (state === 'done' && calib.bestParams.value) {
      applyBestParams(
    sliders, paramsForId.paramSpecs.value, calib.bestParams.value, calib.bestModifiers.value)
      runSimulation()
    }
  },
)

// model unit -> [{ unit, factor }], for each plot's unit converter (#136)
const unitOptions = ref({})

/** Clear the study's obs_data and params_for_id, keeping its model. */
function clearStudyInputs() {
  obs.clearObsData()
  paramsForId.clear()
  loadedParamsRaw.value = []
  loadedParamsFilename.value = null
  loadedObsFilename.value = null
  loadedParamsDropped.value = null
  loadedObsDropped.value = null
}

// The config read the last model load started (refreshConfig never throws).
let configRead = null
async function onModelLoaded(data) {
  // Not awaited: the solver settings an import adopted only need to reach the
  // Settings dialog, and the model must not wait on them.
  configRead = refreshConfig()
  // a reload's summary describes what it loaded: not a model loaded after it
  loadedOutputsSummary.value = ''
  // any model but a step's own load (loadWorkflowStep) runs live as always
  if (liveHold !== 'loading') releaseLiveHold()
  model.setModel(data)
  // An archive that carries a calibration_workflow.json: offer it in the Workflow
  // tab rather than opening it, which would replace this study with its tabs --
  // unless it calibrates selections of PhLynx instances, which is what it was sent for.
  if (data?.calibration_workflow) wf.offered.value = data.calibration_workflow
  const openWorkflowNow = data?.calibration_workflow?.select_steps?.length
    ? data.calibration_workflow
    : null
  clearStudyInputs()
  extraPlots.value = []
  // The last run's solver figures belong to the model that produced them, and
  // their URLs are keyed to that run.
  sim.clearSolverPlots()
  // A new model has new variables, so overlays keyed to the old one's plots
  // (#196) name variables this model may not even have.
  plotVars.value = {}
  sliders.clear()
  // The backend is a property of the model for an external python one, so it is
  // set here rather than left to the user (and left locked in Settings).
  syncFormatToModel()
  // The common units each variable can be plotted in (#136); a plot without them
  // still converts by a typed unit and factor.
  unitOptions.value = {}
  getUnitOptions(data.model_id)
    .then((res) => {
      if (model.modelId.value === data.model_id) unitOptions.value = res?.options ?? {}
    })
    .catch(() => {})
  try {
    const vars = await getVariables(data.model_id)
    model.setVariables(vars)
  } catch (e) {
    sim.setError(String(e))
  }
  // Once this study has loaded, so its late answers cannot land on the workflow's tab.
  if (openWorkflowNow) {
    workflowOpen.value = true
    await onOpenWorkflow({ path: openWorkflowNow.path })
  }
}

function onAddSlider({ qname }) {
  const initial = model.variables.value.initial_values?.[qname]
  // Without min/max metadata, seed a symmetric range around the default. Keep
  // it symmetric (don't clamp min to 0) so negative defaults still get a usable
  // range instead of collapsing to min == max == 0.
  const base = initial != null && initial !== 0 ? Math.abs(initial) : 1
  const min = initial != null ? initial - base : 0
  const max = initial != null ? initial + base : 1
  sliders.addSlider(qname, {
    min,
    max,
    value: initial ?? (min + max) / 2,
    log: shouldUseLog(min, max),
  })
}

function onSliderUpdate({ qname, value }) {
  sliders.setValue(qname, value)
}

// Whether a calibration best-fit exists, to gate the "Reset to best fit" button.
const hasBestFit = computed(() => calib.bestParams.value != null)

// Reset all parameter values back to their initial values (after manual edits).
function onResetInit() {
  sliders.resetToInit()
  runSimulation()
}

// Reset all parameter values to the latest calibration best-fit.
function onResetBest() {
  if (!calib.bestParams.value) return
  applyBestParams(
    sliders, paramsForId.paramSpecs.value, calib.bestParams.value, calib.bestModifiers.value)
  runSimulation()
}

// Whether the UQ on screen carries a posterior median, to gate the "Reset to UQ
// median" button. Present for a run loaded from a working dir as much as
// for one just finished here: both fill `uq.params` from the same summary.
const hasUqMedian = computed(() => uq.medianParams.value != null)

// Reset all parameter values to the posterior median of the UQ on screen.
//
// Reuses the best-fit write-back rather than a second one: a UQ parameter name is
// a member qname just as a best-fit name is, so the same `paramSpecs` lookup puts
// a grouped parameter on its anchor slider (#193) instead of adding a stray
// slider per member.
function onResetUqMedian() {
  const median = uq.medianParams.value
  if (!median) return
  applyBestParams(sliders, paramsForId.paramSpecs.value, median)
  runSimulation()
}

// A point clicked in a Progress or emulator plot sets the sliders to its parameters
// (#272), through the best-fit write-back so a group lands on its one slider.
// Parameters without a slider are named rather than given a new one.
const pointNotice = ref(null)

function onSetParamsFromPoint({ labels, values, source }) {
  const { values: found, unmatched } = pointToSliderValues(
    labels,
    values,
    sliders.sliders,
    paramsForId.paramSpecs.value,
  )
  const count = Object.keys(found).length
  if (count) {
    applyBestParams(sliders, paramsForId.paramSpecs.value, found)
    runSimulation()
  }
  pointNotice.value = {
    text: count
      ? `Parameters set to ${source} (${count} value${count === 1 ? '' : 's'}).`
      : `Nothing set from ${source}: none of its parameters has a slider.`,
    unmatched,
  }
}

// --- Save / load slider values to a file (.npy default, .csv) — issue #106 ---
const saveParamsOpen = ref(false)
const savedParamsBrowserOpen = ref(false)
// The last file "Save current" wrote, so "Reset to saved" defaults to it. Persisted
// so it survives a reload.
const lastSavedParamsPath = ref(localStorage.getItem('cuflynx-last-saved-params') || '')
// Where the "Reset to saved" browser opens + pre-selects: the last saved file, or
// the default manual_params.npy in the output dir.
const savedParamsStart = computed(
  () =>
    lastSavedParamsPath.value ||
    (workingDir.value.trim() ? `${workingDir.value.trim()}/manual_params.npy` : ''),
)

// Saved runs available to overlay on the plots (issue #126).
const savedRuns = useSavedRuns()

/**
 * The traces to store with a saved parameter set (#148).
 *
 * The displayed run only holds the variables that were on screen when it ran, so
 * a saved run built from it has nothing to show on a plot added later — which is
 * exactly what the user hits: overlays appear on the original plots and not on
 * new ones. Re-run once at save time asking for every plottable variable, so the
 * saved run can answer any plot.
 *
 * Falls back to the displayed run if that fails: a solver failure while widening
 * the outputs must not cost the user the save they asked for.
 */
async function savedRunResult() {
  const onScreen = sim.experiments.value.length
    ? { experiments: sim.experiments.value }
    : sim.result.value
  if (!canRun.value) return onScreen
  try {
    return (await runWithParams(sliders.paramDict.value, { allOutputs: true })) ?? onScreen
  } catch {
    return onScreen
  }
}

// When the configured model format cannot run in this process (its library is
// only in the analysis interpreter), live plots fall back to one that can. The
// analysis runs still use the chosen format, so the difference has to be
// visible rather than silently shown as if it were the configured backend.
const backendFallback = ref(null)
const backendFallbackNotice = computed(() => {
  const f = backendFallback.value
  if (!f) return ''
  return (
    `Live plots are using ${f.used} (${f.solver}): ${f.requested} needs a library ` +
    `that is not installed in the app’s own Python. Calibration / sensitivity / UQ ` +
    `still use ${f.requested}.`
  )
})

// Shared y-axis width so the plots in the window line up (#145). Only cells with
// a time x axis take part: a phase-plane cell's x is another variable, so
// aligning it against time plots would line up unrelated axes.
const axisAlign = useAxisAlign()
const alignsWithTime = (cell) => !cell.xLabel
function onAxisWidth(cell, width) {
  if (alignsWithTime(cell)) axisAlign.report(cell.key, width)
}
// A maximized plot is alone in the window, so there is nothing to line it up
// with — and forcing the shared width on it would waste margin.
const sharedAxisWidth = computed(() =>
  effectiveMaximized.value ? 0 : axisAlign.maxWidth.value,
)

// "Save current" -> name+format dialog -> write the file (npy in the slider order,
// or a self-describing csv) under the output directory, plus the traces those
// values produced under the same prefix (#126).
async function onSaveParams({ filename }) {
  try {
    const { path, outputs_error: outputsError } = await saveParams(
      sliders.paramDict.value,
      sliders.order.value,
      filename,
      workingDir.value.trim(),
      await savedRunResult(),
    )
    if (path) {
      lastSavedParamsPath.value = path
      localStorage.setItem('cuflynx-last-saved-params', path)
    }
    // The parameters saved; only the traces alongside them failed, so say so
    // rather than letting the run silently not be there to tick later.
    if (outputsError) sim.setError(`Parameters saved, but ${outputsError}`)
    await savedRuns.refresh(workingDir.value.trim())
  } catch (e) {
    sim.setError(errorMessage(e))
  }
}

// The saved runs live in the output directory, so the list follows it — and is
// read once at startup for whatever was saved in a previous session.
watch(workingDir, (v) => savedRuns.refresh((v || '').trim()), { immediate: true })

// The calibration best fit as a tickable overlay (#126). Its parameter values
// exist the moment a calibration finishes, but its *traces* do not — nothing has
// run the model at them — so they are produced on demand when it is ticked,
// rather than costing a run nobody asked for.
const BEST_FIT_PREFIX = 'best fit'

async function loadBestFitRun() {
  const best = calib.bestParams.value
  if (!best || !canRun.value) return null
  // The fit only names the calibrated parameters; everything else stays where
  // the sliders are, so the comparison isolates what calibration changed. A
  // modifier's slots carry θ and must be expanded to physical values before they
  // are handed to a simulation (#208).
  const params = {
    ...sliders.paramDict.value,
    ...expandBestFitParams(best, calib.bestModifiers.value),
  }
  const data = await runWithParams(params)
  if (!data) return null
  return { prefix: BEST_FIT_PREFIX, params, ...data }
}

// Keep the entry in step with the latest fit. setVirtualRun drops any cached
// traces, so a re-tick re-runs at the new values instead of showing the old.
watch(
  () => calib.bestParams.value,
  (best) => {
    if (best && Object.keys(best).length) {
      savedRuns.setVirtualRun({
        prefix: BEST_FIT_PREFIX,
        title: 'Latest calibration best fit',
        params: best,
        load: loadBestFitRun,
      })
    } else {
      savedRuns.removeVirtualRun(BEST_FIT_PREFIX)
    }
  },
  { immediate: true },
)

// Tick / untick a saved run: loads its traces on first show.
async function onToggleSavedRun(prefix) {
  await savedRuns.toggle(prefix)
  if (savedRuns.error.value) {
    sim.setError(savedRuns.error.value)
    savedRuns.error.value = ''
  }
}

// "Reset to saved" -> browse for a .npy/.csv -> apply onto the sliders.
async function onPickSavedParams(path) {
  savedParamsBrowserOpen.value = false
  if (!path) return
  try {
    const { values } = await loadParams(path, sliders.order.value)
    sliders.applyValues(values)
    runSimulation()
  } catch (e) {
    sim.setError(errorMessage(e))
  }
}

/**
 * Re-read the open workflow after an editor's save, in the background: the file saved may be
 * one a step names, which CA then reports stale, and the Workflow view would keep its tick.
 *
 * @param {Object} data - What the save answered; an editor's save holds `saved_path`.
 * @returns {void}
 */
function refreshWorkflowAfterSave(data) {
  if (data?.saved_path && wf.loaded.value) wf.refresh()
}

function onParamsLoaded(data) {
  refreshWorkflowAfterSave(data)
  paramsForId.importParams(data.params, data.filename)
  // Keep the raw entries (with param_type) + filename for the Edit dialog.
  loadedParamsRaw.value = data.params
  loadedParamsFilename.value = data.filename
  loadedParamsDropped.value = data.dropped || null
  applyBaselines(data.baselines)
}

/**
 * Apply the params editor's baseline column (#350), after importParams has
 * rebuilt the sliders.
 *
 * A calibrated parameter's baseline is where its slider starts, so it goes
 * through applyValues (which clamps it into the slider's range). One that is not
 * calibrated has no slider, so it becomes a fixed value the solver is given --
 * without which editing a non-calibrated parameter would change nothing at all,
 * which is the gap this closes.
 *
 * Only called with what the editor sends; a params file loaded from disk carries
 * no baselines and leaves both untouched.
 */
function applyBaselines(baselines) {
  if (!baselines || typeof baselines !== 'object') return
  sliders.clearFixedValues()
  sliders.applyValues(baselines)
  for (const [qname, value] of Object.entries(baselines)) {
    // setFixedValue ignores a qname that has a slider, so the two halves cannot
    // both claim the same parameter.
    sliders.setFixedValue(qname, value)
  }
}

function onObsDataLoaded(payload) {
  refreshWorkflowAfterSave(payload)
  obs.setObsData(payload)
  if (payload?.filename) {
    loadedObsFilename.value = payload.filename
    loadedObsDropped.value = payload.dropped || null
  }
  // The experiment grouping changes with the obs_data, so per-experiment added
  // plots no longer have a stable home — nor do the cell keys that overlaid
  // variables (#196) hang off.
  extraPlots.value = []
  plotVars.value = {}
  // The groups are about to be rebuilt, and a solver figure hangs off one of them.
  sim.clearSolverPlots()
}

let timer = null
function scheduleRun() {
  if (!canRun.value) return
  // a step opened on its saved results, until something is changed (liveHold)
  if (liveRunHeld()) return
  clearTimeout(timer)
  // Drop any pending or in-flight gradient first: the parameters it is about
  // have just changed, and left running it would hold the engine while the user
  // waits for the plot (#188).
  cancelCostSensitivity()
  timer = setTimeout(runSimulation, 300)
}

/**
 * Run the model at `params` and return the raw result, without touching the
 * displayed run. Shared with runSimulation so an overlay (the best fit, #126)
 * is produced exactly the way the live trace is — same outputs, same protocol —
 * instead of by a second, drifting copy of these rules.
 *
 * Returns null when there is nothing runnable (no model, or no protocol to run
 * it over): the caller keeps whatever it already had rather than showing the
 * result of a run that could not describe anything.
 */
async function runWithParams(params, { allOutputs = false } = {}) {
  if (!canRun.value) return null
  // `allOutputs` widens the request to every plottable variable. A live run asks
  // only for what is on screen, because every slider drag pays for it — but a
  // saved run has to answer plots that do not exist yet (#148).
  const everything = allOutputs ? plottableVariables.value : []
  const outputs = [
    ...new Set([
      ...obs.plotVariables.value.map((v) => v.qname),
      ...extraOutputNames.value,
      ...everything,
    ]),
  ]
  const data = await runProtocol(model.modelId.value, params, {
    outputs,
    workingDir: workingDir.value.trim() || undefined,
  })
  return { experiments: data.experiments }
}

async function runSimulation() {
  // Nothing to run, or no window to run it over — see `canRun`. Silent on
  // purpose: the top bar already says what is missing, and a failed request or a
  // spinner left turning would present it as a fault instead.
  if (!canRun.value) return
  // a live run replaces a step's saved results in the plots
  releaseLiveHold()
  sim.setRunning()
  const started = performance.now()
  // The parameters this run is about, for the em cost beside it to be checked
  // against (#333): two costs of two different points are not a comparison.
  const at = paramSignature()
  // a run at the values the step opened at is kept for it (taken now: another step may open meanwhile)
  const kept = runStep?.sig === stepRunSig() ? runStep : null
  try {
    // Protocol run: pre_times/sim_times come from the obs_data protocol_info,
    // the one place the run window is stated. Request the obs-referenced
    // variables plus any user-added plots, keep every experiment, and render one
    // plot per (experiment, variable).
    const outputs = liveOutputs()
    const data = await runProtocol(model.modelId.value, sliders.paramDict.value, {
      outputs,
      workingDir: workingDir.value.trim() || undefined,
    })
    backendFallback.value = data.backend_fallback ?? null
    sim.setExperiments(
      data.experiments,
      data.warnings,
      performance.now() - started,
      data.cost ?? null,
      // Figures the solver drew for this run, if it draws any (an external
      // python model's extra_plots()). A protocol run's payload is not handed
      // to the store wholesale, so they travel as an argument like the cost.
      data.solver_plots ?? [],
    )
    lastRunAt.value = at
    stepRuns.remember(kept?.view, kept?.sig, {
      experiments: data.experiments, warnings: data.warnings, cost: data.cost ?? null })
    // Only once the plot the user is watching is on screen, and only if they
    // asked for it (#188).
    scheduleCostSensitivity()
  } catch (e) {
    const stopped = liveRunStopped(e)
    // A newer run took over: it owns the status bar now.
    if (stopped === 'superseded') return
    if (stopped === 'cancelled') sim.setCancelled()
    else sim.setError(errorMessage(e))
  }
}

// Why the last Cancel could not stop the run (an in-process run), shown beside it.
const cancelNote = ref('')
watch(
  () => sim.status.value,
  (s) => {
    if (s !== 'running') cancelNote.value = ''
  },
)
async function cancelSimulation() {
  try {
    const res = await cancelLiveRun()
    cancelNote.value = res?.cancelled ? '' : res?.reason || ''
  } catch (e) {
    cancelNote.value = errorMessage(e)
  }
}

/**
 * Image cells for the figures the solver drew for the last run (#Workstream D).
 *
 * These are not built from a series and have no axes, units or overlays of their
 * own, so they carry `kind: 'image'` and the cell `v-for` renders them with
 * ImagePanel instead of PlotPanel. They are appended after the model's own plots
 * — and, on a protocol run, to the last experiment group — because a figure is
 * about the whole run rather than about any one experiment, so it reads last
 * wherever the groups came from.
 */
const solverPlotCells = computed(() =>
  (sim.solverPlots.value ?? []).map((p, i) => ({
    key: `solver:${p.index ?? i}`,
    kind: 'image',
    title: p.title || `Solver plot ${p.index ?? i}`,
    url: p.url,
  })),
)

// The data_items as the plots draw them: each carrying the backend's model value
// of its feature (`model_value`), which is what the displayed cost scores, and a
// constant the plot_types libcuflynx draws it with, its default included (Q-0383).
const itemPlotTypes = computed(() => resolvePlotTypes(obs.obsData.value))
const plotDataItems = computed(() => {
  const items = obs.obsData.value?.data_items ?? []
  return attachModelValues(items, currentCost.value, items).map((d, i) =>
    d?.data_type === 'constant' ? { ...d, plot_type: itemPlotTypes.value[i] } : d)
})

// The pooled figures of a run. A null params_to_change entry is drawn at the value the run had in that sub-experiment,
// else at the model's: the slider's when it has one.
const pooledCellsFor = (experiments) =>
  pooledCells(obs.obsData.value, plotDataItems.value, experiments, {
    units: modelUnits.value,
    modelValue: (qname) =>
      sliders.paramDict.value[qname] ?? model.variables.value.initial_values?.[qname] ?? null,
  })

// Experiment e's scalar observables that no trace draws, one figure each: target ± std beside the model (#8).
const metricCellsFor = (e) => metricCells(plotDataItems.value, e, obs.obsData.value, modelUnits.value)

// Plots grouped by experiment: each group has a heading naming its data and its
// plot cells. A protocol run shows every experiment, one plot per (experiment,
// variable); each trace carries the experiment's controlled (params_to_change)
// inputs as a collapsed strip and its phases as shading (T-1065). The pooled
// figures of data items come first (lib/dataItemPlots), in no experiment's group.
const plotGroups = computed(() => {
  if (obs.hasProtocol.value && sim.experiments.value.length) {
    const vars = obs.plotVariables.value
    const labels = obs.experimentLabels.value
    const pi = obs.obsData.value?.protocol_info
    const allItems = plotDataItems.value
    const itemPlots = pooledCellsFor(sim.experiments.value)
    const predictionVars = new Set(
      (obs.predictionItems.value ?? []).map((p) => (p.operands ?? [])[0]).filter(Boolean),
    )
    const groups = sim.experiments.value.map((exp, e) => {
      const cells = []
      // On the trace's own time axis, which need not start at 0.
      const x0 = exp.time?.[0] ?? 0
      const controls = controlledSeries(pi, e, x0)
      const controlSummary = controlledSummary(pi, e, { units: modelUnits.value, x0 })
      const phases = phaseSpans(pi, e, { units: modelUnits.value, x0 })
      for (const v of vars) {
        const qnames = v.qnames ?? [v.qname]
        // The whole group's qnames: one trace can be named by several (#347).
        const drawn = overlayItemsFor({ data_items: allItems }, e, qnames)
        const overlays = drawn.filter(isOnTrace)
        const isPrediction = qnames.some((q) => predictionVars.has(q))
        if (!keepsTimeCourse(drawn.length, overlays.length, isPrediction)) continue
        cells.push({
          key: `${e}:${v.qname}`,
          title: v.label,
          varLabel: v.label,
          yUnit: unitForVars(modelUnits.value, [v.qname]),
          simResult: { time: exp.time, outputs: { [v.qname]: exp.outputs?.[v.qname] ?? [] } },
          savedSeries: savedRuns.seriesFor(v.qname, e),
          controls,
          controlSummary,
          phases,
          // This experiment's sub-experiment durations, so a constant's line is
          // drawn only across the one its operation reduced (#347).
          subexpTimes: (pi?.sim_times ?? [])[e] ?? [],
          dataItems: attachOutputSeries(overlays, exp.output_series, allItems),
        })
      }
      cells.push(...extraCellsFor(`exp${e}`, exp.time, exp.outputs, e))
      const named = labels[e] ? `Experiment ${e}: ${labels[e]}` : `Experiment ${e}`
      // The fitted targets' sources: a not-fitted term (sigma 1e15) names no data.
      const fitted = (obs.obsData.value?.data_items ?? [])
        .filter((d) => Number(d.experiment_idx ?? 0) === e && isFitted(d))
      const label = dataTitle(named, fitted)
      return {
        key: `exp${e}`,
        expIdx: e,
        label,
        cells: [...cells.map((c) => withUserVars(c, exp.outputs, e)), ...metricCellsFor(e)],
      }
    })
    // One run, one set of figures: they go on the last group so they appear once,
    // at the end, rather than repeated under every experiment.
    if (groups.length && solverPlotCells.value.length) {
      groups[groups.length - 1].cells.push(...solverPlotCells.value)
    }
    if (itemPlots.length) {
      // Not an experiment's: "Add plot" has no outputs to draw here.
      groups.unshift({ key: 'data-items', expIdx: 0, label: 'Data items', noAdd: true, cells: itemPlots })
    }
    return groups
  }
  // Data-only obs_data: one group, no heading, one plot per referenced variable.
  if (obs.hasObsData.value && obs.plotVariables.value.length && sim.result.value) {
    const out = sim.result.value.outputs ?? {}
    const allItems = plotDataItems.value
    const cells = obs.plotVariables.value.map((v) => ({
      key: v.qname,
      title: v.label,
      varLabel: v.label,
      yUnit: unitForVars(modelUnits.value, [v.qname]),
      simResult: { time: sim.result.value.time, outputs: { [v.qname]: out[v.qname] ?? [] } },
      savedSeries: savedRuns.seriesFor(v.qname),
      dataItems: attachOutputSeries(
        overlayItemsFor({ data_items: allItems }, 0, v.qnames ?? [v.qname]).filter(isOnTrace),
        sim.result.value.output_series,
        allItems,
      ),
    }))
    cells.push(...pooledCellsFor([sim.result.value]))
    cells.push(...extraCellsFor('data-only', sim.result.value.time, out))
    cells.push(...metricCellsFor(0))
    return [
      {
        key: 'data-only',
        expIdx: 0,
        label: '',
        cells: [...cells.map((c) => withUserVars(c, out)), ...solverPlotCells.value],
      },
    ]
  }
  // Plain manual run: one combined plot of all returned outputs, with any
  // user-added variables split out into their own plots (and excluded here).
  if (sim.result.value) {
    const out = sim.result.value.outputs ?? {}
    const extraNames = new Set(
      extraPlots.value.filter((p) => p.groupKey === 'single').map((p) => p.qname),
    )
    const mainOutputs = Object.fromEntries(
      Object.entries(out).filter(([k]) => !extraNames.has(k)),
    )
    const cells = [
      {
        key: 'single',
        title: model.name.value ?? '',
        varLabel: '',
        // Combined plot: only annotated when every trace shares one unit.
        yUnit: unitForVars(modelUnits.value, Object.keys(mainOutputs)),
        simResult: { time: sim.result.value.time, outputs: mainOutputs },
        // The combined cell draws several variables, so it takes each shown
        // run's trace for every one of them.
        savedSeries: Object.keys(mainOutputs).flatMap((q) => savedRuns.seriesFor(q)),
        dataItems: [],
      },
    ]
    cells.push(...extraCellsFor('single', sim.result.value.time, out))
    return [
      {
        key: 'single',
        expIdx: 0,
        label: '',
        cells: [...cells.map((c) => withUserVars(c, out)), ...solverPlotCells.value],
      },
    ]
  }
  return []
})

// Drop widths for cells that are gone: a removed plot must not go on holding the
// maximum and padding everything else out to a width nothing needs any more.
watch(
  () => plotGroups.value.flatMap((g) => g.cells.map((c) => c.key)),
  (keys) => {
    const alive = new Set(keys)
    for (const key of Object.keys(axisAlign.widths)) {
      if (!alive.has(key)) axisAlign.forget(key)
    }
  },
)

// Auto-run is the only way to run: moving a slider re-runs, and so does changing
// the study it is a slider of. There is no Run button and no t₁/pre to key on —
// the window is the protocol's, so a new (or re-edited, which re-uploads and
// replaces) obs_data is what changes it.
// With Emulator only on (#361) a slider move redraws the emulator's features (refreshEmulatorFeatures) and
// leaves the model to the Run full model button; turning it off catches the model up.
watch(
  () => ({ ...sliders.paramDict.value }),
  () => {
    if (!emu.emulatorOnly.value) scheduleRun()
  },
  { deep: true },
)
watch(
  () => emu.emulatorOnly.value,
  (on) => {
    if (!on) scheduleRun()
  },
)
watch(() => obs.obsData.value, scheduleRun)
</script>

<template>
  <!-- Dropping a study anywhere is only a feature if the page says so while the
       file is in the air; otherwise it reads as a thing that might work. -->
  <div v-if="draggingFile" class="page-drop-veil" data-testid="page-drop-veil">
    <div class="page-drop-card">
      <i class="pi pi-inbox" />
      <strong>Drop a .omex study or a .zip of a working dir anywhere</strong>
      <small>Models, obs_data and params_for_id go to their own boxes</small>
    </div>
  </div>
  <p v-if="dropHint" class="page-drop-hint" data-testid="page-drop-hint">
    {{ dropHint }}
    <button type="button" class="page-drop-dismiss" @click="dropHint = ''">Dismiss</button>
  </p>
  <div class="layout">
    <header class="topbar">
      <h1>CUFLynx</h1>
      <span v-if="model.filePrefix.value" class="model-name">{{ model.filePrefix.value }}</span>
      <div class="spacer" />
      <!-- Shared Python interpreter for calibration / sensitivity / UQ runs.
           Not a <label>: two controls (Select + browse Button) would make label
           clicks forward to the button and hijack the dropdown. -->
      <!-- Cores every run uses unless a panel overrides them (Advanced settings). -->
      <label
        class="cores-bar"
        data-testid="cores-bar"
        :title="coresBarInvalid
          ? 'No MPI launcher for the selected interpreter: runs need 1 core, or an interpreter marked MPI ✓'
          : 'mpiexec -n N for every run; a panel can override it under Advanced settings'"
      >
        <span class="py-label">Cores</span>
        <InputNumber
          v-model="numCores"
          :min="1"
          :max="256"
          size="small"
          :invalid="coresBarInvalid"
          data-testid="cores-input"
        />
      </label>
      <!-- The solver every run uses (Settings): said here because it decides what a run is
           (which backends, which gradients, whether a model is regenerated), and it is
           otherwise only visible with the Settings dialog open. -->
      <button
        type="button"
        class="solver-chip"
        data-testid="solver-chip"
        :title="solverTitle"
        @click="settingsOpen = true"
      >
        <span class="py-label">Solver</span>
        <strong>{{ solver || '—' }}</strong>
      </button>
      <div class="python-bar" data-testid="python-bar">
        <span class="py-label" title="Interpreter/env used for calibration, sensitivity and UQ">
          Python
        </span>
        <Select
          :model-value="pythonPath"
          :options="pythonOptions"
          option-label="label"
          option-value="value"
          size="small"
          data-testid="python-select"
          @update:model-value="pythonPath = $event"
        >
          <template #value="{ value }">
            <span :title="value || 'Server default'">{{ shortPython(value) }}</span>
          </template>
        </Select>
        <Button
          icon="pi pi-folder-open"
          size="small"
          text
          title="Browse for a Python interpreter"
          data-testid="python-browse"
          @click="pythonBrowserOpen = true"
        />
        <span
          v-if="pythonNotReady"
          class="py-warn"
          data-testid="python-warning"
          :title="'Selected interpreter is missing: ' + pythonNotReady.join(', ')"
        >
          ⚠
        </span>
        <span
          v-if="pythonLibcellmlWarning"
          class="py-warn"
          data-testid="python-libcellml-warning"
          :title="pythonLibcellmlWarning"
        >
          ⚠ libCellML {{ selectedPython.libcellml_version }}
        </span>
        <span
          v-if="pythonMpi"
          class="py-mpi"
          :class="{ off: !pythonMpi.mpi }"
          data-testid="python-mpi"
          :title="pythonMpi.title"
        >
          {{ pythonMpi.label }}
        </span>
      </div>
      <Button
        icon="pi pi-cog"
        size="small"
        text
        title="Settings"
        data-testid="settings-open"
        @click="settingsOpen = true"
      />
      <!--
        No t₁/pre spinners and no Run button: the obs_data protocol says how long the
        run is, and every parameter change re-runs it. Without one there is nothing to
        run over, which is said here.
      -->
      <div
        v-if="!obs.hasProtocol.value && model.hasModel.value && !loadingStudy"
        class="protocol-summary no-protocol"
        data-testid="no-protocol"
      >
        Load an obs_data with a protocol_info to set the run window
      </div>
      <!--
        No auto-start: a 37-step overlay thrown over an empty app is a hijack.
        Until the tour has been seen once, the button pulses (three cycles, and
        nothing at all under prefers-reduced-motion) and says more in its
        tooltip. `tourSeen` is set on first start as well as on skip/finish, so
        it asks exactly once.
      -->
      <Button
        icon="pi pi-question-circle"
        label="Tutorial"
        size="small"
        text
        :class="{ 'tour-pulse': !tourSeen }"
        :title="
          tourSeen
            ? 'Guided tour'
            : 'Guided tour: how to get from nothing to a calibrated model'
        "
        data-testid="tour-start"
        @click="startTour"
      />
    </header>

    <main
      class="columns"
      :class="{ 'rhs-dragging': rhsDragging, 'lhs-dragging': lhsDragging }"
      :style="{ gridTemplateColumns: `${lhsWidth}px 1fr ${rhsWidth}px` }"
    >
      <aside class="col col-left" :class="{ collapsed: lhsCollapsed }" data-testid="lhs-column">
        <div
          class="lhs-divider"
          :class="{ collapsed: lhsCollapsed }"
          data-testid="lhs-handle"
          role="separator"
          aria-orientation="vertical"
          :aria-label="lhsCollapsed ? 'Drag to show the left panel' : 'Drag to resize or hide the left panel'"
          :title="lhsCollapsed ? 'Drag right to show the left panel (double-click to restore)' : 'Drag to resize; drag fully left to hide'"
          @mousedown="startLhsDrag"
          @dblclick="restoreLhs"
        >
          <span class="rhs-grip" />
        </div>
        <div class="lhs-content">
        <div class="left-tabs">
          <button
            class="left-tab"
            :class="{ active: leftTab === 'params' }"
            data-testid="tab-params"
            @click="leftTab = 'params'"
          >
            Parameters
          </button>
          <!-- The Step tab. Outside the Workflow view its menu chooses the analysis;
               in the view it has none: it is the kind of the step selected in the workflow. -->
          <div
            class="left-tab left-tab-kind"
            :class="{ active: leftTab !== 'params' }"
            data-testid="tab-kind"
            @click="openAnalysisTab"
          >
            <span v-if="workflowOpen" data-testid="tab-kind-name">{{ stepTab.name }}</span>
            <select
              v-else
              class="left-tab-select"
              aria-label="Step"
              data-testid="tab-kind-select"
              :value="analysisKind"
              @change="leftTab = $event.target.value"
            >
              <!-- Surrogate deliberately unmarked when no emulator can be trained: it is
                   optional, so not having one is not a fault; the hover names what to
                   install, and the panel says it in full. -->
              <option
                v-for="t in ANALYSIS_TABS"
                :key="t"
                :value="t"
                :data-testid="`kind-${t}`"
                :title="t === 'emulator' && emuUnavailable ? emuUnavailableTitle : null"
              >{{ WORKFLOW_TAB_NAMES[t] }}{{ analysisRunning[t] ? ' (running)' : '' }}</option>
            </select>
            <span
              v-if="runningAnalyses.length"
              class="tab-dot"
              :title="`${runningAnalyses.join(', ')} running`"
            />
            <!-- green: the emulator is what the other analyses evaluate, which has to be
                 visible whichever analysis is open -->
            <span
              v-else-if="emu.useEmulator.value"
              class="tab-dot tab-dot-on"
              title="analyses are using the emulator"
            />
          </div>
        </div>

        <!-- capped and scrolling on its own, so the settings below always keep room -->
        <div v-if="stepJobNotices.length" class="step-job-notices" data-testid="step-job-notices">
          <Message
            v-for="(notice, i) in stepJobNotices"
            :key="i"
            severity="warn"
            :closable="false"
            data-testid="step-job-notice"
          >
            {{ notice }}
          </Message>
        </div>
        <div v-if="unsavedOpen" class="step-unsaved" data-testid="step-unsaved">
          <span>{{ unsavedOpen.draft
            ? `${unsavedOpen.id} is not in the workflow yet: running it from this tab adds it.`
            : `Unsaved settings: ${unsavedOpen.id} gets them when it runs.` }}</span>
          <Button
            label="Discard"
            size="small"
            text
            :title="unsavedOpen.draft ? 'Forget the analysis chosen for this new step and its settings'
              : `Show the settings ${unsavedOpen.id} has in the workflow again`"
            data-testid="step-unsaved-discard"
            @click="discardKept(unsavedOpen.id)"
          />
        </div>
        <div
          v-if="leftTab !== 'params' && analysisEmpty"
          class="left-pane left-pane-empty"
          data-testid="tab-kind-empty"
        >
          {{ stepTab.kind ? `A ${stepTab.name.toLowerCase()} step is set up in the workflow, not here.`
            : 'Select a step in the workflow to see its settings.' }}
        </div>
        <div v-show="leftTab === 'params'" class="left-pane left-pane-scroll">
          <ControlPanel
            :sliders="sliders.sliders"
            :holding="!!loadingStudy"
            :has-best-fit="hasBestFit && !loadingStudy"
            :has-uq-median="hasUqMedian && !loadingStudy"
            @update="onSliderUpdate"
            @remove="({ qname }) => sliders.removeSlider(qname)"
            @reset-init="onResetInit"
            @reset-best="onResetBest"
            @reset-uq-median="onResetUqMedian"
            :saved-runs="savedRuns.items.value"
            @save-current="saveParamsOpen = true"
            @reset-saved="savedParamsBrowserOpen = true"
            @toggle-saved="onToggleSavedRun"
            :emulator-available="emu.canUse.value"
            v-model:emulator-only="emu.emulatorOnly.value"
            @run-full="runSimulation"
          />
        </div>
        <div v-show="leftTab === 'emulator' && !analysisEmpty" class="left-pane left-pane-scroll">
          <EmulatorPanel
            ref="emulatorPanel"
            v-bind="panelStepProps('emulator')"
            v-model="emu.useEmulator.value"
            :defaults="emuDefaults"
            :can-run="canCalibrate"
            :mpiexec-available="mpiexecAvailable"
            :global-cores="numCores || 1"
            :lines="emu.lines.value"
            :state="emu.state.value"
            :error="emu.error.value"
            :metadata="emu.metadata.value"
            :features="emu.features.value"
            :reusable="emu.reusable.value"
            :prediction-feature-count="predictionFeatureCount"
            :choices="emu.choices.value"
            :emulator-dir="emu.emulatorDir.value"
            :chosen="emu.chosen.value"
            @run="onTrainEmulator"
            @change="(s) => (emuSettings = s)"
            @select-bundle="onSelectEmulatorBundle"
            @cancel="emu.cancel()"
          />
        </div>
        <div v-show="leftTab === 'ia' && !analysisEmpty" class="left-pane left-pane-scroll">
          <IAPanel
            ref="iaPanel"
            v-bind="panelStepProps('ia')"
            :defaults="iaDefaults"
            :sobol-runs="sobolRuns"
            :can-run="canCalibrate"
            :reduction-state="reduction.state.value"
            :reduction-lines="reduction.lines.value"
            :reduction-error="reduction.error.value"
            :reduction="reduction.reduction.value"
            :ia-state="iaJob.state.value"
            :ia-lines="iaJob.lines.value"
            :ia-error="iaJob.error.value"
            :ia-params="iaJob.params.value"
            :ia-profiles="iaJob.profiles.value"
            @run-reduction="onRunReduction"
            @cancel-reduction="reduction.cancel()"
            @refresh-runs="refreshSobolRuns"
            @run-ia="onRunIA"
            @cancel-ia="iaJob.cancel()"
          />
        </div>
        <div v-show="leftTab === 'sensitivity' && !analysisEmpty" class="left-pane left-pane-scroll">
          <SensitivityPanel
            ref="sensitivityPanel"
            v-bind="panelStepProps('sensitivity')"
            :defaults="saDefaults"
            :can-run="canCalibrate"
            :mpiexec-available="mpiexecAvailable"
            :global-cores="numCores || 1"
            :ad-available="adAvailable"
            :gradient-sources="localGradientSources"
            :prediction-feature-count="predictionFeatureCount"
            :lines="sa.lines.value"
            :state="sa.state.value"
            :error="sa.error.value"
            @run="onRunSensitivity"
            @change="(s) => (saSettings = s)"
            @cancel="sa.cancel()"
          />
        </div>
        <div v-show="leftTab === 'calibration' && !analysisEmpty" class="left-pane left-pane-scroll">
          <CalibrationPanel
            ref="calibrationPanel"
            v-bind="panelStepProps('calibration')"
            :defaults="calibDefaults"
            :can-run="canCalibrate"
            :fits="calibrationFits"
            :mpiexec-available="mpiexecAvailable"
            :global-cores="numCores || 1"
            :ad-available="adAvailable"
            :gradient-sources="gradientSources"
            :lines="calib.lines.value"
            :state="calib.state.value"
            :cost="calib.cost.value"
            :error="calib.error.value"
            :calibrated-model-url="calib.calibratedModelUrl.value"
            @run="onRunCalibration"
            @change="(s) => (calibSettings = s)"
            @cancel="calib.cancel()"
          />
        </div>
        <div v-show="leftTab === 'uq' && !analysisEmpty" class="left-pane left-pane-scroll">
          <UQPanel
            ref="uqPanel"
            v-bind="panelStepProps('uq')"
            :defaults="uqDefaults"
            :can-run="canCalibrate"
            :mpiexec-available="mpiexecAvailable"
            :global-cores="numCores || 1"
            :lines="uq.lines.value"
            :state="uq.state.value"
            :error="uq.error.value"
            @run="onRunUQ"
            @change="(s) => (uqSettings = s)"
            @cancel="uq.cancel()"
          />
        </div>
        </div>
      </aside>

      <section class="col col-center" :class="{ 'wf-open': workflowLevel === 'chart' }">
        <WorkflowBar
          :name="wf.name.value"
          :loaded="wf.loaded.value"
          :level="workflowLevel"
          :step="workflowLevel === 'step' ? workflowStep : null"
          :parts="workflowLevel === 'step' ? workflowStepParts : []"
          :part="workflowParts[workflowStep] ?? null"
          :shared-cost="wf.view.value?.shared_fit?.best_cost ?? null"
          @part="onOpenWorkflowPart"
          @enter="workflowOpen = true"
          @step-view="onStepView"
          @back="workflowLevel = 'chart'"
          @details="onWorkflowStepDetails"
        />
        <WorkflowMiniMap
          v-if="workflowLevel === 'step'"
          :steps="workflowFileSteps"
          :states="workflowStates"
          :current="workflowStep"
          :layout="wf.described.value?.layout ?? null"
          @open="onOpenWorkflowStep"
        />
        <!-- a refused or failed run started here: the Workflow view shows the same message -->
        <Message
          v-if="workflowLevel === 'step' && wf.jobError.value"
          severity="error"
          :closable="false"
          class="warn-banner"
          data-testid="step-view-job-error"
        >
          {{ wf.jobError.value }}
        </Message>
        <WorkflowView
          v-if="workflowLevel === 'chart'"
          :inspect="workflowInspect"
          :workflows="wf.workflows.value"
          :open-path="wf.loaded.value ? (wf.described.value?.path ?? null) : null"
          :target="wf.target.value"
          :study-model="model.filePrefix.value"
          :steps="workflowFileSteps"
          :details="workflowDetails"
          :states="workflowStates"
          :results="workflowResults"
          :workflow-target="wf.described.value?.workflow?.target ?? null"
          :figures="wf.described.value?.workflow?.external_figures ?? []"
          :origins="wf.described.value?.value_origins ?? null"
          :rename-step="renameWorkflowStepKept"
          :kept="keptPanels"
          :save-step-settings="(step, s) => wf.saveStepSettings(step, s)"
          :save-shared-fit="(form) => wf.saveSharedFit(form)"
          :calibration-defaults="calibDefaults"
          :gradient-sources="gradientSources"
          :ad-available="adAvailable"
          :read-step-input="getWorkflowStepInput"
          :copy-step="(step) => wf.copyStep(step)"
          :layout="wf.described.value?.layout ?? null"
          :link-kinds="wf.described.value?.link_kinds ?? {}"
          :fixed-parameters="!!wf.described.value?.fixed_parameters"
          :fixed-all="!!wf.described.value?.fixed_all"
          :editor="workflowEditor"
          :step-kinds="wf.described.value?.step_kinds ?? []"
          :draft-panels="Object.keys(PANEL_REFS)"
          :simulation-draft="simulationDraft"
          :reduction-draft="reductionDraft"
          :study-has-params="!!loadedParamsFilename"
          :manual-reduction="!!wf.described.value?.manual_reduction"
          :study-has-obs="!!loadedObsFilename"
          :study-obs-data="loadedObsFilename ?? ''"
          :parameters-offered="model.variables.value.params ?? []"
          :editing="workflowSummary.mode !== 'new_workflow' ? workflowSummary.step : null"
          :run-tab="WORKFLOW_TAB_NAMES[leftTab] ?? 'Calibration'"
          :next-run-new="workflowSummary.mode === 'new_workflow' || (workflowSummary.mode === 'new_step' && !workflowSummary.step)"
          :pending-delete="wf.pendingDelete.value"
          :busy="wf.busy.value"
          :activity="workflowActivityLabel"
          :opening="!!wf.opening.value"
          :running="wf.running.value"
          :described="wf.described.value"
          :tabs="wf.tabs.value"
          :selected="wf.selected.value"
          :view="wf.view.value"
          :job-state="wf.jobState.value"
          :current-step="wf.currentStep.value"
          :job-states="wf.jobStates.value"
          :job-error="wf.jobError.value"
          :job-notices="wf.jobNotices.value"
          :lines="wf.lines.value"
          :error="wf.error.value"
          :offered="wf.offered.value"
          :updated="wf.updated.value"
          :unset="wf.unset.value"
          :warm-up="wf.warmUp.value"
          :working-dir="workingDir"
          :module-library-dirs="moduleLibraryDirs"
          :pinned-module-library="pinnedModuleLibrary"
          :mpiexec-available="mpiexecAvailable"
          :global-cores="numCores || 1"
          :provenance="wf.provenance.value"
          @open-workflow="(path) => onOpenWorkflow({ path })"
          @new-workflow="wf.newWorkflow()"
          @cancel-new-workflow="wf.useDefault()"
          @new-step="onNewWorkflowStep"
          @new-step-instead="wf.newStep(PANEL_KINDS[leftTab] ?? 'calibration')"
          @draft-action="onWorkflowDraftAction"
          @configure-step="onConfigureStep"
          @discard-kept="discardKept"
          @simulation-made="onSimulationMade"
          @edit-obs-data="openObsDataEditor"
          @reduction-made="onReductionMade"
          @select-step="onSelectWorkflowStep"
          @pick="onPickWorkflowStep"
          @open-step="onOpenWorkflowStep"
          @delete-step="(id) => wf.deleteStep(id)"
          @confirm-delete="wf.confirmDelete()"
          @cancel-delete="wf.cancelDelete()"
          @move-step="({ step, index }) => wf.moveStep(step, index)"
          @open-step-view="onOpenStepTab"
          @open="onOpenWorkflow"
          @update-offered="onUpdateOfferedWorkflow"
          @select="onOpenStepTab"
          @run="onRunWorkflow"
          @cancel="wf.cancel()"
          @open-settings="settingsOpen = true"
          @edit-input="onEditStepInput"
          @pick-input="onPickStepInput"
          @build-tabs="(everything) => wf.buildTabs(everything)"
        />
        <WorkflowStepConfigure
          :box="configureBox"
          :form-props="configureFormProps"
          :inputs="configureInputs"
          :arrows="configureArrows"
          :save="saveConfigured"
          :busy="wf.busy.value || wf.running.value"
          @close="configureBox = null"
          @open-tab="onConfigureOpenTab"
          @change-input="onConfigureChangeInput"
          @edit-input="onConfigureEditInput"
          :fit-choices="configureFitChoices"
        />
        <EditObsDataDialog
            v-if="stepEditor"
            :visible="!!stepEditor"
            :document="stepEditor.document"
            :preselect="stepEditor.preselect"
            :save="saveStepObsData"
            :model-variables="stepEditor.variables"
            :header="`obs_data of step ${stepEditor.stepId}`"
            hint="This step's own obs_data, naming the target's instances. Saving writes it and
              opens the step again; it and every step after it rerun."
            data-testid="workflow-step-obs"
            @saved="onStepObsSaved"
            @update:visible="(v) => { if (!v) stepEditor = null }"
          />
        <div class="left-tabs center-tabs" data-testid="center-tabs">
          <button
            class="left-tab"
            :class="{ active: centerTab === 'plots' && workflowLevel !== 'chart' }"
            data-testid="tab-plots"
            @click="centerTab = 'plots'"
          >
            Output plots
          </button>
          <button
            class="left-tab"
            :class="{ active: centerTab === 'progress' && workflowLevel !== 'chart' }"
            data-testid="tab-progress"
            @click="centerTab = 'progress'"
          >
            Progress
            <span
              v-if="calib.running.value"
              class="tab-dot"
              title="calibration running"
            />
          </button>
          <button
            class="left-tab"
            :class="{ active: centerTab === 'analysis' && workflowLevel !== 'chart' }"
            data-testid="tab-analysis"
            @click="centerTab = 'analysis'"
          >
            Analysis
            <span
              v-if="sa.running.value"
              class="tab-dot"
              title="sensitivity running"
            />
          </button>
        </div>

        <Message
          v-if="!cppCompiler.present"
          severity="warn"
          :closable="false"
          class="warn-banner"
          data-testid="no-compiler-warning"
        >
          <strong>No C compiler found — the Myokit CVODE solver is unavailable.</strong>
          Myokit compiles each model to a native extension when it runs. Everything
          else still works: switch the backend in <strong>Settings</strong> to
          <em>{{ compilerAlternatives }}</em> — neither needs a compiler.
          <details v-if="cppCompiler.hint">
            <summary>To enable CVODE_myokit, install a C compiler</summary>
            <pre class="compiler-hint">{{ cppCompiler.hint }}</pre>
          </details>
        </Message>

        <Message
          v-if="pointNotice"
          severity="info"
          closable
          class="warn-banner"
          data-testid="point-notice"
          @close="pointNotice = null"
        >
          {{ pointNotice.text }}
          <template v-if="pointNotice.unmatched.length">
            Not set (no slider): {{ pointNotice.unmatched.join(', ') }}.
          </template>
          <Button
            v-if="centerTab !== 'plots'"
            label="Show output plots"
            text
            size="small"
            data-testid="point-notice-plots"
            @click="centerTab = 'plots'"
          />
        </Message>

        <Message
          v-if="warmupWarning && warmupWarning.modelId === model.modelId.value"
          severity="warn"
          :closable="false"
          class="warn-banner"
          data-testid="warmup-warning"
        >
          {{ warmupWarning.text }}
        </Message>

        <Message
          v-if="loadedOutputsWarnings.length"
          severity="warn"
          :closable="false"
          class="warn-banner"
          data-testid="outside-outputs-warning"
        >
          {{ loadedOutputsWarnings.join(' ') }}
        </Message>

        <!-- `plotsHeld`: v-memo leaves all of this as drawn until the step loading shows its own -->
        <div v-memo="plotsHeld ? ['held', centerTab] : [{}]" class="plots-area" :class="{ held: plotsHeld }">
        <Message
          v-if="centerTab === 'plots' && !savedView && sim.warnings.value.length"
          severity="warn"
          :closable="false"
          class="warn-banner"
          data-testid="sim-warning"
        >
          {{ sim.warnings.value.join(' ') }}
        </Message>
        <!--
          The cost of the current parameters, where the parameters are being
          changed (#159). Manual exploration had a picture and no number: you
          moved a slider, the trace moved, and whether it moved *towards* the
          data was left to the eye.
        -->
        <div
          v-if="centerTab === 'plots' && !savedView && currentCost"
          class="cost-line"
          data-testid="cost-line"
        >
          <span class="cost-label">cost</span>
          <span class="cost-value" data-testid="cost-value">{{ formatCost(currentCost.cost) }}</span>
          <!--
            The emulator's cost of the same parameters (#333). A calibration with
            the tick box on minimises *this* number while the plots showed the
            solver's, so the two disagreed with nothing on screen to say why. The
            gap is the surrogate's error, and it belongs where the question is
            asked.
          -->
          <template v-if="emCost">
            <span
              class="cost-label em-cost"
              :class="{ 'em-cost-stale': emCostStale }"
              data-testid="em-cost-label"
              :title="emCostStale ? emCostStaleTitle : emCostTitle"
            >
              em cost
            </span>
            <span
              class="cost-value em-cost"
              :class="{ 'em-cost-stale': emCostStale }"
              data-testid="em-cost-value"
              :data-stale="emCostStale ? 'true' : 'false'"
              :title="emCostStale ? emCostStaleTitle : emCostTitle"
            >
              {{ formatCost(emCost.cost) }}
            </span>
          </template>
          <!--
            The emulator is in use but could not be scored. Its predicted features
            still draw their dotted overlay, so saying nothing here leaves lines on
            the plot with no number beside them and no way to tell why.
          -->
          <span
            v-else-if="emCostWhy"
            class="cost-note em-cost-missing"
            data-testid="em-cost-unavailable"
            :title="emCostWhy"
          >
            no em cost — {{ emCostWhy }}
          </span>
          <span class="cost-note" data-testid="cost-note" :title="emCost ? emCostTitle : null">
            {{ costNote }}
            <template v-if="currentCost.incomplete">
              — not comparable with the calibration cost
            </template>
            <span v-if="currentCost.ca_why" data-testid="cost-ca-why">({{ currentCost.ca_why }})</span>
          </span>
          <!--
            Opt-in, and priced in the tooltip: a gradient is 2M+1 simulations
            every time the parameters settle, which is why it is not simply on.
          -->
          <button
            v-if="costSensAvailable"
            type="button"
            class="cost-pin"
            :class="{ on: costSensOn }"
            :aria-pressed="costSensOn"
            data-testid="cost-sens-toggle"
            :title="
              `show how sensitive the cost is to each parameter — costs ${2 * sliders.count.value + 1} extra simulations each time the parameters settle`
            "
            @click="costSensOn = !costSensOn"
          >
            cost sensitivities
          </button>
        </div>
        <CostSensitivityBar
          v-if="centerTab === 'plots' && costSensOn && costSensAvailable"
          :result="costSens"
          :status="costSensState"
          :error="costSensError"
          :labels="paramLabels"
        />
        <div
          v-show="centerTab === 'plots'"
          class="plot-groups"
          :class="{ 'has-maximized': effectiveMaximized }"
          data-testid="plot-groups"
        >
          <!-- a step opened on its saved results: no live run until one is asked for -->
          <div v-if="savedView" class="saved-view" data-testid="workflow-step-saved">
            <p>
              Showing {{ savedView }}'s saved results in Progress and Analysis. Simulate to run
              the model at these values.
            </p>
            <Button
              label="Simulate"
              icon="pi pi-play"
              size="small"
              data-testid="workflow-step-simulate"
              :disabled="!!loadingStudy"
              @click="onSimulateSavedStep"
            />
          </div>
          <template v-else>
          <section
            v-for="g in plotGroups"
            v-show="!effectiveMaximized || g.cells.some((c) => c.key === effectiveMaximized)"
            :key="g.key"
            class="exp-group"
            data-testid="exp-group"
          >
            <h2 v-if="g.label && !effectiveMaximized" class="exp-heading">{{ g.label }}</h2>
            <div
              class="plot-grid"
              :class="{ single: g.cells.length <= 1, maximized: !!effectiveMaximized }"
            >
              <template v-for="cell in g.cells" :key="cell.key">
              <!--
                A solver-drawn figure (external python `extra_plots()`) is a
                picture, not a series: same chrome, different body.
              -->
              <ImagePanel
                v-if="cell.kind === 'image'"
                v-show="!effectiveMaximized || effectiveMaximized === cell.key"
                class="plot-cell"
                data-testid="solver-plot-cell"
                :title="cell.title"
                :url="cell.url"
                maximizable
                :maximized="effectiveMaximized === cell.key"
                @toggle-maximize="toggleMaximizePlot(cell.key)"
              />
              <PlotPanel
                :unit-options="unitOptions"
                v-else
                v-show="!effectiveMaximized || effectiveMaximized === cell.key"
                class="plot-cell"
                :title="cell.title"
                :var-label="cell.varLabel"
                :y-unit="cell.yUnit ?? ''"
                :x-label="cell.xLabel || 'time'"
                :x-unit="cell.xUnit ?? timeUnitLabel"
                :controls="cell.controls ?? []"
                :control-summary="cell.controlSummary ?? ''"
                :phases="cell.phases ?? []"
                :sim-result="cell.simResult"
                :data-items="cell.dataItems"
                :feature-items="cell.featureItems ?? null"
                :feature-layout="cell.featureLayout ?? null"
                :emulator-features="emulatorFeatureMap"
                :saved-series="cell.savedSeries ?? []"
                :subexp-times="cell.subexpTimes ?? []"
                :removable="!!cell.removeId"
                :switchable="!!cell.xLabel && !cell.featureItems"
                :addable="!!cell.addable && plottableVariables.length > 0"
                :mixed-units="!!cell.mixedUnits"
                :align-width="alignsWithTime(cell) ? sharedAxisWidth : 0"
                @axis-width="(w) => onAxisWidth(cell, w)"
                maximizable
                :maximized="effectiveMaximized === cell.key"
                @toggle-maximize="toggleMaximizePlot(cell.key)"
                @remove="removeExtraPlot(cell.removeId)"
                @switch-axes="switchExtraPlotAxes(cell.removeId)"
                @add-variable="openPlotVars(cell)"
              />
              </template>
            </div>
            <div v-if="plottableVariables.length && !effectiveMaximized && !g.noAdd" class="add-plot-row">
              <Button
                label="Add plot"
                icon="pi pi-plus"
                text
                size="small"
                data-testid="add-plot-btn"
                @click="openAddPlot(g)"
              />
            </div>
          </section>
          <div
            v-if="plotGroups.length === 0 && sim.status.value === 'cancelled' && model.modelId.value"
            class="saved-view"
            data-testid="run-cancelled"
          >
            <p>The run was cancelled before it gave a result. Simulate to run the model at these values.</p>
            <Button
              label="Simulate"
              icon="pi pi-play"
              size="small"
              data-testid="run-cancelled-simulate"
              @click="runSimulation"
            />
          </div>
          <p v-else-if="plotGroups.length === 0" class="empty-hint">
            Upload a CellML model and run a simulation.
          </p>
          </template>
        </div>
        </div>
        <div v-show="centerTab === 'progress'" class="plot-groups">
          <ProgressPanel
            :cost-history="calib.costHistory.value"
            :param-names="calib.paramHistory.value.paramNames"
            :param-history="calib.paramHistory.value.generations"
            :start-costs="calib.startCosts.value"
            :start-params="calib.startParams.value"
            :grad-history="calib.gradHistory.value"
            :start-grads="calib.startGrads.value"
            :param-specs="paramsForId.paramSpecs.value"
            :uq-progress="uq.progress.value"
            :uq-running="uq.running.value"
            :uq-state="uq.state.value"
            :param-labels="paramLabels"
            :emulator-progress="emu.progress.value"
            :reduction-progress="reduction.progress.value"
            :reduction-sobol="reduction.sobolProgress.value"
            :profile-progress="iaJob.progress.value"
            :sensitivity-progress="sa.progress.value"
            :sensitivity-sobol="sa.sobolProgress.value"
            :workflow-run="workflowLevel === 'step' ? null : workflowRun"
            :workflow-step="workflowLevel === 'step' ? workflowStep
              : (wf.stepProgress.value?.step ?? null)"
            @set-params="onSetParamsFromPoint"
          />
        </div>
        <div v-show="centerTab === 'analysis'" class="plot-groups">
          <AnalysisPanel
            :focus="analysisFocus"
            :reduction="reduction.reduction.value"
            @adopt-reduction="onAdoptReduction"
            @set-params="onSetParamsFromPoint"
            :indices="sa.indices.value"
            :param-names="sa.paramNames.value"
            :output-names="sa.outputNames.value"
            :param-labels="paramLabels"
            :nominal="sa.nominal.value"
            :nominal-source="sa.nominalSource.value"
            :may-be-wrong="sa.mayBeWrong.value"
            :prediction-outputs="sa.predictionOutputs.value"
            :saved-results="sa.results.value"
            :selected-result-id="sa.selectedId.value"
            :percent-error="calib.percentError.value"
            :std-error="calib.stdError.value"
            :error-labels="calib.errorLabels.value"
            :error-scored="errorScored"
            :validation="calib.validation.value"
            :validation-note="validationNote"
            :current-cost="currentCost"
            :baseline-cost="activeBaseline"
            :uq-params="uq.params.value"
            :uq-method="uq.method.value"
            :uq-outside-bounds="uq.outsideBounds.value"
            :coverage="uq.coverage.value"
            :posterior-predictive="uq.posteriorPredictive.value"
            :observable-items="observableItems"
            :emulator-metadata="emu.metadata.value"
            :emulator-error-points="emu.errorPoints.value"
            :emulator-in-use="emu.useEmulator.value"
            :best-fit-model-cost="bestFitScores?.model ?? null"
            :best-fit-emulator-cost="bestFitScores?.emulator ?? null"
            :calibration-used-emulator="lastCalibrationUsedEmulator"
            :workflow-figures="workflowFigureList"
            :ia-profiles="iaJob.profiles.value"
            @select-result="sa.selectResult"
            @remove-result="sa.removeResult"
            @clear-results="sa.clearResults"
          />
        </div>
        <StatusBar
          :status="sim.status.value"
          :message="sim.message.value"
          :last-run-ms="sim.lastRunMs.value"
          :started-at="sim.startedAt.value"
          :cancel-note="cancelNote"
          :notice="backendFallbackNotice"
          :info="loadedOutputsSummary"
          :activity="workflowActivityLabel"
          :has-plots="plotGroups.length > 0"
          @cancel="cancelSimulation"
        />
      </section>

      <aside
        class="col col-right"
        :class="{ collapsed: rhsCollapsed }"
        data-testid="rhs-column"
      >
        <div
          class="rhs-divider"
          :class="{ collapsed: rhsCollapsed }"
          data-testid="rhs-handle"
          role="separator"
          aria-orientation="vertical"
          :aria-label="rhsCollapsed ? 'Drag to show the import panel' : 'Drag to resize or hide the import panel'"
          :title="rhsCollapsed ? 'Drag left to show the import panel (double-click to restore)' : 'Drag to resize; drag fully right to hide'"
          @mousedown="startRhsDrag"
          @dblclick="restoreRhs"
        >
          <span class="rhs-grip" />
        </div>
        <div class="rhs-content">
        <FileImport
          ref="fileImport"
          v-model:working-dir="workingDir"
          @load-working-dir="loadOutputsFromDirectory"
          :model-id="model.modelId.value"
          :phlynx-url="phlynxUrl"
          :current-params="loadedParamsRaw"
          :model-variables="model.variables.value"
          :model-name="model.name.value"
          :file-prefix="model.filePrefix.value"
          :needs-obs-data="needsObsData"
          :needs-params="needsParams"
          :loading="loadingStudy"
          :loaded-filename="loadedParamsFilename"
          :loaded-obs-filename="loadedObsFilename"
          :loaded-obs-dropped="loadedObsDropped"
          :loaded-params-dropped="loadedParamsDropped"
          :can-export="model.hasModel.value"
          :generated-model-format="generatedModelFormat"
          :model-format="model.modelFormat.value"
          :converted-from="model.convertedFrom.value"
          :param-values="sliders.paramDict.value"
          @model-loaded="onModelLoaded"
          @obs-data-loaded="onObsDataLoaded"
          @params-loaded="onParamsLoaded"
          @export-pipeline="onExportPipeline"
          @export-plotting="onExportPlotting"
        />
        <p v-if="exportNotice" class="export-notice" data-testid="export-notice">
          {{ exportNotice }}
        </p>
        <VariableList
          :variables="model.variables.value"
          :active-keys="Object.keys(sliders.sliders)"
          @add-slider="onAddSlider"
          @edit-symbols="variableMappingOpen = true"
        />
        </div>
      </aside>
    </main>

    <Dialog
      v-model:visible="settingsOpen"
      modal
      header="Settings"
      :style="{ width: '34rem' }"
      data-testid="settings-dialog"
    >
      <div class="settings-form">
        <label class="settings-row">
          <span class="settings-label">Colour scheme</span>
          <Select
            v-model="theme"
            :options="themeOptions"
            option-label="label"
            option-value="value"
            size="small"
            data-testid="theme-select"
          />
        </label>
        <div class="settings-row">
          <span
            class="settings-label"
            title="circulatory_autogen directory used for simulation / calibration / sensitivity / UQ"
          >
            CA dir
          </span>
          <span class="settings-input">
            <code class="ca-path" :title="caDir || '(default)'">{{ caDir || '(default)' }}</code>
            <Button
              icon="pi pi-folder-open"
              size="small"
              text
              title="Browse for the circulatory_autogen directory"
              data-testid="ca-browse"
              @click="caBrowserOpen = true"
            />
            <!--
              Without this the setting was a one-way door: the picker could only
              point somewhere, the saved value is re-applied at every launch, and
              there was no way back to the engine in the bundle short of editing
              config.json by hand. Only shown when one is set, so it is not an
              inert button on a default install.
            -->
            <Button
              v-if="caDir"
              icon="pi pi-replay"
              size="small"
              text
              title="Reset to shipped libCUFLynx"
              aria-label="Reset to shipped libCUFLynx"
              data-testid="ca-reset"
              @click="resetCaDir"
            />
            <span
              v-if="!caExists"
              class="py-warn"
              data-testid="ca-warning"
              :title="'circulatory_autogen not found at: ' + caDir"
            >
              ⚠
            </span>
          </span>
        </div>
        <p class="settings-hint">
          Not needed: <code>libCUFLynx</code> ships with the app. Set this only to
          develop <code>libCUFLynx</code> itself — point it at the
          <code>circulatory_autogen</code> checkout the copy you are working on lives
          in, and runs will use that on their next launch.
        </p>

        <div class="settings-row" data-testid="module-libraries">
          <span
            class="settings-label"
            title="Module libraries (e.g. physiome-modules/modules) a calibration workflow's library modules are looked up in"
          >
            Module libraries
          </span>
          <span class="settings-input settings-list">
            <span
              v-if="!moduleLibraryDirs.length && !pinnedModuleLibrary"
              class="settings-hint"
            >none</span>
            <span v-for="dir in moduleLibraryDirs" :key="dir" class="settings-list-item">
              <code class="ca-path" :title="dir">{{ dir }}</code>
              <Button
                icon="pi pi-times"
                size="small"
                text
                :aria-label="`Remove ${dir}`"
                :data-testid="`module-library-remove`"
                @click="removeModuleLibrary(dir)"
              />
            </span>
            <Button
              icon="pi pi-plus"
              size="small"
              text
              title="Add a module library"
              data-testid="module-library-add"
              @click="libraryBrowserOpen = true"
            />
            <span
              v-if="pinnedModuleLibrary"
              class="settings-hint"
              data-testid="module-library-pinned"
              :title="pinnedModuleLibrary.path ?? ''"
            >
              physiome-modules {{ pinnedModuleLibrary.tag }}{{
                pinnedModuleLibrary.downloaded ? ', included' : ' (downloaded when first used)'
              }}
            </span>
          </span>
        </div>
        <p class="settings-hint">
          Where a calibration workflow (the Workflow tab) finds the library modules its steps
          and target name, in addition to the libraries its own file lists.
        </p>

        <hr class="settings-sep" />

        <!--
          dt, pre-time and sim-time are all in the model's time units, so the
          unit belongs here beside them. Highlighted when the model does not
          declare one — a Myokit .mmt with a bare `time = 0 bind time` says
          nothing, and an unlabelled axis is the visible symptom (#27).
        -->
        <label class="settings-row" :class="{ 'needs-attention': !timeUnitLabel }">
          <span
            class="settings-label"
            title="The unit of the model's time variable. dt, pre-time and sim-time are all in these units, and it labels the plots' time axis."
          >
            Time unit
          </span>
          <InputText
            v-if="!modelTimeUnit"
            v-model="timeUnitOverride"
            size="small"
            placeholder="e.g. ms"
            data-testid="time-unit-input"
          />
          <code v-else class="settings-derived" data-testid="time-unit-derived">
            {{ modelTimeUnit }}
          </code>
        </label>
        <p class="settings-hint" data-testid="time-unit-hint">
          <template v-if="modelTimeUnit">
            From the model's own time variable. dt, pre-time and sim-time are in
            these units.
          </template>
          <template v-else-if="timeUnitOverride.trim()">
            This model does not declare a time unit, so this one is yours — it
            labels the time axis and is what dt, pre-time and sim-time are in.
          </template>
          <template v-else>
            <strong>This model does not declare a time unit</strong>, so the time
            axis is unlabelled and dt / pre-time / sim-time have no stated units.
            Set it here. Nothing is guessed for you: a wrong unit would be worse
            than none.
          </template>
        </p>

        <label class="settings-row">
          <span
            class="settings-label"
            title="circulatory_autogen model_type: the backend the dropped CellML runs through. python / casadi_python generate a Python model from the CellML."
          >
            Generated model format
          </span>
          <Select
            :model-value="generatedModelFormat"
            :options="formatChoices"
            size="small"
            :disabled="isExternalPythonModel"
            data-testid="model-format-select"
            @update:model-value="onFormatChange"
          />
        </label>
        <!--
          The loaded model is the solver, so there is no format to choose: say
          that, rather than leaving a greyed-out control to be puzzled over.
        -->
        <p
          v-if="isExternalPythonModel"
          class="settings-hint"
          data-testid="external-python-format-hint"
        >
          This model is an external Python solver, so it runs as
          <code>external_python</code> — there is nothing to generate and no other
          backend can run it. Drop a CellML or Myokit model to choose a format
          again.
        </p>
        <!--
          aadc_python is only in that list when Matlogica's AADC is importable
          (#122) — offering a format that cannot run is what the OpenCOR
          exclusion exists to avoid. When it is missing, say so and how to get
          it, rather than leaving a silent gap in the menu.
        -->
        <p v-if="aadcNotice" class="settings-hint" data-testid="aadc-hint">
          {{ aadcNotice }}
        </p>
        <p
          v-for="note in withheldSolvers"
          :key="note"
          class="settings-hint withheld-solver-hint"
          data-testid="withheld-solver-hint"
        >
          {{ note }}
        </p>
        <label class="settings-row">
          <span class="settings-label" title="Solver wrapper, gated by the model format">Solver</span>
          <Select
            :model-value="solver"
            :options="solverChoices"
            size="small"
            data-testid="solver-select"
            @update:model-value="onSolverChange"
          />
        </label>
        <template v-for="f in solverInfoFields" :key="f.key">
        <div class="settings-row">
          <span class="settings-label">{{ f.label }}</span>
          <Select
            v-if="f.type === 'select'"
            v-model="solverInfo[f.key]"
            :options="f.options"
            size="small"
            :data-testid="`solver-info-${f.key}`"
            @update:model-value="applyBackendSolver"
          />
          <!-- An unset field (seed: false) shows its default until the user changes it. -->
          <Checkbox
            v-else-if="f.type === 'bool'"
            :model-value="solverInfo[f.key] ?? f.default"
            :binary="true"
            :data-testid="`solver-info-${f.key}`"
            @update:model-value="(v) => { solverInfo[f.key] = v; applyBackendSolver() }"
          />
          <!--
            A free-form object (external_python's `user_config`, which CA hands
            to the user's class untouched). There is no schema to build a form
            from, so it is edited as JSON text.
          -->
          <InputText
            v-else-if="f.type === 'json'"
            :model-value="jsonFieldText(f.key)"
            size="small"
            placeholder="{}"
            :data-testid="`solver-info-${f.key}`"
            @update:model-value="(v) => onJsonFieldInput(f.key, v)"
          />
          <InputNumber
            v-else
            v-model="solverInfo[f.key]"
            :min-fraction-digits="f.integer ? 0 : 1"
            :max-fraction-digits="f.integer ? 0 : 12"
            size="small"
            :data-testid="`solver-info-${f.key}`"
            @update:model-value="applyBackendSolver"
          />
        </div>
        <p
          v-if="f.type === 'json' && jsonFieldErrors[f.key]"
          class="settings-warn"
          :data-testid="`solver-info-${f.key}-error`"
        >
          ⚠ {{ jsonFieldErrors[f.key] }}
        </p>
        </template>
        <div class="settings-row">
          <span
            class="settings-label"
            title="Take the solver, solver_info (e.g. MaximumStep) and dt from a libcuflynx user_inputs.yaml"
          >From user_inputs</span>
          <span class="settings-input">
            <Button
              label="Load user_inputs.yaml…"
              size="small"
              severity="secondary"
              data-testid="user-inputs-load"
              @click="userInputsInput?.click()"
            />
            <input
              ref="userInputsInput"
              type="file"
              accept=".yaml,.yml"
              hidden
              data-testid="user-inputs-file"
              @change="onUserInputsPicked"
            />
          </span>
        </div>
        <p v-if="userInputsMessage" class="settings-hint" data-testid="user-inputs-message">
          {{ userInputsMessage }}
        </p>
        <p
          v-for="(w, i) in userInputsWarnings"
          :key="i"
          class="settings-warn"
          data-testid="user-inputs-warning"
        >
          ⚠ {{ w }}
        </p>
        <p v-if="generatedModelFormat === 'casadi_python'" class="settings-hint">
          casadi_python enables automatic differentiation:
          <span data-testid="ad-status">{{
            adAvailable
              ? 'AD available'
              : `AD unavailable — these obs_data operations in use are not @differentiable: ${nonDifferentiableOps.join(', ')}`
          }}</span>.
        </p>
        <p
          v-if="gradientIntegratorWarning"
          class="settings-warn"
          data-testid="gradient-integrator-warning"
        >
          ⚠ {{ gradientIntegratorWarning }}
        </p>
        <p
          v-if="solverInfo.method === 'semi_implicit_euler'"
          class="settings-warn"
          data-testid="semi-implicit-warning"
        >
          ⚠ semi_implicit_euler is a first-order, fixed-step damped solver — it enables
          AD on stiff models but is <strong>less accurate than CVODES</strong>. Reduce
          dt and run a convergence study (confirm results stop changing) before trusting them.
        </p>

        <hr class="settings-sep" />

        <label class="settings-row">
          <span
            class="settings-label"
            title="Seed CA's random processes (GA, multi-start sampling, Sobol sampling, MCMC) so calibration / sensitivity / UQ runs are reproducible. Leave blank for non-deterministic runs."
          >
            Random seed (optional)
          </span>
          <InputNumber
            v-model="seed"
            :use-grouping="false"
            :min="0"
            :step="1"
            show-buttons
            placeholder="none"
            size="small"
            data-testid="seed-input"
          />
        </label>
        <p class="settings-hint">
          Set a seed to make calibration / sensitivity / UQ runs repeatable. Leave
          blank (clear it) for non-deterministic runs.
        </p>

        <hr class="settings-sep" />

        <!--
          Developer setting. phlynx.com serves PhLynx's `main`, so the exchange
          cannot be checked against a PhLynx branch without pointing "Edit"
          somewhere else. Blank is production, which is what every ordinary user
          wants -- hence the hint rather than a prominent control.
        -->
        <label class="settings-row">
          <span
            class="settings-label"
            title="Where the Edit button sends a study. Leave blank for the production PhLynx at phlynx.com."
          >
            PhLynx URL (developer)
          </span>
          <InputText
            v-model="phlynxUrl"
            size="small"
            placeholder="https://www.phlynx.com"
            data-testid="phlynx-url-input"
          />
        </label>
        <p class="settings-hint">
          Where <strong>Edit</strong> sends a study. Leave blank for the production
          PhLynx. Set it to a dev server (e.g. <code>http://localhost:5174</code>) to
          check the exchange against a PhLynx branch before it is merged.
        </p>

        <hr class="settings-sep" />

        <!-- Optional desktop notification when a long run ends (#105). Off by default. -->
        <label class="settings-row">
          <span
            class="settings-label"
            title="Show a browser notification when a calibration / sensitivity / UQ run finishes, fails or is cancelled"
          >
            Notify when long runs finish
          </span>
          <Checkbox
            v-model="notifyOnFinish"
            :binary="true"
            data-testid="notify-on-finish"
          />
        </label>
        <p class="settings-hint">
          Off by default. When on, a browser notification appears as soon as a
          calibration, sensitivity or UQ run ends — useful for runs long enough to
          walk away from. It asks to stay on screen until dismissed, and the tab
          title is flagged too, since some desktops hide notifications after a few
          seconds regardless.
        </p>
        <p v-if="notifyWarning" class="settings-warn" data-testid="notify-warning">
          ⚠ {{ notifyWarning }}
        </p>
      </div>
    </Dialog>

    <FileBrowserDialog
      v-model:visible="pythonBrowserOpen"
      mode="file"
      title="Select a Python interpreter"
      @select="(p) => (pythonPath = p)"
    />
    <FileBrowserDialog
      v-model:visible="caBrowserOpen"
      mode="dir"
      title="Select the circulatory_autogen directory"
      @select="applyCaDir"
    />
    <EditVariableMappingDialog
      v-model:visible="variableMappingOpen"
      :model-id="model.modelId.value"
      :working-dir="workingDir"
    />
    <FileBrowserDialog
      v-model:visible="libraryBrowserOpen"
      mode="dir"
      title="Select a module library directory"
      @select="addModuleLibrary"
    />
    <FileBrowserDialog
      v-model:visible="workingDirSetupOpen"
      mode="dir"
      title="Choose a working dir: the folder that keeps this study's inputs and outputs"
      @select="(d) => (workingDir = d)"
    />

    <WorkflowBringDialog
      :closing="dirSwitch.closing.value"
      @bring="dirSwitch.bring()"
      @close="dirSwitch.closeIt()"
    />
    <WorkingDirSwitchDialog
      :ask="dirSwitch.ask.value"
      :url="dirSwitch.window.value.url"
      :starting="dirSwitch.window.value.starting"
      :error="dirSwitch.window.value.error"
      @cancel-and-switch="dirSwitch.cancelAndSwitch()"
      @new-window="dirSwitch.newWindow()"
      @close="dirSwitch.close()"
    />
    <WorkflowChoiceDialog
      :ask="workflowChoice"
      @choose="onChooseWorkflow"
      @cancel="workflowChoice = null"
    />
    <!-- Save / load slider values to a file (issue #106). -->
    <SaveParamsDialog
      v-model:visible="saveParamsOpen"
      :working-dir="workingDir"
      @save="onSaveParams"
    />
    <FileBrowserDialog
      v-model:visible="savedParamsBrowserOpen"
      mode="file"
      title="Load saved parameter values (.npy or .csv)"
      :start-path="savedParamsStart"
      :start-dir="workingDir"
      @select="onPickSavedParams"
    />

    <Dialog
      v-model:visible="addPlotOpen"
      modal
      :header="addPlotTarget.label ? `Add plot — ${addPlotTarget.label}` : 'Add plot'"
      :style="{ width: '24rem' }"
    >
      <div class="add-plot-dialog">
        <label class="add-plot-label" for="add-plot-var">Variable (y)</label>
        <Select
          id="add-plot-var"
          v-model="addPlotVar"
          :options="addPlotChoices"
          option-label="label"
          option-value="value"
          placeholder="Select a variable"
          filter
          data-testid="add-plot-select"
          class="add-plot-select"
        />
        <label class="add-plot-label" for="add-plot-x-var">Against (x)</label>
        <Select
          id="add-plot-x-var"
          v-model="addPlotXVar"
          :options="addPlotXChoices"
          option-label="label"
          option-value="value"
          placeholder="time"
          filter
          data-testid="add-plot-x-select"
          class="add-plot-select"
        />
        <p v-if="!addPlotChoices.length" class="empty-hint">
          All available variables are already plotted here.
        </p>
      </div>
      <template #footer>
        <Button label="Cancel" text @click="addPlotOpen = false" />
        <Button
          label="Add"
          icon="pi pi-plus"
          :disabled="!addPlotVar"
          data-testid="add-plot-confirm"
          @click="confirmAddPlot"
        />
      </template>
    </Dialog>

    <!--
      Overlay further variables on one plot (#196). The picker is a
      SearchableSelect, not a Select: the list is the model's whole plottable
      variable set, which runs to hundreds on a circulation model (#160).
    -->
    <Dialog
      v-model:visible="plotVarsOpen"
      modal
      header="Variables on this plot"
      :style="{ width: '26rem' }"
      data-testid="plot-vars-dialog"
    >
      <div class="add-plot-dialog">
        <ul class="plot-vars-list" data-testid="plot-vars-list">
          <li v-for="q in plotVarsDrawn" :key="q" class="plot-vars-item">
            <code>{{ q }}</code>
            <span v-if="modelUnits[q]" class="plot-vars-unit">[{{ modelUnits[q] }}]</span>
            <!--
              Only what the user added here can be taken off again: the cell's
              own variable is what the plot *is*, and removing it would leave an
              empty axis where "remove the plot" was meant.
            -->
            <button
              v-if="plotVarsAdded.includes(q)"
              type="button"
              class="plot-vars-remove"
              :title="`Remove ${q} from this plot`"
              :aria-label="`Remove ${q} from this plot`"
              data-testid="plot-vars-remove"
              @click="removePlotVar(q)"
            >
              ✕
            </button>
          </li>
        </ul>
        <!-- A plain span, not a <label for>: SearchableSelect's root is a span,
             which is not a labelable element. The control names itself. -->
        <span class="add-plot-label">Add a variable</span>
        <SearchableSelect
          v-model="plotVarsPick"
          :options="plotVarsChoices"
          placeholder="Select a variable"
          testid="plot-vars-select"
          class="add-plot-select"
        />
        <p v-if="plotVarsUnitWarning" class="plot-vars-warn" data-testid="plot-vars-unit-warning">
          {{ plotVarsUnitWarning }}
        </p>
        <p v-if="!plotVarsChoices.length" class="empty-hint">
          Every plottable variable is already on this plot.
        </p>
      </div>
      <template #footer>
        <Button label="Done" text data-testid="plot-vars-done" @click="plotVarsOpen = false" />
        <Button
          label="Add"
          icon="pi pi-plus"
          :disabled="!plotVarsPick"
          data-testid="plot-vars-confirm"
          @click="confirmPlotVar"
        />
      </template>
    </Dialog>

    <Dialog
      v-model:visible="exportPromptOpen"
      modal
      header="Export pipeline script"
      :style="{ width: '32rem' }"
      data-testid="export-prompt"
    >
      <p>
        This exports a reproducible Python pipeline driven by the dated
        <code>user_inputs.yaml</code>. If there's something you need to do that
        CUFLynx can't, please
        <a :href="CUFLYNX_ISSUES_URL" target="_blank" rel="noopener" data-testid="export-issue-link">
          create a GitHub issue</a>
        so we can improve functionality and keep your work in a reproducible pipeline.
      </p>
      <template #footer>
        <Button label="Cancel" text @click="exportPromptOpen = false" />
        <Button
          label="Continue export"
          icon="pi pi-file-export"
          data-testid="export-confirm"
          @click="confirmExportPipeline"
        />
      </template>
    </Dialog>

    <!--
      `v-if`, not `v-show`: with the tour closed nothing runs at all — no
      interval, no delegated listeners, no ResizeObserver.
    -->
    <TourOverlay
      v-if="tourOpen"
      v-model:step="tourStep"
      :steps="TOUR_STEPS"
      :ctx="tourCtx"
      @close="onTourClose"
    />

  </div>
</template>

<style scoped>
.layout {
  display: flex;
  flex-direction: column;
  height: 100vh;
}
.topbar {
  display: flex;
  align-items: center;
  gap: 1rem;
  padding: 0.5rem 1rem;
  border-bottom: 1px solid var(--p-content-border-color, #333);
}
.topbar h1 {
  font-size: 1.1rem;
  margin: 0;
}
.model-name {
  font-family: monospace;
  opacity: 0.8;
}
.spacer {
  flex: 1;
}
.cores-bar {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  margin-right: 0.6rem;
}
.cores-bar :deep(.p-inputnumber-input) {
  width: 3.5rem;
}
.solver-chip {
  display: flex;
  align-items: center;
  gap: 0.3rem;
  font: inherit;
  font-size: 0.8rem;
  color: inherit;
  background: transparent;
  border: 1px solid var(--p-content-border-color, #555);
  border-radius: 4px;
  padding: 0.15rem 0.45rem;
  cursor: pointer;
}
.solver-chip:hover {
  border-color: var(--p-primary-color, #4f8cff);
}
.solver-chip .py-label {
  opacity: 0.7;
}
.python-bar {
  display: flex;
  align-items: center;
  gap: 0.3rem;
  font-size: 0.8rem;
}
.python-bar .py-label {
  opacity: 0.7;
}
.python-bar .py-warn {
  color: #ffc000;
  cursor: help;
}
.python-bar .py-mpi {
  cursor: help;
  white-space: nowrap;
}
.python-bar .py-mpi.off {
  opacity: 0.5;
}
/* A setting the model could not supply and the user has not either: worth
   pointing at, since its absence shows up as an unlabelled axis rather than as
   an error (#27). */
.settings-row.needs-attention .settings-label::after {
  content: ' ●';
  color: var(--p-primary-color, #5b9bd5);
}
.settings-derived {
  opacity: 0.8;
  font-size: 0.8rem;
}
.settings-form {
  display: flex;
  flex-direction: column;
  gap: 0.9rem;
}
.settings-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
}
.settings-label {
  font-size: 0.9rem;
  opacity: 0.85;
}
.settings-input {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  min-width: 0;
}
.settings-input .ca-path {
  font-family: monospace;
  font-size: 0.78rem;
  opacity: 0.85;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 18rem;
}
.settings-input .py-warn {
  color: #ffc000;
  cursor: help;
}
.settings-hint {
  font-size: 0.78rem;
  opacity: 0.65;
  margin: 0;
}
/* Its install instructions are one command per line. */
.withheld-solver-hint {
  white-space: pre-line;
}
.settings-sep {
  border: none;
  border-top: 1px solid var(--p-content-border-color, #333);
  margin: 0.5rem 0 0.25rem;
  width: 100%;
}
.settings-warn {
  font-size: 0.78rem;
  margin: 0;
  color: #d08700;
}
.export-notice {
  font-size: 0.75rem;
  opacity: 0.8;
  margin: 0.25rem 0 0;
  word-break: break-all;
}
.protocol-summary {
  display: flex;
  gap: 0.5rem;
  align-items: center;
  font-size: 0.8rem;
  white-space: nowrap;
}
/* Not an error — nothing has gone wrong, a study is simply not complete yet. */
.no-protocol {
  opacity: 0.85;
  font-style: italic;
}

/* The Tutorial button's pulse is the whole of the "auto-offer": three cycles,
   once, while the tour has never been opened — instead of throwing a 37-step
   overlay over an app the user has not filled in yet. */
.tour-pulse {
  animation: tour-pulse 1.6s ease-out 3;
  border-radius: 4px;
}
@keyframes tour-pulse {
  0%,
  100% {
    box-shadow: 0 0 0 0 transparent;
  }
  40% {
    box-shadow: 0 0 0 3px var(--p-primary-color, #3b82f6);
  }
}
/* Asked for no motion: give none. The tooltip still says more than the
   seen-it-already one, so nothing is lost but the animation. */
@media (prefers-reduced-motion: reduce) {
  .tour-pulse {
    animation: none;
  }
}
.columns {
  display: grid;
  /* grid-template-columns is set inline from rhsWidth (the draggable RHS width). */
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
/* No width transition while actively dragging, so the resize tracks the pointer. */
.columns:not(.rhs-dragging):not(.lhs-dragging) {
  transition: grid-template-columns 0.18s ease;
}
.col {
  min-height: 0;
  overflow: hidden;
}
.col-left {
  border-right: 1px solid var(--p-content-border-color, #333);
  display: flex;
  flex-direction: column;
  position: relative;
  /* Override .col's overflow:hidden so the drag divider / tab can jut out. */
  overflow: visible;
}
.lhs-content {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
.col-left.collapsed .lhs-content {
  display: none;
}
/* Draggable divider on the left column's right edge; mirrors .rhs-divider. */
.lhs-divider {
  position: absolute;
  top: 0;
  bottom: 0;
  right: 0;
  transform: translateX(50%);
  width: 9px;
  z-index: 6;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: col-resize;
  background: transparent;
}
.lhs-divider:hover,
.columns.lhs-dragging .lhs-divider {
  background: rgba(91, 155, 213, 0.25);
}
.lhs-divider:hover .rhs-grip,
.columns.lhs-dragging .rhs-grip {
  background: var(--p-primary-color, #5b9bd5);
}
/* Collapsed: a grabbable tab pinned to the left edge, jutting right. */
.lhs-divider.collapsed {
  top: 50%;
  bottom: auto;
  right: 0;
  transform: translate(100%, -50%);
  width: 15px;
  height: 56px;
  border: 1px solid var(--p-content-border-color, #333);
  border-left: none;
  border-radius: 0 6px 6px 0;
  background: var(--p-content-background, #1e1e1e);
  opacity: 0.85;
}
.lhs-divider.collapsed:hover {
  opacity: 1;
}
.lhs-divider.collapsed .rhs-grip {
  height: 26px;
}
.left-tabs {
  display: flex;
  border-bottom: 1px solid var(--p-content-border-color, #333);
}
.left-tab {
  flex: 1;
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  color: inherit;
  opacity: 0.6;
  padding: 0.5rem;
  cursor: pointer;
  font-size: 0.85rem;
}
.left-tab-kind {
  display: flex;
  align-items: center;
  justify-content: center;
}
.left-tab-select {
  background: transparent;
  border: none;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.step-unsaved {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.2rem 0.75rem;
  font-size: 0.85rem;
}
.step-job-notices {
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  max-height: 7.5rem;
  overflow-y: auto;
  margin: 0.5rem 0.75rem 0;
}
.left-pane-empty {
  padding: 1rem;
  opacity: 0.7;
  font-size: 0.85rem;
}
.left-tab.active {
  opacity: 1;
  border-bottom-color: var(--p-primary-color, #5b9bd5);
}
.tab-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  margin-left: 0.35rem;
  border-radius: 50%;
  background: #ffc000;
}
/* Amber means "running"; green means "the emulator is what the other tabs will
   evaluate". A different state deserves a different colour, or the one dot that
   is not about a running job would read as one. */
.tab-dot-on {
  background: #3fb950;
}
.settings-list {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
}
.settings-list-item {
  display: flex;
  align-items: center;
}
.left-pane {
  flex: 1;
  min-height: 0;
}
.left-pane-scroll {
  overflow-y: auto;
}
.col-center {
  display: flex;
  flex-direction: column;
}
/* The Workflow view at its chart: the chart has the column, with no plots tabs (a step's
   are inside it). */
.col-center.wf-open > :not(.workflow-bar):not(.workflow-view) {
  display: none !important;
}
.warn-banner {
  margin: 0.5rem;
}
/* The install hint is copy-pasteable shell commands, so keep its line breaks. */
.compiler-hint {
  margin: 0.4rem 0 0;
  font-size: 0.8rem;
  white-space: pre-wrap;
  font-family: monospace;
}
.plots-area {
  display: contents;
}
/* a load slow enough to notice dims the plots it is about to replace */
.plots-area.held > .plot-groups {
  opacity: 0.45;
  transition: opacity 0s 0.2s;
  pointer-events: none;
}
.plot-groups {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 0.5rem;
}
.exp-group + .exp-group {
  margin-top: 0.75rem;
}
.exp-heading {
  margin: 0.25rem 0 0.5rem;
  font-size: 0.95rem;
  font-weight: 600;
  border-bottom: 1px solid var(--p-content-border-color, #333);
  padding-bottom: 0.25rem;
}
.plot-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 0.5rem;
}
.plot-grid.single {
  grid-template-columns: 1fr;
}
/* No fixed height: the cell is its plot area (pinned in PlotPanel) plus header
   and legend, so a legend row moves only the legend (#146). */
.plot-cell {
  border: 1px solid var(--p-content-border-color, #333);
  border-radius: 6px;
}
/* Individual-plot maximize (#115): the one visible plot fills the middle window. */
.plot-groups.has-maximized {
  overflow: hidden;
}
.plot-groups.has-maximized .exp-group,
.plot-grid.maximized {
  height: 100%;
}
.plot-grid.maximized {
  display: block;
}
.plot-grid.maximized .plot-cell {
  height: 100%;
  min-height: 0;
}
.empty-hint {
  opacity: 0.6;
  padding: 1rem;
}
.saved-view {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.6rem;
  padding: 1rem;
}
.saved-view p {
  margin: 0;
  opacity: 0.8;
}
.add-plot-row {
  display: flex;
  justify-content: center;
  margin-top: 0.4rem;
}
.add-plot-dialog {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
}
.add-plot-label {
  font-size: 0.8rem;
  opacity: 0.8;
}
.add-plot-select {
  width: 100%;
}
.plot-vars-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 0.15rem;
}
.plot-vars-item {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.85rem;
}
.plot-vars-unit {
  opacity: 0.6;
  font-size: 0.78rem;
}
.plot-vars-remove {
  margin-left: auto;
  border: none;
  background: none;
  color: inherit;
  cursor: pointer;
  opacity: 0.55;
  line-height: 1;
  padding: 0.1rem 0.25rem;
}
.plot-vars-remove:hover {
  opacity: 1;
}
/* A caveat, not an error: the overlay is exactly what was asked for. */
.plot-vars-warn {
  margin: 0;
  font-size: 0.78rem;
  opacity: 0.8;
}
.col-right {
  border-left: 1px solid var(--p-content-border-color, #333);
  display: flex;
  flex-direction: column;
  position: relative;
  /* Override .col's overflow:hidden so the drag divider / tab can jut out over the
     border (and, when collapsed, sit on the viewport's right edge). */
  overflow: visible;
}
.rhs-content {
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
}
/* Collapsed (width 0): hide the content outright so nothing spills past the edge. */
.col-right.collapsed .rhs-content {
  display: none;
}
/* The draggable vertical divider, straddling the border between center and RHS. */
.rhs-divider {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  transform: translateX(-50%);
  width: 9px;
  z-index: 6;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: col-resize;
  background: transparent;
}
.rhs-divider:hover,
.columns.rhs-dragging .rhs-divider {
  background: rgba(91, 155, 213, 0.25);
}
/* The little vertical grip line in the middle of the divider. */
.rhs-grip {
  width: 2px;
  height: 42px;
  border-radius: 2px;
  background: var(--p-content-border-color, #666);
}
.rhs-divider:hover .rhs-grip,
.columns.rhs-dragging .rhs-grip {
  background: var(--p-primary-color, #5b9bd5);
}
/* Collapsed: the divider becomes a grabbable tab pinned to the right edge. */
.rhs-divider.collapsed {
  top: 50%;
  bottom: auto;
  transform: translate(-100%, -50%);
  width: 15px;
  height: 56px;
  border: 1px solid var(--p-content-border-color, #333);
  border-right: none;
  border-radius: 6px 0 0 6px;
  background: var(--p-content-background, #1e1e1e);
  opacity: 0.85;
}
.rhs-divider.collapsed:hover {
  opacity: 1;
}
.rhs-divider.collapsed .rhs-grip {
  height: 26px;
}

/* The cost line above the plots (#159): quiet, but the first thing on the panel
   where parameters are being changed. */
.em-cost-missing {
  color: var(--p-message-warn-color, #ffc000);
}
.cost-line {
  display: flex;
  align-items: baseline;
  gap: 0.6rem;
  padding: 0.3rem 0.55rem;
  margin-bottom: 0.4rem;
  border: 1px solid var(--p-content-border-color, #d5d5d5);
  border-radius: 4px;
  background: var(--p-content-background, #fff);
  font-size: 0.85rem;
}
.cost-label {
  text-transform: uppercase;
  letter-spacing: 0.08em;
  font-size: 0.68rem;
  opacity: 0.7;
}
.cost-value {
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  font-size: 1rem;
}
/* The emulator's figure: the same shape as the model's so they read as one
   pair, in its own colour so they are never mistaken for each other (#333). */
.cost-label.em-cost,
.cost-value.em-cost {
  color: var(--p-primary-color, #5b9bd5);
  cursor: help;
}

/* Shown, but visibly not of the parameters beside it. The alternative -- removing the
   number until the recompute lands -- made every run flicker, and a flicker reads as a
   fault in the figure rather than as "one moment". */
.em-cost-stale {
  opacity: 0.55;
  font-style: italic;
}
.cost-note {
  opacity: 0.65;
  font-size: 0.75rem;
}
.cost-pin {
  margin-left: auto;
  font: inherit;
  font-size: 0.75rem;
  padding: 0.05rem 0.45rem;
  cursor: pointer;
  border: 1px solid var(--p-content-border-color, #d5d5d5);
  border-radius: 3px;
  background: transparent;
  color: inherit;
}
.cost-pin:hover {
  background: var(--p-highlight-background, #eef3fb);
}
/* A toggle, not an action: the pressed state has to be visible, or "is it on?"
   is answered only by whether the rows below happen to be there yet. */
.cost-pin.on {
  background: var(--p-highlight-background, #eef3fb);
  border-color: var(--p-primary-color, #6f9fd8);
}

/* Sits above everything and takes no pointer events: the drop has to reach the
   dropzone underneath when the user does aim at one. */
.page-drop-veil {
  position: fixed;
  inset: 0;
  z-index: 3000;
  pointer-events: none;
  display: flex;
  align-items: center;
  justify-content: center;
  background: color-mix(in srgb, var(--p-content-background, #fff) 55%, transparent);
  border: 3px dashed var(--p-primary-color, #6366f1);
}
.page-drop-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.35rem;
  padding: 1.25rem 2rem;
  border-radius: 12px;
  background: var(--p-content-background, #fff);
  box-shadow: 0 8px 30px rgb(0 0 0 / 18%);
}
.page-drop-card .pi {
  font-size: 1.8rem;
  color: var(--p-primary-color, #6366f1);
}
.page-drop-card small {
  opacity: 0.7;
}
.page-drop-hint {
  position: fixed;
  bottom: 1rem;
  left: 50%;
  transform: translateX(-50%);
  z-index: 3001;
  max-width: 46rem;
  margin: 0;
  padding: 0.6rem 0.9rem;
  border-radius: 8px;
  background: var(--p-content-background, #fff);
  border: 1px solid var(--p-content-border-color, #d4d4d8);
  box-shadow: 0 6px 20px rgb(0 0 0 / 15%);
}
.page-drop-dismiss {
  margin-left: 0.6rem;
  border: 0;
  background: none;
  color: var(--p-primary-color, #6366f1);
  cursor: pointer;
  text-decoration: underline;
}
</style>