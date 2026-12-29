<script setup>
/**
 * The Workflow view, dropped down over the centre column from the Workflow bar.
 *
 * Its header picks which of the working dir's workflows is open, starts a new one, and
 * opens a workflow file or run from elsewhere (WorkflowPanel's controls). Below, the open
 * workflow as a chart (WorkflowDiagram): click a step to select it, double-click it to open
 * it (`open-step`: App goes into the step, its plots, progress and analysis), "Change its
 * settings" in its details to change them in its panel on the left (`select-step`; an output
 * step -- figure, simulate, sweep -- has no panel: its own form opens, `editStep`), drag it
 * to move it,
 * delete it. "New step" puts a new box on the chart, to place and draw arrows to; the next
 * run, of whatever kind, makes it a step of that kind. Arrows are drawn from a box's handle
 * and changed by double-clicking them (WorkflowLinkEditor); an arrow's Remove (its right-click
 * menu, or Delete on it selected) stops all it passes once confirmed. Right-clicking a step runs it
 * (alone or from it, through the panel's own run), changes its settings, inspects, renames (in
 * its details window)
 * or deletes it; right-clicking empty space in a column adds a step there.
 *
 * Every other prop and event is WorkflowPanel's (run, export, provenance, ...), passed
 * through.
 */
import Button from 'primevue/button'
import Message from 'primevue/message'
import Select from 'primevue/select'
import { computed, onBeforeUnmount, onMounted, ref, useAttrs, watch } from 'vue'
import WorkflowDiagram from './WorkflowDiagram.vue'
import WorkflowPanel from './WorkflowPanel.vue'
import WorkflowStepDetail from './WorkflowStepDetail.vue'
import WorkflowEdgeDetail from './WorkflowEdgeDetail.vue'
import WorkflowLinkEditor from './WorkflowLinkEditor.vue'
import WorkflowStepPrep from './WorkflowStepPrep.vue'
import WorkflowKey from './WorkflowKey.vue'
import WorkflowSetValuesForm from './WorkflowSetValuesForm.vue'
import WorkflowCombineForm from './WorkflowCombineForm.vue'
import WorkflowSharedFitMakeForm from './WorkflowSharedFitMakeForm.vue'
import WorkflowFigureForm from './WorkflowFigureForm.vue'
import WorkflowSweepForm from './WorkflowSweepForm.vue'
import WorkflowChooseParamsForm from './WorkflowChooseParamsForm.vue'
import { deleteLines, revertWords } from '../lib/workflowDelete.js'
import WorkflowDraftChoice from './WorkflowDraftChoice.vue'
import { LINK_LABELS, modelShort } from '../lib/workflowTarget'
import { stepValueNotes } from '../lib/workflowOverwrites'
import { getWorkflowTargetModules } from '../lib/api'

defineOptions({ inheritAttrs: false })

const props = defineProps({
  // The working dir's workflows ({path, name, steps, modified}).
  workflows: { type: Array, default: () => [] },
  // The open workflow's file, or null.
  openPath: { type: String, default: null },
  // The mode the next run follows (useWorkflow.target).
  target: { type: Object, default: () => ({ mode: 'default' }) },
  // The open workflow's steps as its file has them.
  steps: { type: Array, default: () => [] },
  // Each step's words from the tabs (workflowTabs), by id.
  details: { type: Object, default: () => ({}) },
  states: { type: Object, default: () => ({}) },
  // CA's status of each step ({best_cost, duration_s, ...}), by id.
  results: { type: Object, default: () => ({}) },
  // The workflow's target model (the file's `target`).
  workflowTarget: { type: Object, default: null },
  // The workflow's external figures (`external_figures`).
  figures: { type: Array, default: () => [] },
  // Where the model's values come from (describe's value_origins).
  origins: { type: Object, default: null },
  // Renames a step: async (step, to) => '' when done, else why not.
  renameStep: { type: Function, default: null },
  // (stepId) => '' or why not: paste a copy of the step right below it.
  copyStep: { type: Function, default: null },
  // The chart as arranged (describe's layout), what an arrow can be (link_kinds), and
  // whether a fixed arrow can name its parameters.
  layout: { type: Object, default: null },
  linkKinds: { type: Object, default: () => ({}) },
  fixedParameters: { type: Boolean, default: false },
  // Whether this CA takes `"fixed_from": "all"`.
  fixedAll: { type: Boolean, default: false },
  // The chart's edits (useWorkflow): {link, unlink, place, placeMany, addDraft, makeSweep,
  // makeFigure, chooseDraft, deleteDraft, ...}, each async; '' when done, else why not
  // (addDraft: the id); figureFunctions: what a figure box can draw; openFigureScript,
  // writeFigureScript, plotFigure: a figure script of the user's own (they throw on failure).
  editor: { type: Object, default: null },
  // The model's constants (component/name), offered when setting values by hand.
  parametersOffered: { type: Array, default: () => [] },
  // The Simulation box waiting for its obs_data, or null; whether the study has one, and its
  // file (a Sweep box's protocol).
  simulationDraft: { type: String, default: null },
  studyHasObs: { type: Boolean, default: false },
  studyObsData: { type: String, default: '' },
  // The Choose parameters box waiting for the study's params_for_id, or null; whether the
  // study has one; whether this CA has a reduction chosen by hand (CA #686).
  reductionDraft: { type: String, default: null },
  studyHasParams: { type: Boolean, default: false },
  manualReduction: { type: Boolean, default: false },
  // CA's step kinds (describe's step_kinds), and the left-hand tabs that make steps.
  stepKinds: { type: Array, default: () => [] },
  draftPanels: { type: Array, default: () => [] },
  // The step the next run of the open panel changes (modeSummary), or null.
  editing: { type: String, default: null },
  // the open left tab's name ("Calibration"): its chip on the step it changes
  runTab: { type: String, default: null },
  // whether that tab's Run makes a new step no box stands for yet (a dashed placeholder)
  nextRunNew: { type: Boolean, default: false },
  // The steps and new steps with settings kept in the page, not in the workflow: {id: left tab}.
  kept: { type: Object, default: () => ({}) },
  // A delete waiting for a confirmation ({step, deleted, rewired, dropped}), or null.
  pendingDelete: { type: Object, default: null },
  busy: { type: Boolean, default: false },
  // What the view is waiting on ("Opening enterocyte…"), shown over the chart (#585), and
  // whether it is a workflow opening (the chart shown is the one being replaced, so it dims).
  activity: { type: String, default: '' },
  opening: { type: Boolean, default: false },
  running: { type: Boolean, default: false },
  // Saves a calibration step's settings from its dialog: async (step, settings) => '' when
  // done, else why not; and what the Calibration panel is given, for that dialog's form.
  saveStepSettings: { type: Function, default: null },
  // Saves a shared fit step's ties and optimiser (WorkflowSharedFitEditor's save).
  saveSharedFit: { type: Function, default: null },
  calibrationDefaults: { type: Object, default: () => ({}) },
  // async (stepId, role) => {path, content}: a step's own obs_data or params_for_id
  readStepInput: { type: Function, default: null },
  gradientSources: { type: Array, default: () => [] },
  adAvailable: { type: Boolean, default: false },
  // A step whose details (WorkflowStepDetail) to show: a step's Details in the Workflow bar.
  inspect: { type: String, default: null },
  // The study's model, by name: on the blank chart of New workflow, the target the box menu
  // offers, before the workflow is written with its real path (#512).
  studyModel: { type: String, default: null },
})
const emit = defineEmits([
  // a step double-clicked: go into it
  'open-step',
  'open-workflow',
  'new-workflow',
  // New workflow put off: the open workflow is shown again
  'cancel-new-workflow',
  'new-step',
  'new-step-instead',
  'select-step',
  // a box clicked in the workflow: the step the left Step tab shows (App)
  'pick',
  // an analysis step's settings, in the Configure dialog (App)
  'configure-step',
  'delete-step',
  'confirm-delete',
  'cancel-delete',
  'move-step',
  // a step's model, opened as the current study (the bar's tab does the same)
  'open-step-view',
  // a model box's choice: {draft, model, panel} (that tab opens) or {draft, model,
  // simulation: true}: its model as the study, alone, asking for its obs_data; {draft,
  // sweep: true}: a Sweep box, whose form is open here, asking for the study's obs_data
  'draft-action',
  // the settings kept for a step or new step put away
  'discard-kept',
  // open the study's obs_data in its editor (a Simulate or Sweep box's protocol)
  'edit-obs-data',
  // the waiting simulation was made (or put off: true)
  'simulation-made',
  // the waiting Choose parameters box was made (or put off: true)
  'reduction-made',
  // a step's input, from its list entry or its dialog: {stepId, role: 'obs_data',
  // preselect} to edit, {stepId, role, file} to give it a file
  'edit-input',
  'pick-input',
])
const attrs = useAttrs()

