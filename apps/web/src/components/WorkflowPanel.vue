<script setup>
/**
 * The Workflow tab: open a calibration workflow (its JSON file, or a run
 * directory, which holds the one it ran), run all of it or part of it, and read
 * what the selected tab was given by earlier steps.
 *
 * All of a workflow is circulatory_autogen's: what a step calibrates, how its
 * values are named in the target, the run itself and the run directory. This
 * panel only shows what the server reports from CA.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useLate } from '../lib/late'
import { KIND_WORDS, SOURCE_WORDS, cellmlFile, externalFile, modelLabel } from '../stores/useWorkflow'
import { errorMessage, workflowExportUrl } from '../lib/api'
import Button from 'primevue/button'
import Message from 'primevue/message'
import Textarea from 'primevue/textarea'
import FileBrowserDialog from './FileBrowserDialog.vue'

const props = defineProps({
  described: { type: Object, default: () => ({ loaded: false }) },
  tabs: { type: Array, default: () => [] },
  selected: { type: String, default: null },
  // the step picked on the chart (a click on its box): the run menu's step runs are its,
  // else the selected step's
  picked: { type: String, default: null },
  view: { type: Object, default: null },
  states: { type: Object, default: () => ({}) },
  jobState: { type: String, default: 'idle' },
  currentStep: { type: String, default: null },
  // This run's state of each step it runs ({id: 'queued' | 'running' | 'done' | ...}).
  jobStates: { type: Object, default: () => ({}) },
  jobError: { type: String, default: '' },
  jobNotices: { type: Array, default: () => [] },
  lines: { type: Array, default: () => [] },
  error: { type: String, default: '' },
  busy: { type: Boolean, default: false },
  // No run of the open workflow now (the Workflow view shows a new, blank one).
  runBlocked: { type: Boolean, default: false },
  // The blank chart of New workflow (#512): its steps area (New step, the chart) is shown
  // even with no workflow open, so the first box can be put on it before any run.
  blank: { type: Boolean, default: false },
  offered: { type: Object, default: null },
  // What updating the workflow from an archive did ({written, added, held, conflicts, backup}).
  updated: { type: Object, default: null },
  // A step's parameters nothing gives a value ({step_id, names}), for its protocol to set.
  unset: { type: Object, default: null },
  // The background build of the tabs (useWorkflow.warmUp): paused asks whether to go on.
  warmUp: { type: Object, default: null },
  workingDir: { type: String, default: '' },
  moduleLibraryDirs: { type: Array, default: () => [] },
  // the physiome-modules release libcuflynx pins (GET /api/config pinned_module_library), or null
  pinnedModuleLibrary: { type: Object, default: null },
  mpiexecAvailable: { type: Boolean, default: true },
  // The top bar's Cores, which a workflow run uses.
  globalCores: { type: Number, default: 1 },
  // The run's provenance ({svg, graph} URLs), once CA has written it.
  provenance: { type: Object, default: null },
  // Set the workflow's description (async; '' when done, else why not); null: not editable.
  saveDescription: { type: Function, default: null },
  // Write the run as the library model's parameter set (async; '' when done, else why not); null: not offered.
  saveParameterSet: { type: Function, default: null },
})
const emit = defineEmits([
  'open',
  'update-offered',
  'select',
  'run',
  'cancel',
  'open-settings',
  // {stepId, role: 'obs_data', preselect}: edit a step's obs_data in the protocol editor
  'edit-input',
  // {stepId, role, file}: give a step a file of its own
  'pick-input',
  // true: build every tab ahead; false: none (a click builds its own)
  'build-tabs',
])

/** Seconds as "35 s" or "6 min". */
function duration(seconds) {
  if (!(seconds > 0)) return 'a moment'
  return seconds < 90 ? `${Math.round(seconds)} s` : `${Math.round(seconds / 60)} min`
}

// the picker's "Open file…": a file browser in the working dir, with a box for a typed path
const browseFile = ref(false)
const browseRun = ref(false)
const showLog = ref(false)
const fileInput = ref(null)
const loaded = computed(() => !!props.described?.loaded)
// An archive's workflow (#636), offered whether or not another is open, until it is the open one.
const showOffer = computed(() => !!props.offered && props.described?.path !== props.offered.path)
const baseName = (path) => path.split(/[\\/]/).pop()
// The values changed in PhLynx that a step gives, which an update does not write.
const heldLine = (held) =>
  held.map((h) => `${h.name} = ${h.value}${h.units ? ` ${h.units}` : ''} (${h.steps.join(', ')})`)
    .join('; ')
// Each import has its own notice: closing one leaves the next to show, also at the same path.
const importCount = ref(0)
watch(() => props.offered, () => { importCount.value += 1 })
// How the study's model differs from the one the archive's workflow runs.
const differsLine = computed(() => {
  const d = props.offered?.model_differs
  if (!d) return ''
  const shown = d.values.slice(0, 5).map((v) => {
    const units = v.units && v.units !== 'dimensionless' ? ` ${v.units}` : ''
    return `${v.name} is ${v.study}${units} in the study and ${v.other}${units} in the workflow`
  })
  const more = d.values.length - shown.length
  if (more) shown.push(`${more} more value${more === 1 ? ' differs' : 's differ'}`)
  if (d.equations || !shown.length) shown.push(d.equations ? 'the equations differ' : 'a value differs')
  return shown.join('; ')
})
const updatedLine = computed(() => {
  const u = props.updated
  if (!u) return ''
  const count = (n, what) => `${n} ${what}${n === 1 ? '' : 's'}`
  return u.written.length || u.added.length
    ? `${count(u.written.length, 'file')} replaced, ${count(u.added.length, 'file')} added.`
    : 'it had nothing the workflow did not have already.'
})
const calibratedTitle = computed(() =>
  targetFile.value
    ? `A complete run writes the merged values as a parameters file beside ${targetFile.value}; run the model from it with external_parameters_file`
    : targetCellml.value
    ? `A complete run writes the merged values beside ${targetCellml.value}, as <name>_calibrated_parameters.json and the calibrated CellML`
    : "A complete run writes the merged values as <name>_calibrated_parameters.json beside the target's parameters file",
)
const running = computed(() => props.jobState === 'running')
// A workflow in a library model's parameterisations/<set>/ folder writes that set (libcuflynx's
// default-set writer): shown while the set is not the workflow's result for its inputs now.
const parameterSet = computed(() => props.described?.parameter_set ?? null)
const setName = computed(() =>
  parameterSet.value?.parameterisation === 'default' ? "the model's default set"
  : `the model's ${parameterSet.value?.parameterisation} set`)
const setStale = computed(() => {
  const reasons = parameterSet.value?.stale ?? []
  const shown = reasons.slice(0, 3)
  if (reasons.length > shown.length) shown.push(`${reasons.length - shown.length} more`)
  return shown.join('; ')
})
const runComplete = computed(() => !!props.described?.status?.complete)
const canSaveSet = computed(() => runComplete.value && !running.value && !props.busy && !savingSet.value)
const savingSet = ref(false)
const setError = ref('')
const savedSet = ref('')
// the set's files a save replaces, asked about before any is overwritten
const confirmingSet = ref(false)
const setReplaces = computed(() => (parameterSet.value?.replaces ?? []).map(baseName))
watch(() => props.described?.path, () => {
  setError.value = ''
  savedSet.value = ''
  confirmingSet.value = false
})
// Save asks first when the set's files exist; only Replace sends replace
function askOrSave() {
  if (setReplaces.value.length) confirmingSet.value = true
  else saveSet(false)
}
async function saveSet(replace) {
  confirmingSet.value = false
  savingSet.value = true
  setError.value = ''
  const path = parameterSet.value.parameters
  try {
    setError.value = (await props.saveParameterSet(replace)) || ''
    savedSet.value = setError.value ? '' : path
  } finally {
    savingSet.value = false
  }
}
const workflow = computed(() => props.described?.workflow ?? {})
const steps = computed(() => props.tabs.filter((t) => t.kind === 'step'))
const selectedStep = computed(() =>
  steps.value.find((t) => t.id === (props.picked ?? props.selected)) ?? null,
)
const canRun = computed(
  () => loaded.value && !props.described?.plan_error && !running.value && !props.busy
    && !props.runBlocked,
)
// What CA warns about the workflow itself (steps that give one parameter the same box): CA's
// own message, shown as a warning. What CA refuses is plan_error, which stops the run.
const problems = computed(() => props.described?.problems ?? [])

// A warning closed for this workflow stays closed in this browser until its words change
// (a new message is a new warning). Kept as "path\nwarning", the newest last.
const DISMISSED_KEY = 'cuflynx-workflow-dismissed'
const DISMISSED_KEPT = 100
function storedDismissed() {
  try {
    const list = JSON.parse(localStorage.getItem(DISMISSED_KEY) ?? '[]')
    return Array.isArray(list) ? list : []
  } catch {
    return []
  }
}
const dismissed = ref(storedDismissed())
const dismissKey = (problem) => `${props.described?.path ?? ''}\n${problem}`
const shownProblems = computed(() =>
  problems.value.filter((p) => !dismissed.value.includes(dismissKey(p))),
)
function dismissProblem(problem) {
  dismissed.value = [...dismissed.value, dismissKey(problem)].slice(-DISMISSED_KEPT)
  try {
    localStorage.setItem(DISMISSED_KEY, JSON.stringify(dismissed.value))
  } catch {
    // no storage (a private window): closed for this page only
  }
}
// a long warning shows its first lines until asked for the rest
const LONG_PROBLEM = 240
const expandedProblems = ref(new Set())
function toggleProblem(problem) {
  const next = new Set(expandedProblems.value)
  if (!next.delete(problem)) next.add(problem)
  expandedProblems.value = next
}

// The explanatory text at the top (what a workflow is, where runs go, the file's path): hidden
// unless asked for, and remembered in this browser. Warnings and errors are always shown.
const DETAILS_KEY = 'cuflynx-workflow-details'
function storedDetails() {
  try {
    return localStorage.getItem(DETAILS_KEY) === '1'
  } catch {
    return false
  }
}
const showDetails = ref(storedDetails())
watch(showDetails, (on) => {
  try {
    localStorage.setItem(DETAILS_KEY, on ? '1' : '0')
  } catch {
    // no storage (a private window): the choice lasts this page only
  }
})
// The open tab's values under the chart (Target or Step …): a long list on a big workflow,
// so it folds away from its header, and the choice is remembered in this browser.
const VIEW_OPEN_KEY = 'cuflynx-workflow-view-open'
function storedViewOpen() {
  try {
    return localStorage.getItem(VIEW_OPEN_KEY) !== '0'
  } catch {
    return true
  }
}
const viewOpen = ref(storedViewOpen())
watch(viewOpen, (on) => {
  try {
    localStorage.setItem(VIEW_OPEN_KEY, on ? '1' : '0')
  } catch {
    // no storage (a private window): the choice lasts this page only
  }
})
const viewValueCount = computed(
  () => (props.view?.fixed?.length ?? 0) + (props.view?.calibrated?.length ?? 0),
)

// The workflow's description (its file's `description`): one line unless expanded, and
// edited in place (Save writes the file; an empty one removes the key).
const description = computed(() => workflow.value.description ?? '')
const descExpanded = ref(false)
const descOverflows = ref(false)
const descText = ref(null)
function measureDescription() {
  const el = descText.value
  descOverflows.value = !!el && el.scrollHeight > el.clientHeight + 1
}
let descObserver = null
watch(descText, (el) => {
  descObserver?.disconnect()
  descObserver = null
  if (el && typeof ResizeObserver !== 'undefined') {
    descObserver = new ResizeObserver(measureDescription)
    descObserver.observe(el)
  }
  nextTick(measureDescription)
})
watch(description, () => nextTick(measureDescription))
onBeforeUnmount(() => descObserver?.disconnect())
// the text being edited, or null when not editing
const descDraft = ref(null)
const descError = ref('')
const descSaving = ref(false)
const showDescSaving = useLate(descSaving)
const canEditDescription = computed(() => !!props.saveDescription && !running.value && !props.busy)
function editDescription() {
  descDraft.value = description.value
  descError.value = ''
}
function cancelDescription() {
  descDraft.value = null
  descError.value = ''
}
async function saveDescriptionDraft() {
  if (!canEditDescription.value || descSaving.value) return
  descSaving.value = true
  try {
    descError.value = (await props.saveDescription(descDraft.value.trim())) || ''
  } finally {
    descSaving.value = false
  }
  if (!descError.value) descDraft.value = null
}