// New workflow chosen: the chart is blank until the next panel run, or the first box New step
// puts on it (#512), makes the workflow, so nothing on it acts on the open workflow, which is
// not shown.
const blank = computed(() => props.target?.mode === 'new_workflow')
// What the box menu offers on the blank chart: the study's model as the target, not the
// models of the open workflow, which is not the one the boxes go on.
const blankWorkflow = computed(() => (props.studyModel ? { target: props.studyModel, steps: [] } : null))
// A new workflow with boxes on its chart but no step yet: nothing to run until one is made.
const empty = computed(() => !!attrs.described?.empty)
// what CA's plan says of each step's values: replaced by a later step, or different on one path
const valueNotes = computed(() => stepValueNotes(attrs.described?.plan))

// The step being inspected (a step's Details in the Workflow bar), or null.
const inspected = ref(null)
watch(() => props.inspect, (id) => { if (id) inspected.value = id }, { immediate: true })
const inspectedStep = computed(() => props.steps.find((s) => s.id === inspected.value) ?? null)
// The clicked arrow ({source, target, key, files}) or external figure, or null.
const clickedEdge = ref(null)
const clickedFigure = ref(null)
// The clicked box of values by origin, by id, so it is read again from `origins` after an
// edit moves a value out of it (an empty box keeps its title while open).
const clickedOrigin = ref(null)
const openOrigin = computed(() => {
  if (!clickedOrigin.value) return null
  const { id, title, mark } = clickedOrigin.value
  return (props.origins?.boxes ?? []).find((b) => b.id === id) ?? { id, title, mark, values: [] }
})
function onOrigin(id) {
  const box = (props.origins?.boxes ?? []).find((b) => b.id === id)
  clickedOrigin.value = box ? { id, title: box.title, mark: box.mark } : null
}

// An arrow being drawn or changed ({source, target, key, pending}), and why an edit of the
// chart was refused.
const editedArrow = ref(null)
const editError = ref('')
// what a chart edit did that it would not show by itself (a move that pushed other boxes on)
const editNotice = ref('')
const draftIds = computed(() => (props.layout?.drafts ?? []).map((d) => d.id))
const chartSteps = computed(() => [...props.steps,
  ...(props.layout?.drafts ?? []).map((d) => ({ id: d.id, draft: true, on_target: !!d.on_target,
    ...(d.action ? { action: d.action } : {}) }))])
/** A Simulation box (a model box's choice, or a new step after the target): its model as the
 * study, alone, and Imports asking for its obs_data, whose protocol says what varies
 * (params_to_change); Add simulation, below, then makes it. */
function simulate(d) {
  emit('draft-action', { draft: d.id, model: d.model ?? null, simulation: true })
}
async function addSimulation() {
  const why = props.editor ? await props.editor.makeSweep({ draft: props.simulationDraft })
    : 'editing is not available'
  if (why) editError.value = why
  else emit('simulation-made')
}

function onConnect({ source, target }) {
  clickedEdge.value = null
  editedArrow.value = { source, target }
}
function onEditEdge({ source, target }) {
  clickedEdge.value = null
  editedArrow.value = { source, target }
}
async function onEdit(action, ...args) {
  editError.value = props.editor ? await props.editor[action](...args) : 'editing is not available'
}

// An arrow's Remove waiting for a confirmation ({source, target, keys}), and whether it is
// being carried out.
const removingArrow = ref(null)
const unlinking = ref(false)
const removingWords = computed(() => (removingArrow.value?.keys ?? [])
  .map((k) => LINK_LABELS[k] ?? k).join(', '))
/** Remove the confirmed arrow: each thing it passes in turn (pending ones too), through the
 * arrow dialog's own Stop passing this; the first refusal stops it and is shown. */
async function confirmUnlink() {
  const a = removingArrow.value
  if (!a) return
  unlinking.value = true
  let why = props.editor ? '' : 'editing is not available'
  for (const key of a.keys) {
    if (why) break
    why = await props.editor.unlink({ source: a.source, target: a.target, key })
  }
  unlinking.value = false
  removingArrow.value = null
  editError.value = why
}

// The step prep box (New step), the model box whose choice is open, and the Set values by
// hand box whose form is open.
const prepOpen = ref(false)
watch(blank, (now) => {
  if (now) prepOpen.value = false
})
// the target's module versions, offered in the box as models to analyse alone (#632);
// fetched each time it opens, as the target may have changed; none when CA can't say
const targetModules = ref([])
watch(prepOpen, async (open) => {
  if (!open || blank.value) return
  try {
    targetModules.value = await getWorkflowTargetModules()
  } catch {
    targetModules.value = []
  }
})
const choosing = ref(null)
const setDraft = ref(null)
// the Choose a parameter set by cost box whose form is open, and the steps drawn into it;
// likewise the Fit calibrations together box
const combineDraft = ref(null)
const combineInputs = computed(() => inputsOf(combineDraft.value, 'combine_from'))
const sharedFitDraft = ref(null)
const sharedFitInputs = computed(() => inputsOf(sharedFitDraft.value, 'parts'))
/** The steps drawn into the action box `draft` by `key`. */
function inputsOf(draft, key) {
  return (props.layout?.links ?? []).filter((l) => l.target === draft && l.key === key)
    .map((l) => l.source)
}
// The action boxes whose form opens by itself when their second input is drawn: with fewer
// there is nothing to choose between, or to fit together. A box that arrives with two
// already (a workflow opened) does not open.
const GATHERING = [
  { action: 'combine', key: 'combine_from', open: combineDraft },
  { action: 'shared_fit', key: 'parts', open: sharedFitDraft },
]
// the box whose form waits for the arrow editor to close
let pendingGathered = null
/** How many steps are drawn into each gathering action box, by id. */
function gatheredCounts() {
  const counts = {}
  for (const g of GATHERING) {
    for (const d of props.layout?.drafts ?? []) {
      if (d.action === g.action) counts[d.id] = inputsOf(d.id, g.key).length
    }
  }
  return counts
}
/** Open the form of the gathering action box `id`. */
function openGathered(id) {
  const action = (props.layout?.drafts ?? []).find((d) => d.id === id)?.action
  const g = GATHERING.find((x) => x.action === action)
  if (g) g.open.value = id
}
watch(gatheredCounts, (now, before = {}) => {
  const fresh = Object.keys(now).find((id) => now[id] >= 2 && id in before && before[id] < 2)
  if (!fresh) return
  if (editedArrow.value) pendingGathered = fresh
  else openGathered(fresh)
}, { immediate: true })
watch(editedArrow, (now) => {
  if (now || !pendingGathered) return
  openGathered(pendingGathered)
  pendingGathered = null
})
// the Draw figures box whose form is open
const figureDraft = ref(null)
// the Sweep box whose form is open
const sweepDraft = ref(null)

// An existing output step whose form is open, by id: a figure step in the Draw figures form,
// a simulate or sweep step in the Sweep form (a simulate may become a sweep and back).
const OUTPUT_FORMS = { figure: 'figure', simulate: 'sweep', sweep: 'sweep' }
const editedFigure = ref(null)
const editedSweep = ref(null)
// a set step, and a reduction chosen by hand, whose form is open on it (#517)
const editedSet = ref(null)
const editedReduction = ref(null)
const byHand = (step) => step?.kind === 'reduction'
  && step.settings?.param_reduction_options?.method === 'manual'
const stepById = (id) => (id ? props.steps.find((s) => s.id === id) ?? null : null)
const editedFigureStep = computed(() => stepById(editedFigure.value))
const editedSweepStep = computed(() => stepById(editedSweep.value))

// The step kinds whose settings the Configure dialog (App) changes: the analyses a left-hand
// tab runs. A manual reduction, set, sweep and figure step have their own forms here.
const CONFIGURED = ['calibration', 'sensitivity', 'uq', 'emulation', 'identifiability',
  'reduction']

/**
 * Edit the settings of the step `id`: the one entry for "change this step's settings" (a
 * click on its box, and a chart menu's Edit settings). An output step opens its own form here
 * and the form's Save rewrites it in place; a shared fit step opens its detail, which edits it; an
 * analysis step opens the Configure dialog
 * (`configure-step`, App); any other step is selected, so its panel on the left opens on it
 * (`select-step`). Returns which form opened ('figure', 'sweep') or null.
 */
function editStep(id) {
  const step = stepById(id)
  const form = OUTPUT_FORMS[step?.kind] ?? (step?.kind === 'set' ? 'set'
    : byHand(step) ? 'reduction' : null)
  if (form === 'figure') editedFigure.value = id
  else if (form === 'sweep') editedSweep.value = id
  else if (form === 'set') editedSet.value = step
  else if (form === 'reduction') editedReduction.value = step
  // a shared fit step has no model or panel: its ties and optimiser are edited in its detail
  else if (step?.kind === 'shared_fit') inspected.value = id
  else if (CONFIGURED.includes(step?.kind ?? 'calibration')) emit('configure-step', id)
  else emit('select-step', id)
  return form
}
defineExpose({ editStep })
function openSweep(id) {
  sweepDraft.value = id
  emit('draft-action', { draft: id, model: null, sweep: true })
}