const coresInvalid = computed(() => props.globalCores > 1 && !props.mpiexecAvailable)

// The target as CA reads it, and whether it is an external Python model.
const target = computed(() => props.described?.plan?.target ?? workflow.value.target ?? null)
const targetFile = computed(() => externalFile(target.value))
const targetCellml = computed(() => cellmlFile(target.value))
// Export .omex is a plain download link; why it can't be used now, else ''.
const exportBlocked = computed(() =>
  running.value ? 'Wait for the run to finish'
  : props.described?.plan_error ? 'The workflow has an error: fix it first'
  : targetFile.value ? 'An exported archive carries a CellML model, and the target is an external Python model: share the workflow\'s folder instead'
  : '',
)
// Whether a complete run writes the merged values beside the target. On by default for an
// external Python model, whose values file is how it is run calibrated, and for a CellML
// model, which gets its calibrated CellML; a library or module-array target is left
// untouched unless asked.
const writeCalibratedChoice = ref(null)
const writeCalibrated = computed({
  get: () => writeCalibratedChoice.value ?? !!(targetFile.value || targetCellml.value),
  set: (value) => {
    writeCalibratedChoice.value = value
  },
})

const STATE_WORDS = {
  done: 'calibrated',
  stale: 'stale -- an input changed',
  not_run: 'not run',
  queued: 'queued',
  running: 'running',
  failed: 'failed',
  cancelled: 'cancelled',
}

function openPath(p) {
  const value = p.trim()
  if (value) emit('open', { path: value })
}

function onFile(event) {
  const file = event.target.files?.[0]
  if (file) emit('open', { file })
  event.target.value = ''
}

// The step and input a file picker is choosing for.
const pickFor = ref(null)
const inputFile = ref(null)

function pickInput(stepId, role) {
  pickFor.value = { stepId, role }
  inputFile.value?.click()
}

function onInputFile(event) {
  const file = event.target.files?.[0]
  if (file && pickFor.value) emit('pick-input', { ...pickFor.value, file })
  event.target.value = ''
  pickFor.value = null
}

// The boxes on the chart not yet set up (drafts): a run of the whole workflow skips them, so
// Run workflow and Run what's left say so first.
const unsetBoxes = computed(() => (props.described?.layout?.drafts ?? []).map((d) => d.id))
// the run waiting for "Run anyway", while the boxes not set up are named
const pendingRun = ref(null)

// the Run workflow split button's menu; a click outside it closes it
const runMenu = ref(false)
const runSplit = ref(null)
function onOutside(event) {
  if (runMenu.value && !runSplit.value?.contains(event.target)) runMenu.value = false
}
onMounted(() => document.addEventListener('pointerdown', onOutside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onOutside))
function runFromMenu(which) {
  runMenu.value = false
  run(which)
}

function run(which = {}) {
  const whole = !which.fromStep && !which.only && !which.toStep
  if (whole && unsetBoxes.value.length && !which.anyway) {
    pendingRun.value = which
    return
  }
  pendingRun.value = null
  const { anyway, ...asked } = which
  emit('run', { ...asked, writeCalibrated: writeCalibrated.value })
}

function fmt(value) {
  return typeof value === 'number' ? value.toPrecision(6) : String(value)
}

// "Running fit_a (2 of 5)": of the steps this run runs.
const progressText = computed(() => {
  if (!running.value) return ''
  if (!props.currentStep) return 'Starting...'
  const inRun = Object.keys(props.jobStates).filter((id) => props.jobStates[id] !== 'reused')
  const ids = steps.value.map((s) => s.id).filter((id) => !inRun.length || inRun.includes(id))
  const index = ids.indexOf(props.currentStep)
  return index >= 0 ? `Running ${props.currentStep} (${index + 1} of ${ids.length})`
    : `Running ${props.currentStep}`
})

</script>