/** New step dropped on the chart: a box there (a new column in a gap, moving the boxes right
 * of it on); after the target, a simulation or a Simulate or Sweep box, whose form opens, or
 * a Draw figures box. A model box or an action box from the step prep box carries its model
 * or action. */
async function onAddDraft({ col = null, row = null, shift = null, onTarget = false, model = null,
  action = null }) {
  if (!props.editor) return
  editError.value = ''
  const draft = await props.editor.addDraft(col, row, onTarget, model, action)
  if (!draft) return
  if (shift && Object.keys(shift).length) editError.value = await props.editor.placeMany(shift)
  if (onTarget && (!action || action === 'simulate')) simulate({ id: draft })
  else if (action === 'sweep') openSweep(draft)
  // a box with a form of its own opens it, as a click on it would; a Choose a parameter set
  // by cost box waits for the steps drawn into it (below)
  else if (action === 'set') setDraft.value = draft
  else if (action === 'figure') figureDraft.value = draft
  // a model box asks straight away what it does, as a click on it would
  else if (model && !action) choosing.value = { id: draft, model }
  prepOpen.value = false
}

/** A new step clicked: a model box asks what it does; an action box opens its form; a
 * plain new step is what the next run makes. */
function onSelectDraft(id) {
  const d = (props.layout?.drafts ?? []).find((x) => x.id === id)
  if (!d) return
  // one whose analysis was chosen opens on it again (Discard asks anew)
  if (props.kept[id]) emit('draft-action', { draft: id, model: d.model ?? null, panel: props.kept[id] })
  else if (d.model) choosing.value = d
  else if (d.action === 'set') setDraft.value = id
  else if (d.action === 'combine') combineDraft.value = id
  else if (d.action === 'shared_fit') sharedFitDraft.value = id
  else if (d.action === 'figure') figureDraft.value = id
  else if (d.action === 'simulate') simulate(d)
  else if (d.action === 'sweep') openSweep(id)
  else props.editor?.chooseDraft(id)
}

// the Choose parameters form, open on the waiting box
const choosingParams = ref(null)
// The form opens by itself once on a box waiting for it, as soon as the study has the
// params_for_id it chooses from; closed, the waiting message's button opens it again.
let paramsOpenedFor = null
watch(() => [props.reductionDraft, props.studyHasParams], ([draft, hasParams]) => {
  if (!draft || !hasParams || draft === paramsOpenedFor) return
  paramsOpenedFor = draft
  choosingParams.value = draft
}, { immediate: true })
/** An orange box's Calibrate these: a calibration box right of it, fitting only what it keeps,
 * opened in the Calibration tab. */
async function calibrateReduction(stepId) {
  editError.value = props.editor?.calibrateReduction
    ? await props.editor.calibrateReduction(stepId) : 'editing is not available'
}
/** The Choose parameters form's save: the reduction made or changed, then (its Save and
 * calibrate) a calibration of it. */
async function saveChosenParams(form) {
  const why = props.editor ? await props.editor.chooseParameters(form) : 'editing is not available'
  if (why) return why
  if (form.draft) onParamsChosen()
  if (form.calibrate) await calibrateReduction(form.draft ?? form.stepId)
  return ''
}
function onParamsChosen() {
  choosingParams.value = null
  emit('reduction-made')
}

function onChoose({ panel, simulation, chooseParams }) {
  const d = choosing.value
  choosing.value = null
  if (!d) return
  if (chooseParams) emit('draft-action', { draft: d.id, model: d.model ?? null, chooseParams: true })
  else if (simulation) simulate(d)
  // an analysis is set up in the Configure dialog, run with the workflow or at once
  else emit('draft-action', { draft: d.id, model: d.model, panel, configure: true })
}

/** "New step" dragged from its button onto the chart. */
function onNewStepDragStart(event) {
  event.dataTransfer.setData('application/x-cuflynx-new-step', 'new')
  event.dataTransfer.effectAllowed = 'copy'
}

/** Rename the inspected step; the dialog stays on it under its new name. */
async function onRename(step, to) {
  const why = props.renameStep ? await props.renameStep(step, to) : 'renaming is not available'
  if (!why) inspected.value = to.trim()
  return why
}

function fromDetail(event, id) {
  inspected.value = null
  emit(event, id)
}

const options = computed(() => {
  const listed = props.workflows.map((w) => ({
    value: w.path,
    label: `${w.name} (${w.steps.length} step${w.steps.length === 1 ? '' : 's'})`,
  }))
  if (props.openPath && !listed.some((o) => o.value === props.openPath)) {
    listed.unshift({ value: props.openPath, label: props.openPath.split(/[\\/]/).slice(-2).join('/') })
  }
  return listed
})

// What the picker offers below the workflows: start one, or open one from elsewhere. Picking
// one does it and leaves the picker on the open workflow.
const FILE_ACTIONS = [
  { value: 'action:new', label: 'New workflow…', icon: 'pi pi-plus', testid: 'workflow-new', first: true, action: true },
]
// the Open ▾ menu beside the picker: a workflow from elsewhere; `act` names the panel's own
const OPEN_ACTIONS = [
  { act: 'openFile', label: 'Open file…', icon: 'pi pi-folder-open', testid: 'workflow-open-path' },
  { act: 'upload', label: 'Upload…', icon: 'pi pi-upload', testid: 'workflow-upload-pick' },
  { act: 'history', label: 'Reopen a run…', icon: 'pi pi-history', testid: 'workflow-reopen-run' },
]
const openMenu = ref(false)
const openWrap = ref(null)
function onOpenOutside(event) {
  if (openMenu.value && !openWrap.value?.contains(event.target)) openMenu.value = false
}
onMounted(() => document.addEventListener('pointerdown', onOpenOutside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onOpenOutside))
function onOpenAction(file, act) {
  openMenu.value = false
  file[act]()
}
// bumped after an action, so the picker shows the open workflow again rather than the action
const pickKey = ref(0)
// the colour key's categories the chart draws (WorkflowDiagram's `key`)
const keyCategories = ref([])
/** A pick in the picker: open that workflow, or start a new one. */
function onPick(value) {
  if (!value || value === props.openPath) return
  if (!value.startsWith('action:')) {
    emit('open-workflow', value)
    return
  }
  pickKey.value++
  if (value === 'action:new') emit('new-workflow')
}

const doomed = computed(() => props.pendingDelete?.deleted ?? [])
const deleting = computed(() => deleteLines(props.pendingDelete))

// Copy and paste a step: the box's and the step window's Copy paste a copy right below it;
// Ctrl/Cmd+C on the box last clicked (else the step being edited) copies it and Ctrl/Cmd+V
// pastes it (not while typing).
const clipboard = ref(null)
const picked = ref(null)

// The step picked on the chart (a click on its box), and where it can be looked at: an
// analysis a left-hand tab runs has its Output plots, Progress and Analysis (each opening the
// step on that tab); every step has its details. Shown only while a step is picked, in the
// chart's own row above it, so it takes no room.
const VIEWS = [
  { tab: 'plots', label: 'Output plots', icon: 'pi pi-chart-line' },
  { tab: 'progress', label: 'Progress', icon: 'pi pi-history' },
  { tab: 'analysis', label: 'Analysis', icon: 'pi pi-chart-bar' },
]
const ANALYSIS_KINDS = ['calibration', 'sensitivity', 'uq', 'emulation', 'identifiability']
const pickedStep = computed(() => stepById(picked.value))
// whether the picked step has plots of its own (an analysis): a step without shows only Details
const pickedHasViews = computed(() =>
  !!pickedStep.value && ANALYSIS_KINDS.includes(pickedStep.value.kind ?? 'calibration'))