<template>
  <div class="workflow-panel" data-testid="workflow-panel">
    <div class="wf-open-bar" data-testid="workflow-open-bar">
      <!-- one row that never wraps: as the bar narrows the picker shrinks, then the buttons
           drop their labels (the container queries below and in the host) -->
      <div class="wf-bar-row">
        <!-- the host's picker, which also offers New workflow, Open file, Upload and History:
             the file controls are not a row of their own -->
        <slot
          name="header"
          :open-file="() => (browseFile = true)"
          :upload="() => fileInput?.click()"
          :history="() => (browseRun = true)"
        />
        <Button
          :icon="showDetails ? 'pi pi-eye-slash' : 'pi pi-info-circle'"
          size="small"
          text
          :title="showDetails ? 'Hide the explanatory text and paths' : 'Show what a workflow is, where its runs go and its file'"
          :aria-label="showDetails ? 'Hide details' : 'Show details'"
          :aria-pressed="showDetails"
          class="wf-details-toggle"
          data-testid="workflow-details-toggle"
          @click="showDetails = !showDetails"
        />
        <!-- in the picker's row: the host's tools (the Workflow view's New step), then the run's -->
        <div v-if="loaded" class="wf-toolbar" data-testid="workflow-toolbar">
          <slot name="toolbar" />
          <div class="wf-run-group">
            <!-- one split button: Run workflow, and in its menu how it runs (cores, writing the
                 calibrated values) and the partial runs -->
            <div ref="runSplit" class="wf-split">
              <Button
                label="Run workflow"
                icon="pi pi-play"
                size="small"
                class="wf-split-main"
                :disabled="!canRun || coresInvalid"
                :title="coresInvalid ? 'No mpiexec for the selected interpreter: set Cores to 1 in the menu beside this' : 'Run workflow'"
                aria-label="Run workflow"
                data-testid="workflow-run"
                @click="run()"
              />
              <Button
                icon="pi pi-chevron-down"
                size="small"
                class="wf-split-more"
                aria-label="More ways to run"
                title="Writing the calibrated values, and runs of part of the workflow"
                aria-haspopup="menu"
                :aria-expanded="runMenu"
                data-testid="workflow-run-more"
                @click="runMenu = !runMenu"
              />
              <div v-if="runMenu" class="wf-run-menu" data-testid="workflow-run-menu">
                <label class="wf-check" :title="calibratedTitle">
                  <input v-model="writeCalibrated" type="checkbox" data-testid="workflow-write-calibrated" />
                  Write calibrated values
                </label>
                <div class="wf-menu-sep" role="separator" />
                <Button
                  label="Run what's left"
                  icon="pi pi-forward"
                  size="small"
                  text
                  class="wf-menu-item"
                  :disabled="!canRun || coresInvalid"
                  title="The steps not run yet, or whose inputs changed since; the rest keep their results"
                  data-testid="workflow-run-left"
                  @click="runFromMenu({ staleOnly: true })"
                />
                <template v-if="selectedStep">
                  <div class="wf-menu-head" data-testid="workflow-run-menu-step">{{ selectedStep.id }}</div>
                  <Button
                    label="Run from here"
                    :title="`Run ${selectedStep.id} and every step after it`"
                    size="small"
                    text
                    class="wf-menu-item"
                    :disabled="!canRun || coresInvalid"
                    data-testid="workflow-run-from"
                    @click="runFromMenu({ fromStep: selectedStep.id })"
                  />
                  <Button
                    label="Run up to here"
                    :title="`Every step ${selectedStep.id} takes from, then ${selectedStep.id}`"
                    size="small"
                    text
                    class="wf-menu-item"
                    :disabled="!canRun || coresInvalid"
                    data-testid="workflow-run-to"
                    @click="runFromMenu({ toStep: selectedStep.id })"
                  />
                  <Button
                    label="Run only this"
                    :title="`Run ${selectedStep.id} alone, from the results it takes`"
                    size="small"
                    text
                    class="wf-menu-item"
                    :disabled="!canRun || coresInvalid"
                    data-testid="workflow-run-only"
                    @click="runFromMenu({ only: selectedStep.id })"
                  />
                </template>
              </div>
            </div>
            <Button
              :as="exportBlocked ? 'button' : 'a'"
              :href="exportBlocked ? undefined : workflowExportUrl(workingDir)"
              :download="exportBlocked ? undefined : ''"
              label="Export .omex"
              icon="pi pi-download"
              size="small"
              text
              :disabled="!!exportBlocked"
              :title="exportBlocked || 'Export .omex: the workflow and every file it needs to run again (no results), as one archive, saved to your downloads'"
              aria-label="Export .omex"
              class="wf-export"
              data-testid="workflow-export"
            />
          </div>
        </div>
      </div>
      <input
        ref="fileInput"
        type="file"
        accept=".json,application/json"
        hidden
        data-testid="workflow-upload"
        @change="onFile"
      />
    </div>
    <Message
      v-if="differsLine"
      :key="importCount"
      severity="warn"
      closable
      data-testid="workflow-model-differs"
    >
      The imported study and its workflow have different models: {{ differsLine }}. Running
      the workflow uses its own model (<code>{{ offered.model_differs.file }}</code>), not the study's.
    </Message>
    <Message
      v-if="showOffer"
      severity="info"
      :closable="false"
      data-testid="workflow-offered"
    >
      <template v-if="offered.origin">
        The study you opened brings back the workflow it was sent from
        (<code :title="offered.origin.path">{{ offered.origin.name }}</code>)<template
          v-if="offered.origin.changed">, changed in PhLynx.
          Updating it writes those changes into it, keeping its steps and a backup of each
          file it replaces.</template><template
          v-else-if="!offered.origin.held?.length">, with nothing changed since it was sent.</template><template
          v-else>.</template>
        <span v-if="offered.origin.held?.length" data-testid="workflow-offered-held">
          Changed in PhLynx, but a step gives the value, so it is not written:
          {{ heldLine(offered.origin.held) }}. Change it in that step.
        </span>
        <Button
          v-if="offered.origin.changed"
          label="Update it"
          size="small"
          text
          data-testid="workflow-update-offered"
          @click="emit('update-offered')"
        />
        <Button
          label="Open it as a copy"
          size="small"
          text
          data-testid="workflow-open-offered"
          @click="openPath(offered.path)"
        />
      </template>
      <template v-else>
        The study you opened carries a calibration workflow ({{ offered.filename }}).
        <template v-if="loaded">Opening it replaces the open workflow.</template>
        <Button
          label="Open it"
          size="small"
          text
          data-testid="workflow-open-offered"
          @click="openPath(offered.path)"
        />
      </template>
    </Message>
    <Message
      v-if="updated"
      severity="info"
      :closable="false"
      data-testid="workflow-updated"
    >
      Updated from PhLynx's archive: {{ updatedLine }}
      <template v-if="updated.backup">The files it replaced are kept in <code>{{ updated.backup }}</code>.</template>
      <span v-if="updated.held?.length" data-testid="workflow-updated-held">
        Changed in PhLynx, but a step gives the value, so it was not written:
        {{ heldLine(updated.held) }}. Change it in that step.
      </span>
      <template v-if="updated.conflicts.length">
        Also changed here since it was sent, and updated:
        <code>{{ updated.conflicts.map(baseName).join(', ') }}</code>.
      </template>
    </Message>
    <template v-if="!loaded">
      <p v-if="showDetails" class="wf-intro" data-testid="workflow-intro">
        A <strong>calibration workflow</strong> runs calibrations in order -- each a model,
        an obs_data and a params_for_id, later ones taking earlier ones' values -- and
        merges the results into one target model, repeating all of it with one click. A
        model is a module array, a module of a module library or an external Python model
        (a <code>.py</code>).
      </p>
      <Message v-if="showDetails && !moduleLibraryDirs.length && !pinnedModuleLibrary" severity="info" :closable="false">
        No module library is set.
        <a href="#" data-testid="workflow-open-settings" @click.prevent="emit('open-settings')">
          Add one in Settings
        </a>
        if the workflow uses library modules its file does not find itself.
      </Message>
      <p v-if="showDetails" class="wf-hint">
        <template v-if="workingDir">Runs go to <code>{{ `${workingDir}/workflow/<name>/output` }}</code>, beside the workflow; a workflow opened from outside the working dir runs in <code>{{ `${workingDir}/workflow/<name>-<code>/output` }}</code>, a folder of its own.</template>
        <template v-else>Runs go to the working dir, once one is set.</template>
      </p>
      <div v-if="blank" class="wf-toolbar">
        <slot name="toolbar" />
      </div>
      <slot
        v-if="blank"
        name="steps"
        :run="run"
        :can-run="false"
        :running="running"
        :cancel="() => emit('cancel')"
      />
    </template>

    <template v-else>
      <!-- no header: the workflow's name is in the Workflow bar and the picker above, and the
           bar's Exit workflows is the one way out -->
      <div v-if="running" class="wf-running" data-testid="workflow-running">
        <i class="pi pi-spin pi-spinner" aria-hidden="true" />
        <span class="wf-progress" data-testid="workflow-progress">{{ progressText }}</span>
        <Button
          label="Cancel workflow"
          icon="pi pi-stop-circle"
          size="small"
          severity="danger"
          outlined
          data-testid="workflow-cancel"
          @click="emit('cancel')"
        />
      </div>
      <Message
        v-if="described.upload_hint"
        severity="warn"
        :closable="false"
        data-testid="workflow-upload-hint"
      >
        {{ described.upload_hint }}
      </Message>
      <Message
        v-if="described.plan_error && !dismissed.includes(dismissKey(described.plan_error))"
        severity="error"
        closable
        data-testid="workflow-plan-error"
        @close="dismissProblem(described.plan_error)"
      >
        <strong>libcuflynx cannot plan this workflow.</strong> Until it can, nothing runs and the
        chart has no boxes of where the values come from. A libcuflynx older than the workflow
        (Settings: CA directory or Python) refuses it.
        <div class="wf-plan-error">{{ described.plan_error }}</div>
      </Message>
      <div v-if="descDraft !== null" class="wf-desc-edit" data-testid="workflow-description-edit">
        <Textarea
          v-model="descDraft"
          auto-resize
          rows="3"
          class="wf-grow"
          aria-label="The workflow's description"
          placeholder="What this workflow does"
          data-testid="workflow-description-input"
          @keydown.esc.stop="cancelDescription"
        />
        <div class="wf-row">
          <Button
            label="Save"
            size="small"
            outlined
            :loading="showDescSaving"
            :disabled="!canEditDescription || descSaving"
            data-testid="workflow-description-save"
            @click="saveDescriptionDraft"
          />
          <Button label="Cancel" size="small" text data-testid="workflow-description-cancel" @click="cancelDescription" />
          <span v-if="descError" class="wf-desc-error" data-testid="workflow-description-error">{{ descError }}</span>
        </div>
      </div>
      <div v-else-if="description" class="wf-desc" data-testid="workflow-description">
        <span class="wf-desc-label">Description</span>
        <p
          ref="descText"
          class="wf-desc-text"
          :class="{ clamped: !descExpanded }"
          :title="descExpanded ? '' : description"
          data-testid="workflow-description-text"
        >{{ description }}</p>
        <button
          v-if="descOverflows || descExpanded"
          type="button"
          class="wf-desc-more"
          :aria-expanded="descExpanded"
          data-testid="workflow-description-more"
          @click="descExpanded = !descExpanded"
        >{{ descExpanded ? 'less' : 'more' }}</button>
        <Button
          v-if="saveDescription"
          icon="pi pi-pencil"
          size="small"
          text
          class="wf-desc-pencil"
          aria-label="Edit the description"
          title="Edit the workflow's description"
          :disabled="!canEditDescription"
          data-testid="workflow-description-edit-button"
          @click="editDescription"
        />
      </div>
      <!-- no description: offered only with the details shown, to keep the view quiet -->
      <Button
        v-else-if="showDetails && saveDescription"
        label="Add a description"
        icon="pi pi-pencil"
        size="small"
        text
        class="wf-desc-add"
        :disabled="!canEditDescription"
        data-testid="workflow-description-add"
        @click="editDescription"
      />
      <p v-if="showDetails" class="wf-hint" :title="described.path" data-testid="workflow-paths">
        <code>{{ described.path }}</code><br />
        Run directory: <code>{{ described.output_dir }}</code>
      </p>
      <Message
        v-for="problem in shownProblems"
        :key="problem"
        severity="warn"
        closable
        data-testid="workflow-problem"
        @close="dismissProblem(problem)"
      >
        <span
          class="wf-problem"
          :class="{ clamped: problem.length > LONG_PROBLEM && !expandedProblems.has(problem) }"
        >{{ problem }}</span>
        <button
          v-if="problem.length > LONG_PROBLEM"
          type="button"
          class="wf-problem-more"
          data-testid="workflow-problem-more"
          @click="toggleProblem(problem)"
        >{{ expandedProblems.has(problem) ? 'less' : 'more' }}</button>
      </Message>

      <Message
        v-if="parameterSet?.stale?.length && saveParameterSet"
        severity="info"
        :closable="false"
        data-testid="workflow-parameter-set"
      >
        <span>
          {{ setName[0].toUpperCase() + setName.slice(1) }} (<code>{{ baseName(parameterSet.parameters) }}</code>)
          is out of date: {{ setStale }}.
        </span>
        <Button
          :label="`Save this run as ${setName}`"
          icon="pi pi-save"
          size="small"
          text
          :disabled="!canSaveSet || confirmingSet"
          :title="runComplete
            ? `Writes ${baseName(parameterSet.parameters)} and its calibration record from this run`
            : 'Run every step first: the set is written from a complete, current run'"
          data-testid="workflow-parameter-set-save"
          @click="askOrSave"
        />
        <span v-if="confirmingSet" class="wf-set-confirm" data-testid="workflow-parameter-set-confirm">
          Saving replaces {{ setReplaces.join(' and ') }}<template v-if="parameterSet.summary_only">:
          the calibration record {{ setReplaces.at(-1) }} was written by hand, not by a workflow run, and is lost</template>.
          <Button label="Replace" severity="warn" size="small" :disabled="!canSaveSet"
                  data-testid="workflow-parameter-set-replace" @click="saveSet(true)" />
          <Button label="Cancel" severity="secondary" size="small" text
                  data-testid="workflow-parameter-set-cancel" @click="confirmingSet = false" />
        </span>
        <span v-if="setError" class="wf-desc-error" data-testid="workflow-parameter-set-error">{{ setError }}</span>
      </Message>
      <Message
        v-if="savedSet && !parameterSet?.stale?.length"
        severity="success"
        closable
        data-testid="workflow-parameter-set-saved"
        @close="savedSet = ''"
      >
        Saved this run as {{ setName }}: <code>{{ baseName(savedSet) }}</code>, with its calibration record.
      </Message>

      <Message
        v-if="unset"
        severity="warn"
        :closable="false"
        data-testid="workflow-unset"
      >
        Step <strong>{{ unset.step_id }}</strong> needs a value for
        {{ unset.names.join(', ') }}: a boundary its selection cuts, set by a protocol in its
        obs_data.
        <Button
          label="Set them in the protocol"
          size="small"
          text
          data-testid="workflow-unset-edit"
          @click="emit('edit-input', { stepId: unset.step_id, role: 'obs_data', preselect: unset.names })"
        />
      </Message>

      <Message
        v-if="warmUp?.state === 'paused' && warmUp.left?.length"
        severity="info"
        :closable="false"
        data-testid="workflow-warm-up"
      >
        A box takes about {{ duration(warmUp.seconds_per_box) }} to build here, so the
        {{ warmUp.left.length }} not built yet would take about
        {{ duration(warmUp.predicted_s) }}. Until then each box is built when you click it.
        <Button
          label="Build all now"
          size="small"
          text
          data-testid="workflow-warm-up-all"
          @click="emit('build-tabs', true)"
        />
        <Button
          label="Only when clicked"
          size="small"
          text
          data-testid="workflow-warm-up-none"
          @click="emit('build-tabs', false)"
        />
      </Message>

      <!-- above the chart, where it is seen; each failed step also says its own on its box -->
      <Message
        v-if="jobError"
        severity="error"
        :closable="false"
        data-testid="workflow-job-error"
      >
        {{ jobError }}
      </Message>
      <Message
        v-for="(notice, i) in jobNotices"
        :key="i"
        severity="warn"
        :closable="false"
        data-testid="workflow-job-notice"
      >
        {{ notice }}
      </Message>

      <Message
        v-if="pendingRun"
        severity="warn"
        :closable="false"
        data-testid="workflow-unset-boxes"
      >
        {{ unsetBoxes.join(', ') }} {{ unsetBoxes.length === 1 ? 'is' : 'are' }} not set up yet,
        so the run skips {{ unsetBoxes.length === 1 ? 'it' : 'them' }}. Click a box to set it up.
        <div class="wf-row">
          <Button label="Run anyway" size="small" outlined data-testid="workflow-run-anyway"
                  @click="run({ ...pendingRun, anyway: true })" />
          <Button label="Cancel" size="small" text @click="pendingRun = null" />
        </div>
      </Message>

      <slot
        name="steps"
        :run="run"
        :can-run="canRun && !coresInvalid"
        :running="running"
        :cancel="() => emit('cancel')"
      >
      <ol class="wf-steps">
        <li
          v-for="step in steps"
          :key="step.id"
          :class="{ active: step.id === selected, 'no-view': step.viewable === false }"
          :data-testid="`workflow-step-${step.id}`"
          @click="step.viewable !== false && emit('select', step.id)"
        >
          <span class="wf-step-id">{{ step.id }}</span>
          <span
            v-if="step.stepKind && step.stepKind !== 'calibration'"
            class="wf-kind"
            :data-testid="`workflow-kind-${step.id}`"
          >{{ KIND_WORDS[step.stepKind] ?? step.stepKind }}</span>
          <span class="wf-state" :data-state="states[step.id] ?? 'not_run'">
            {{ STATE_WORDS[states[step.id] ?? 'not_run'] }}
          </span>
          <div class="wf-step-detail">
            {{ step.detail }}<span v-if="step.place"> → {{ step.place }} in the target</span>
          </div>
          <div v-if="step.selection" class="wf-step-detail" :data-testid="`workflow-selection-${step.id}`">
            {{ step.selection }}
          </div>
          <div
            v-for="role in step.missing ?? []"
            :key="role"
            class="wf-step-detail wf-missing"
            :data-testid="`workflow-missing-${step.id}-${role}`"
            @click.stop
          >
            has no {{ role }}:
            <a
              v-if="role === 'obs_data'"
              href="#"
              :data-testid="`workflow-create-${step.id}-${role}`"
              @click.prevent="emit('edit-input', { stepId: step.id, role, preselect: [] })"
            >create one</a>
            <template v-if="role === 'obs_data'"> or </template>
            <a
              href="#"
              :data-testid="`workflow-pick-${step.id}-${role}`"
              @click.prevent="pickInput(step.id, role)"
            >open a file</a>
          </div>
          <div v-if="step.calibrates.length" class="wf-step-detail">
            calibrates {{ step.calibrates.map((c) => c.target_parameterisation_name ?? c.model_name).join(', ') }}
          </div>
          <div v-if="step.fixedFrom.length" class="wf-step-detail">
            fixed from {{ [...new Set(step.fixedFrom.map((f) => f.from_step))].join(', ') }}
          </div>
          <div v-if="step.priorsFrom.length" class="wf-step-detail">
            priors from {{ step.priorsFrom.map((p) => `${p.step} (${p.kind})`).join(', ') }}
          </div>
          <div v-for="s in step.sources ?? []" :key="s.key" class="wf-step-detail">
            {{ SOURCE_WORDS[s.key] }} {{ s.step }}
          </div>
        </li>
      </ol>
      </slot>

      <a v-if="lines.length" href="#" class="wf-hint" @click.prevent="showLog = !showLog">
        {{ showLog ? 'Hide' : 'Show' }} the run's output ({{ lines.length }} lines)
      </a>
      <pre v-if="showLog" class="wf-log">{{ lines.slice(-200).join('\n') }}</pre>

      <div v-if="provenance" class="wf-provenance" data-testid="workflow-provenance">
        <h5>How every value was set</h5>
        <!-- CA's diagram is not drawn here (the chart above shows the workflow); it opens on
             its own from the link, beside its graph -->
        <p class="wf-hint">
          <a
            v-if="provenance.svg"
            :href="provenance.svg"
            target="_blank"
            rel="noopener"
            data-testid="workflow-provenance-svg-link"
          >provenance.svg</a>
          <template v-if="provenance.svg && provenance.graph"> · </template>
          <a
            v-if="provenance.graph"
            :href="provenance.graph"
            target="_blank"
            rel="noopener"
            data-testid="workflow-provenance-graph"
          >provenance_graph.json</a>
          (in the run directory)
        </p>
      </div>

      <div v-if="view" class="wf-view" data-testid="workflow-view">
        <h4>
          <button
            type="button"
            class="wf-view-toggle"
            :aria-expanded="viewOpen"
            :title="viewOpen ? 'Hide these values' : 'Show these values'"
            data-testid="workflow-view-toggle"
            @click="viewOpen = !viewOpen"
          >
            <i :class="viewOpen ? 'pi pi-chevron-down' : 'pi pi-chevron-right'" aria-hidden="true" />
            {{ view.kind === 'target' ? 'Target' : `Step ${view.view}` }}
          </button>
          <span class="wf-hint">{{ modelLabel(view.model, true) }}</span>
          <span v-if="viewValueCount" class="wf-hint" data-testid="workflow-view-count">
            · {{ viewValueCount }} {{ viewValueCount === 1 ? 'value' : 'values' }}
          </span>
        </h4>
        <div v-show="viewOpen" data-testid="workflow-view-body">
        <Message
          v-if="view.waiting_for?.length"
          severity="info"
          :closable="false"
          data-testid="workflow-waiting"
        >
          Not yet calibrated: {{ view.waiting_for.join(', ') }}. Their values are the
          model's own until they run.
        </Message>
        <Message v-if="view.stale?.length" severity="warn" :closable="false">
          Inputs changed since {{ view.stale.join(', ') }} ran; rerun from there.
        </Message>
        <template v-if="view.fixed?.length">
          <h5>Fixed from earlier steps</h5>
          <table class="wf-table" data-testid="workflow-fixed">
            <tr v-for="f in view.fixed" :key="f.model_name">
              <td><code>{{ f.model_name }}</code></td>
              <td>{{ fmt(f.value) }}</td>
              <td class="wf-hint">← {{ f.from_step }}</td>
            </tr>
          </table>
        </template>
        <template v-if="view.calibrated?.length">
          <h5>{{ view.kind === 'target' ? 'Calibrated values (merged)' : 'Calibrated here' }}</h5>
          <table class="wf-table" data-testid="workflow-calibrated">
            <tr v-for="c in view.calibrated" :key="c.model_name">
              <td><code>{{ c.model_name }}</code></td>
              <td>{{ fmt(c.value) }}</td>
              <td class="wf-hint">{{ view.kind === 'target' ? `← ${c.from_step}` : '' }}</td>
            </tr>
          </table>
        </template>
        <p v-if="view.kind === 'target' && !view.step_id" class="wf-hint">
          The supermodule has no calibration of its own in this workflow: it is shown
          with every step's values.
        </p>
        </div>
      </div>
    </template>

    <Message v-if="error" severity="error" :closable="false" data-testid="workflow-error">
      {{ error }}
    </Message>

    <input
      ref="inputFile"
      type="file"
      :accept="pickFor?.role === 'params_for_id' ? '.json,application/json,.csv,text/csv' : '.json,application/json'"
      hidden
      data-testid="workflow-input-file"
      @change="onInputFile"
    />
    <FileBrowserDialog
      v-model:visible="browseFile"
      mode="file"
      title="Open a calibration_workflow.json"
      :start-dir="workingDir"
      path-box
      @select="openPath"
    />
    <FileBrowserDialog
      v-model:visible="browseRun"
      mode="dir"
      title="Select a workflow run directory"
      :start-dir="workingDir"
      @select="(d) => emit('open', { runDir: d })"
    />
  </div>
</template>

<style scoped>
.workflow-panel {
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
  padding: 0.6rem 0.75rem;
  font-size: 0.85rem;
  min-width: 0;
  /* workflow and run paths are long: break them rather than widen the pane */
  overflow-wrap: anywhere;
}
.wf-missing {
  color: var(--p-orange-500, #f97316);
}
.wf-check {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  font-size: 0.8rem;
  margin: 0.25rem 0;
}
.wf-provenance img {
  max-width: 100%;
  background: #fff;
  border: 1px solid var(--p-content-border-color, #555);
  border-radius: 4px;
}
.wf-plan-error {
  margin-top: 0.3rem;
  font-family: var(--p-font-family-mono, monospace);
  font-size: 0.78rem;
  white-space: pre-wrap;
}
.wf-problem.clamped {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  overflow: hidden;
}
.wf-problem-more {
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  text-decoration: underline;
  cursor: pointer;
}
.wf-intro,
.wf-hint {
  margin: 0;
  opacity: 0.75;
  font-size: 0.78rem;
}
.wf-desc {
  display: flex;
  align-items: baseline;
  gap: 0.4rem;
  min-width: 0;
  font-size: 0.78rem;
}
.wf-desc-label {
  flex: none;
  font-size: 0.7rem;
  text-transform: uppercase;
  opacity: 0.55;
}
.wf-desc-text {
  flex: 1;
  min-width: 0;
  margin: 0;
  opacity: 0.75;
  white-space: pre-line;
}
.wf-desc-text.clamped {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 1;
  line-clamp: 1;
  overflow: hidden;
}
.wf-desc-more {
  flex: none;
  padding: 0;
  border: 0;
  background: none;
  color: var(--p-primary-color, #4f8cff);
  font-size: 0.75rem;
  cursor: pointer;
}
.wf-desc-pencil {
  flex: none;
  align-self: center;
  width: 1.6rem;
  height: 1.6rem;
  padding: 0;
}
.wf-desc-add {
  align-self: flex-start;
}
.wf-desc-edit {
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
}
.wf-set-confirm {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  margin-top: 0.4rem;
}
.wf-desc-error {
  color: var(--p-red-500, #e84a5f);
  font-size: 0.75rem;
}
.wf-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.3rem;
}
.wf-grow {
  flex: 1;
  min-width: 10rem;
}
.wf-open-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  padding-bottom: 0.4rem;
  border-bottom: 1px solid var(--p-content-border-color, #444);
  container: wf-bar / inline-size;
}
.wf-bar-row {
  flex: 1 0 100%;
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  gap: 0.5rem;
  min-width: 0;
  white-space: nowrap;
}
/* narrow: the run's buttons show only their icons (the host does the same with its own) */
@container wf-bar (max-width: 48rem) {
  .wf-split-main :deep(.p-button-label),
  .wf-export :deep(.p-button-label) {
    display: none;
  }
}
.wf-steps {
  margin: 0;
  padding-left: 1.2rem;
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
}
.wf-steps li {
  cursor: pointer;
  padding: 0.2rem 0.35rem;
  border-radius: 4px;
}
.wf-steps li.active {
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 15%, transparent);
}
.wf-step-id {
  font-weight: 600;
  margin-right: 0.4rem;
}
.wf-kind {
  margin-left: 0.4rem;
  padding: 0 0.3rem;
  border-radius: 3px;
  font-size: 0.7rem;
  background: var(--p-content-hover-background, rgba(127, 127, 127, 0.2));
}
.wf-steps li.no-view {
  cursor: default;
}
.wf-step-detail {
  font-size: 0.75rem;
  opacity: 0.75;
}
.wf-state {
  font-size: 0.7rem;
  text-transform: uppercase;
  opacity: 0.8;
}
.wf-state[data-state='done'] {
  color: #3fb950;
}
.wf-state[data-state='stale'] {
  color: #d29922;
}
.wf-state[data-state='running'],
.wf-state[data-state='queued'] {
  color: #ffc000;
}
.wf-state[data-state='failed'] {
  color: #e84a5f;
}
.wf-details-toggle {
  flex-shrink: 0;
}
.wf-toolbar {
  flex: 1 0 auto;
  display: flex;
  align-items: center;
  gap: 0.4rem 1rem;
  margin: 0;
}
.wf-toolbar .wf-check {
  margin: 0;
}
/* Run workflow and Export, at the right end */
.wf-run-group {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  margin-left: auto;
}
.wf-split {
  position: relative;
  display: inline-flex;
}
.wf-split .wf-split-main {
  border-top-right-radius: 0;
  border-bottom-right-radius: 0;
}
.wf-split .wf-split-more {
  width: auto;
  padding-left: 0.45rem;
  padding-right: 0.45rem;
  border-top-left-radius: 0;
  border-bottom-left-radius: 0;
  border-left: 1px solid color-mix(in srgb, var(--p-primary-contrast-color, #fff) 35%, transparent);
}
.wf-run-menu {
  position: absolute;
  top: calc(100% + 4px);
  right: 0;
  z-index: 20;
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
  min-width: 13rem;
  padding: 0.5rem;
  border: 1px solid var(--p-content-border-color, #444);
  border-radius: 6px;
  background: var(--p-content-background, #1e1e1e);
  box-shadow: 0 4px 14px rgb(0 0 0 / 25%);
  white-space: nowrap;
}
.wf-run-menu .wf-check {
  margin: 0;
}
.wf-run-menu .wf-menu-item {
  justify-content: flex-start;
}
.wf-menu-sep {
  border-top: 1px solid var(--p-content-border-color, #444);
  margin: 0.1rem 0;
}
.wf-menu-head {
  margin-top: 0.2rem;
  font-size: 0.72rem;
  font-weight: 600;
  opacity: 0.7;
}
.wf-running {
  position: sticky;
  top: 0;
  z-index: 4;
  display: flex;
  gap: 0.6rem;
  align-items: center;
  padding: 0.35rem 0.6rem;
  margin: 0.3rem 0;
  border-radius: 4px;
  background: var(--p-content-background, #1e1e1e);
  border: 1px solid #ffc000;
}
.wf-running .pi-spinner {
  color: #ffc000;
}
.wf-progress {
  flex: 1;
  margin: 0;
  color: #ffc000;
}
.wf-log {
  max-height: 14rem;
  overflow: auto;
  font-size: 0.7rem;
  margin: 0;
}
.wf-view h4,
.wf-view h5 {
  margin: 0.4rem 0 0.2rem;
}
.wf-view-toggle {
  all: unset;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  /* the template drops the space between the button and the file name after it */
  margin-right: 0.35rem;
}
.wf-view-toggle:focus-visible {
  outline: 2px solid var(--p-primary-color, #10b981);
  outline-offset: 2px;
}
.wf-view-toggle .pi {
  font-size: 0.7em;
}
.wf-table {
  font-size: 0.78rem;
  border-collapse: collapse;
}
.wf-table td {
  padding: 0.1rem 0.5rem 0.1rem 0;
}
</style>