async function onCopy(id) {
  editError.value = props.copyStep ? await props.copyStep(id) : 'copying is not available'
}
function isTyping(el) {
  return !!el && (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName))
}
function onKey(e) {
  if (!(e.ctrlKey || e.metaKey) || e.altKey || isTyping(e.target)) return
  const key = e.key.toLowerCase()
  const id = picked.value ?? attrs.selected
  if (key === 'c' && props.steps.some((s) => s.id === id) && !window.getSelection()?.toString()) {
    clipboard.value = id
  } else if (key === 'v' && clipboard.value && !props.busy && !props.running && !blank.value) {
    e.preventDefault()
    onCopy(clipboard.value)
  }
}
onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="workflow-view" data-testid="workflow-view-pane">
    <WorkflowPanel
      v-bind="$attrs"
      :busy="busy"
      :run-blocked="blank || empty"
      :blank="blank"
      :picked="pickedStep?.id ?? null"
      :save-description="editor?.setDescription ?? null"
      :save-parameter-set="editor?.saveParameterSet ?? null"
      @edit-input="(p) => emit('edit-input', p)"
      @pick-input="(p) => emit('pick-input', p)"
    >
      <template #header="file">
        <Select
          :key="pickKey"
          :model-value="openPath"
          :options="[...options, ...FILE_ACTIONS]"
          option-label="label"
          option-value="value"
          size="small"
          scroll-height="24rem"
          class="wv-pick"
          placeholder="Open or start a workflow"
          :disabled="busy || running"
          data-testid="workflow-pick"
          @update:model-value="onPick"
        >
          <template #option="{ option }">
            <span
              :class="{ 'wv-pick-action': option.action, 'wv-pick-first': option.first }"
              :data-testid="option.testid"
            >
              <i v-if="option.icon" :class="option.icon" aria-hidden="true" />
              {{ option.label }}
            </span>
          </template>
        </Select>
        <div ref="openWrap" class="wv-open">
          <Button
            label="Open"
            icon="pi pi-folder-open"
            size="small"
            text
            aria-haspopup="menu"
            :aria-expanded="openMenu"
            :disabled="running"
            title="Open a workflow file, upload one, or reopen a run"
            aria-label="Open"
            data-testid="workflow-open-menu"
            @click="openMenu = !openMenu"
          ><i class="pi pi-folder-open" aria-hidden="true" /> <span class="wv-label">Open</span> <i class="pi pi-chevron-down wv-caret" aria-hidden="true" /></Button>
          <div v-if="openMenu" class="wv-open-menu" role="menu">
            <Button
              v-for="a in OPEN_ACTIONS"
              :key="a.act"
              :label="a.label"
              :icon="a.icon"
              size="small"
              text
              role="menuitem"
              :data-testid="a.testid"
              @click="onOpenAction(file, a.act)"
            />
          </div>
        </div>
      </template>
      <template #toolbar>
        <div class="wv-new-steps">
          <Button
            label="New step"
            icon="pi pi-plus"
            size="small"
            outlined
            :disabled="running"
            title="Click: choose a model box or an action box to drag onto the workflow. Drag this button: a plain new step (after the target: a simulation)."
            aria-label="New step"
            draggable="true"
            class="wv-new-step"
            data-testid="workflow-new-step"
            @dragstart="onNewStepDragStart"
            @click="prepOpen = !prepOpen"
          />
          <!-- the chart's dashed box shows where the next run lands; this only says it -->
          <i
            v-if="!blank && target.mode === 'new_step'"
            class="pi pi-hourglass wv-hint-icon"
            :title="target.draft ? `Waiting: whatever you run next becomes ${target.draft}.`
              : 'Waiting: whatever you run next is added as a new step.'"
            data-testid="workflow-waiting"
          />
          <i
            v-else-if="!blank"
            class="pi pi-info-circle wv-hint-icon"
            title="A run from a panel changes the step of its kind already here; New step adds one instead."
            data-testid="workflow-run-hint"
          />
        </div>
      </template>
      <template #steps="run">
        <Message
          v-if="blank"
          severity="info"
          :closable="false"
          data-testid="workflow-new-blank"
        >
          New workflow: put boxes on it with New step, or run a panel (Calibration,
          Sensitivity, Uncertainty, …) to make its first step. The open workflow is kept.
          <div class="wv-confirm">
            <Button
              label="Cancel"
              size="small"
              text
              data-testid="workflow-new-cancel"
              @click="emit('cancel-new-workflow')"
            />
          </div>
        </Message>
        <WorkflowStepPrep
          v-if="prepOpen"
          :workflow="blank ? blankWorkflow : ($attrs.described?.workflow ?? null)"
          :step-kinds="stepKinds"
          :target-modules="blank ? [] : targetModules"
          @place="(box) => onAddDraft(box)"
          @close="prepOpen = false"
        />
        <Message
          v-if="pendingDelete"
          severity="warn"
          :closable="false"
          data-testid="workflow-confirm-delete"
        >
          Delete <strong>{{ pendingDelete.step }}</strong>?
          <ul class="wv-delete-lines">
            <li v-for="row in deleting.reverts" :key="row.step" data-testid="workflow-delete-revert">
              {{ revertWords(row) }}
            </li>
            <li v-if="deleting.also.length" data-testid="workflow-delete-also">
              {{ deleting.also.join(', ') }} {{ deleting.also.length === 1 ? 'goes' : 'go' }} too:
              {{ deleting.also.length === 1 ? 'it cannot' : 'they cannot' }} run without it.
            </li>
          </ul>
          Results stay in the run directory.
          <div class="wv-confirm">
            <Button
              :label="deleting.also.length ? 'Delete them' : 'Delete'"
              size="small"
              severity="danger"
              outlined
              data-testid="workflow-confirm-delete-yes"
              @click="emit('confirm-delete')"
            />
            <Button
              label="Cancel"
              size="small"
              text
              data-testid="workflow-confirm-delete-no"
              @click="emit('cancel-delete')"
            />
          </div>
        </Message>
        <Message
          v-if="removingArrow"
          severity="warn"
          :closable="false"
          data-testid="workflow-confirm-unlink"
        >
          Remove the arrow <strong>{{ removingArrow.source }} → {{ removingArrow.target }}</strong>?
          {{ removingArrow.target }} stops taking
          <span data-testid="workflow-unlink-keys">{{ removingWords }}</span> from
          {{ removingArrow.source }}.
          <div class="wv-confirm">
            <Button
              label="Remove"
              size="small"
              severity="danger"
              outlined
              :disabled="busy || running || unlinking"
              data-testid="workflow-confirm-unlink-yes"
              @click="confirmUnlink"
            />
            <Button
              label="Cancel"
              size="small"
              text
              :disabled="unlinking"
              data-testid="workflow-confirm-unlink-no"
              @click="removingArrow = null"
            />
          </div>
        </Message>
        <Message
          v-if="editError"
          severity="error"
          closable
          data-testid="workflow-edit-error"
          @close="editError = ''"
        >
          {{ editError }}
        </Message>
        <Message
          v-if="simulationDraft"
          severity="info"
          :closable="false"
          data-testid="workflow-simulation-waiting"
        >
          Simulation <strong>{{ simulationDraft }}</strong>: runs the model over its obs_data's
          protocol; what varies is that protocol's <code>params_to_change</code> (edit it with the
          obs_data's Edit). It records the variables the obs_data's items name.
          <template v-if="!studyHasObs"> Give it an obs_data in Imports first.</template>
          <div class="wv-confirm">
            <Button
              :label="studyHasObs ? 'Open the obs_data' : 'Write its obs_data'"
              icon="pi pi-file-edit"
              size="small"
              text
              data-testid="workflow-simulation-edit-obs"
              @click="emit('edit-obs-data')"
            />
            <Button
              label="Add simulation"
              size="small"
              :disabled="!studyHasObs || busy || running"
              outlined
              data-testid="workflow-simulation-add"
              @click="addSimulation"
            />
            <Button label="Not now" size="small" text @click="emit('simulation-made', true)" />
          </div>
        </Message>
        <Message
          v-if="reductionDraft"
          severity="info"
          :closable="false"
          data-testid="workflow-reduction-waiting"
        >
          Choose parameters <strong>{{ reductionDraft }}</strong>: keeps the entries of the
          study's params_for_id you tick, chosen by hand, for a calibration to take.
          <template v-if="!studyHasParams"> Give it a params_for_id in Imports first.</template>
          <div class="wv-confirm">
            <Button
              label="Choose parameters"
              size="small"
              :disabled="!studyHasParams || busy || running"
              outlined
              data-testid="workflow-reduction-choose"
              @click="choosingParams = reductionDraft"
            />
            <Button label="Not now" size="small" text @click="emit('reduction-made', true)" />
          </div>
        </Message>
        <Message
          v-if="editNotice"
          severity="info"
          closable
          data-testid="workflow-edit-notice"
          @close="editNotice = ''"
        >
          {{ editNotice }}
        </Message>
        <div
          v-if="activity"
          class="wv-activity"
          role="status"
          aria-live="polite"
          data-testid="workflow-activity"
        >
          <i class="pi pi-spin pi-spinner" aria-hidden="true" /> {{ activity }}
        </div>
        <WorkflowDiagram
          :class="{ 'wv-dimmed': opening }"
          :steps="blank ? [] : steps"
          :details="blank ? {} : details"
          :states="blank ? {} : states"
          :storage-key="openPath"
          :results="blank ? {} : results"
          :value-notes="blank ? {} : valueNotes"
          :target="blank ? null : workflowTarget"
          :figures="blank ? [] : figures"
          :active="clickedEdge"
          :origins="blank ? null : origins"
          :editing="blank ? null : editing"
          :run-tab="runTab"
          :next-run-new="blank || nextRunNew"
          :doomed="blank ? [] : doomed"
          :unsaved="blank ? [] : Object.keys(kept)"
          @discard-kept="(id) => emit('discard-kept', id)"
          :layout="blank ? null : layout"
          :busy="busy || running"
          @open="(id) => emit('open-step', id)"
          @pick="(id) => { picked = id; emit('pick', id) }"
          :can-run="!!run.canRun && !blank && !empty"
          :can-rename="!!renameStep"
          @select="editStep"
          @edit-step="editStep"
          @inspect="(id) => (inspected = id)"
          @rename="(id) => (inspected = id)"
          @run-only="(id) => run.run({ only: id })"
          @run-from="(id) => run.run({ fromStep: id })"
          @delete="(id) => emit('delete-step', id)"
          @copy="onCopy"
          @place="({ node, col, row }) => onEdit('place', node, col, row)"
          @connect="onConnect"
          @edit-edge="onEditEdge"
          @remove-edge="(a) => (removingArrow = a)"
          @select-draft="onSelectDraft"
          @refused="(why) => (editError = why)"
          @notice="(what) => (editNotice = what)"
          @delete-draft="(id) => onEdit('deleteDraft', id)"
          @place-many="(positions) => onEdit('placeMany', positions)"
          @name-column="({ col, name }) => onEdit('nameColumn', col, name)"
          @shift-columns="(from) => onEdit('shiftColumnNames', from)"
          @add-draft="onAddDraft"
          @choose-step="prepOpen = true"
          @calibrate-reduction="calibrateReduction"
          @setup-sweep="(id) => simulate({ id })"
          @open-target="emit('open-step-view', 'target')"
          @edge="(e) => (clickedEdge = e)"
          @figure="(id) => (clickedFigure = figures.find((f) => f.id === id) ?? null)"
          @origin="onOrigin"
          @new-step-instead="emit('new-step-instead')"
          @key="(ks) => (keyCategories = ks)"
        >
          <!-- the colour key, a card in the chart's corner, covering no strip of it -->
          <template #overlay>
            <WorkflowKey v-if="$attrs.described?.loaded && !blank" :present="keyCategories" />
          </template>
          <!-- a blank chart for a new workflow; the open one is kept until a run makes the new one -->
          <template #corner>
            <Button
              v-if="$attrs.described?.loaded && !blank"
              label="New workflow"
              icon="pi pi-plus"
              size="small"
              outlined
              title="Start a new workflow on a blank chart (the open one is kept)"
              data-testid="workflow-new-corner"
              @click="emit('new-workflow')"
            />
          </template>
          <!-- only for a picked step, in the row above the chart (it takes no room of its own):
               the picked box is marked on the chart, with its state, so this only acts on it -->
          <template #bar>
            <div v-if="pickedStep && !blank" class="wv-picked" data-testid="workflow-picked-bar">
              <template v-if="pickedHasViews">
                <Button
                  v-for="v in VIEWS"
                  :key="v.tab"
                  :label="v.label"
                  :icon="v.icon"
                  size="small"
                  text
                  :data-testid="`workflow-picked-${v.tab}`"
                  @click="emit('open-step', pickedStep.id, v.tab)"
                />
              </template>
              <Button
                label="Details"
                icon="pi pi-info-circle"
                size="small"
                text
                data-testid="workflow-picked-details"
                @click="inspected = pickedStep.id"
              />
            </div>
          </template>
        </WorkflowDiagram>
        <WorkflowEdgeDetail
          :edge="clickedEdge"
          :figure="clickedFigure"
          :origin="openOrigin"
          :boxes="origins?.boxes ?? []"
          :origin-kinds="origins?.editable && editor ? (origins.origins ?? []) : []"
          :save-origin="(form) => editor ? editor.setValueOrigin(form) : Promise.resolve('editing is not available')"
          :calibrate-value="(form) => editor?.calibrateValue ? editor.calibrateValue(form) : Promise.resolve('editing is not available')"
          :edit-values="(form) => editor?.editValues ? editor.editValues(form) : Promise.resolve('editing is not available')"
          :python-derivations="editor?.setPythonDerivation ? { read: editor.pythonDerivation, save: editor.setPythonDerivation, remove: editor.removePythonDerivation } : null"
          :calibrations="steps.filter((s) => (s.kind ?? 'calibration') === 'calibration').map((s) => s.id)"
          @close="clickedEdge = null; clickedFigure = null; clickedOrigin = null"
          @step="(id) => { clickedOrigin = null; emit('open-step', id) }"
          @edit-step="(id) => { clickedOrigin = null; editStep(id) }"
          @open-origin="onOrigin"
        />
        <WorkflowDraftChoice
          :draft="choosing"
          :panels="draftPanels"
          :model-words="choosing ? modelShort(choosing.model) : ''"
          :manual-reduction="manualReduction"
          @choose="onChoose"
          @close="choosing = null"
        />
        <WorkflowSetValuesForm
          :draft="setDraft"
          :step="setDraft ? null : editedSet"
          :parameters-offered="parametersOffered"
          :save="(form) => editor ? editor.setValues(form) : Promise.resolve('editing is not available')"
          :busy="busy || running"
          @close="setDraft = null; editedSet = null"
        />
        <WorkflowChooseParamsForm
          :draft="choosingParams"
          :step="choosingParams ? null : editedReduction"
          :load="(stepId) => editor ? editor.reductionCandidates(stepId) : Promise.reject(new Error('editing is not available'))"
          :save="saveChosenParams"
          :busy="busy || running"
          @close="choosingParams = null; editedReduction = null"
        />
        <WorkflowCombineForm
          :draft="combineDraft"
          :inputs="combineInputs"
          :save="(form) => editor ? editor.combine(form) : Promise.resolve('editing is not available')"
          :busy="busy || running"
          @close="combineDraft = null"
        />
        <WorkflowSharedFitMakeForm
          :draft="sharedFitDraft"
          :inputs="sharedFitInputs"
          :save="(form) => editor ? editor.makeSharedFit(form) : Promise.resolve('editing is not available')"
          :busy="busy || running"
          @close="sharedFitDraft = null"
          @made="(id) => { inspected = id }"
        />
        <WorkflowFigureForm
          :draft="figureDraft"
          :step="editedFigureStep"
          :steps="steps"
          :load="() => editor ? editor.figureFunctions() : Promise.reject(new Error('editing is not available'))"
          :save="(form) => editor ? editor.makeFigure(form) : Promise.resolve('editing is not available')"
          :open-script="(form) => editor ? editor.openFigureScript(form) : Promise.reject(new Error('editing is not available'))"
          :write-script="(form) => editor ? editor.writeFigureScript(form) : Promise.reject(new Error('editing is not available'))"
          :plot="(form) => editor ? editor.plotFigure(form) : Promise.reject(new Error('editing is not available'))"
          :busy="busy || running"
          @close="figureDraft = null; editedFigure = null"
        />
        <WorkflowSweepForm
          :draft="sweepDraft"
          :step="editedSweepStep"
          :load="studyHasParams && editor ? () => editor.reductionCandidates() : null"
          :parameters-offered="parametersOffered"
          :obs-data="studyObsData"
          :save="(form) => editor ? editor.makeSweep(form) : Promise.resolve('editing is not available')"
          :busy="busy || running"
          @edit-obs-data="emit('edit-obs-data')"
          @close="sweepDraft = null; editedSweep = null"
        />
        <WorkflowLinkEditor
          :arrow="editedArrow"
          :steps="chartSteps"
          :details="details"
          :link-kinds="linkKinds"
          :pending-links="layout?.links ?? []"
          :fixed-parameters="fixedParameters"
          :fixed-all="fixedAll"
          :save="(a) => editor ? editor.link(a) : Promise.resolve('editing is not available')"
          :remove="(a) => editor ? editor.unlink(a) : Promise.resolve('editing is not available')"
          :busy="busy || running"
          @close="editedArrow = null"
        />
        <WorkflowStepDetail
          :step="inspectedStep"
          :steps="steps"
          :detail="inspectedStep ? details[inspectedStep.id] : null"
          :result="inspectedStep ? results[inspectedStep.id] : null"
          :state="inspectedStep ? (states[inspectedStep.id] ?? 'not_run') : 'not_run'"
          :busy="busy || running"
          :rename="renameStep ? onRename : null"
          :save-settings="saveStepSettings"
          :save-shared-fit="saveSharedFit"
          :described="$attrs.described ?? null"
          :calibration-defaults="calibrationDefaults"
          :gradient-sources="gradientSources"
          :ad-available="adAvailable"
          :read-input="readStepInput"
          @edit-input="(p) => fromDetail('edit-input', p)"
          @pick-input="(p) => emit('pick-input', p)"
          :can-run="run.canRun"
          :running="run.running"
          @close="inspected = null"
          @run="(which) => { inspected = null; run.run(which) }"
          @cancel="run.cancel()"
          @select="(id) => { inspected = null; editStep(id) }"
          @open-view="(id) => fromDetail('open-step-view', id)"
          @delete="(id) => fromDetail('delete-step', id)"
          @copy="(id) => { inspected = null; onCopy(id) }"
        />
      </template>
    </WorkflowPanel>
  </div>
</template>

<style scoped>
.wv-picked {
  display: inline-flex;
  align-items: center;
  gap: 0.1rem;
  max-width: 100%;
  flex-wrap: nowrap;
  overflow: hidden;
  white-space: nowrap;
  padding: 0 0.2rem;
  border: 1px solid var(--p-content-border-color, #555);
  border-radius: 6px;
}
.workflow-view {
  padding: 0.5rem 0.75rem 0;
  overflow: auto;
  flex: 1;
  min-height: 0;
  /* a column whose panel fills it, so the chart (WorkflowDiagram) takes the room left below
     the controls and messages and the view itself need not scroll */
  display: flex;
  flex-direction: column;
}
.workflow-view > * {
  flex-shrink: 0;
}
.workflow-view > .workflow-panel {
  flex: 1 0 auto;
}
/* the picker shrinks first as the bar narrows (WorkflowPanel's wf-bar container), its
   text ellipsised; the buttons keep their width until they drop their labels */
.wv-pick {
  flex: 0 1 auto;
  min-width: 14rem;
  max-width: 24rem;
}
.wv-open {
  position: relative;
  flex-shrink: 0;
}
@container wf-bar (max-width: 52rem) {
  .wv-pick {
    min-width: 9rem;
  }
}
@container wf-bar (max-width: 48rem) {
  .wv-label,
  .wv-new-step :deep(.p-button-label) {
    display: none;
  }
}
@container wf-bar (max-width: 28rem) {
  .wv-pick {
    min-width: 6rem;
  }
}
.wv-caret {
  font-size: 0.65rem;
}
.wv-activity {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  padding: 0.3rem 0.6rem;
  font-size: 0.8rem;
  border-radius: 4px;
  color: var(--p-primary-color, #10b981);
  background: color-mix(in srgb, var(--p-primary-color, #10b981) 10%, transparent);
}
.wv-dimmed {
  opacity: 0.4;
  pointer-events: none;
  transition: opacity 0.2s 0.2s;
}
.wv-open-menu {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  z-index: 20;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  min-width: 11rem;
  padding: 0.3rem;
  border: 1px solid var(--p-content-border-color, #444);
  border-radius: 6px;
  background: var(--p-content-background, #1e1e1e);
  box-shadow: 0 4px 14px rgb(0 0 0 / 25%);
  white-space: nowrap;
}
.wv-open-menu :deep(.p-button) {
  justify-content: flex-start;
}
/* the picker's actions, below the workflows */
.wv-pick-action {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
}
.wv-pick-action i {
  font-size: 0.8rem;
  opacity: 0.75;
}
.wv-new-steps {
  display: flex;
  gap: 0.3rem;
  align-items: center;
}
.wv-hint-icon {
  font-size: 0.85rem;
  opacity: 0.6;
  cursor: help;
}
.wv-new-step {
  cursor: grab;
}
.wv-hint {
  font-size: 0.78rem;
  opacity: 0.75;
}
.wv-delete-lines {
  margin: 0.3rem 0;
  padding-left: 1.2rem;
}
.wv-confirm {
  display: flex;
  gap: 0.4rem;
  margin-top: 0.4rem;
}
</style>
