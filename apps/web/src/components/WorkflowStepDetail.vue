<script setup>
/**
 * One step of the workflow, inspected (a double-click in the Workflow view's chart): what
 * it is, what set its values, its model and data, what it takes from, its result, and its
 * settings as the workflow file has them. From here the step runs (alone, with the steps it
 * takes from, or with every step after it), its settings open in its panel, its model opens
 * as the current study, or the step is deleted. A calibration step's settings are a form here
 * (CalibrationSettingsForm), saved into the step with or without running it from there,
 * beside its obs_data and params_for_id.
 */
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import { modelLabel } from '../stores/useWorkflow'
import CalibrationSettingsForm from './CalibrationSettingsForm.vue'
import WorkflowSharedFitEditor from './WorkflowSharedFitEditor.vue'
import { figureInputs, panelSettings, referencesOf, stepPanel } from '../lib/workflowTarget'
import { workflowFigures } from '../lib/workflowFigures'

const props = defineProps({
  // The step as the workflow file has it, or null when nothing is inspected.
  step: { type: Object, default: null },
  // async (stepId, role) => {path, content}: a step's own obs_data or params_for_id, as the
  // workflow names it (GET /api/workflow/step_input), for the bounds it fits within.
  readInput: { type: Function, default: null },
  // Every step of the file, so its references can be named.
  steps: { type: Array, default: () => [] },
  // The tab's words for it (workflowTabs), and CA's status row ({status, best_cost, ...}).
  detail: { type: Object, default: null },
  result: { type: Object, default: null },
  state: { type: String, default: 'not_run' },
  busy: { type: Boolean, default: false },
  // Renames the step: async (step, to) => '' when done, else why not.
  rename: { type: Function, default: null },
  // Saves a calibration step's settings: async (step, settings) => '' when done, else why
  // not. Without it the settings are shown as the file has them.
  saveSettings: { type: Function, default: null },
  // Saves a shared fit step's ties and optimiser: async ({stepId, tie, paramIdMethod,
  // optimiserOptions}) => '' when done, else why not.
  saveSharedFit: { type: Function, default: null },
  // The workflow's description (useWorkflow.described), which panelSettings reads.
  described: { type: Object, default: null },
  // What the Calibration panel is given: CA's methods and their options, and the gradient
  // sources this model has.
  calibrationDefaults: { type: Object, default: () => ({}) },
  gradientSources: { type: Array, default: () => [] },
  adAvailable: { type: Boolean, default: false },
  // Whether a run can start now (WorkflowPanel's canRun), and whether one is running.
  canRun: { type: Boolean, default: false },
  running: { type: Boolean, default: false },
})
const emit = defineEmits([
  'close', 'select', 'open-view', 'delete', 'copy', 'cancel',
  // {stepId, role: 'obs_data', preselect}: the step's obs_data in the protocol editor
  'edit-input',
  // {stepId, role: 'params_for_id', file}: a file the user picked becomes its params_for_id
  'pick-input',
  // {only} | {toStep} | {fromStep}, the step's id (Save & run: {fromStep}, its settings saved)
  'run',
])

// the name being typed, and why a rename was refused
const name = ref('')
const renameError = ref('')
const renaming = ref(false)
watch(() => props.step?.id, (id) => { name.value = id ?? ''; renameError.value = '' }, { immediate: true })

async function doRename() {
  const to = name.value.trim()
  if (!props.rename || !props.step || !to || to === props.step.id) return
  renaming.value = true
  renameError.value = await props.rename(props.step.id, to)
  renaming.value = false
}

const kind = computed(() => props.step?.kind ?? 'calibration')
const ORIGIN = { calibration: 'Calibrated: an optimiser fits these values',
  set: 'Set by hand', emulation: 'A surrogate of the model',
  sweep: 'A simulation', simulate: 'A simulation', figure: 'Figures drawn from other steps\' results',
  identifiability: 'An analysis', sensitivity: 'An analysis',
  uq: 'An analysis', reduction: 'An analysis',
  combine: 'Chosen by cost: one value per parameter from the steps it combines',
  shared_fit: 'Calibrated in one shared fit: one optimiser fits every part\'s model to its data at once' }
const COMBINE_WORDS = { best_fit: 'the input with the lowest cost', mean: "each parameter's mean over its inputs" }
const refs = computed(() => (props.step ? referencesOf(props.step, props.steps) : []))
const panel = computed(() => stepPanel(kind.value))
// a figure step: what its function reads, and the files it drew
const inputs = computed(() => Object.entries(figureInputs(props.step)))
const drawn = computed(() =>
  (props.step ? workflowFigures([props.step], { [props.step.id]: props.result })[0]?.files : null) ?? [])
const settingsText = computed(() => JSON.stringify(props.step?.settings ?? {}, null, 1))

// A calibration step's settings, as the form has them: seeded from the step as the panel
// would be (panelSettings), and saved into it with or without a run.
const configurable = computed(() => kind.value === 'calibration' && !!props.saveSettings)
// A step that takes an analytic gradient (do_ad) keeps it: the model's analytic source (AD or
// FSA), else saving would write the form's FD and turn it off.
const initialSettings = computed(() => {
  if (!props.step) return null
  const out = panelSettings(props.step, props.described)
  const analytic = props.gradientSources.find((o) => (o.value === 'AD' || o.value === 'FSA')
    && (!o.requires_all_differentiable || props.adAvailable))
  if (props.step.settings?.do_ad && analytic) out.gradient_method = analytic.value
  return out
})
// the form starts again for another step, and once CA's methods have arrived
const formKey = computed(() => `${props.step?.id}:${!!props.calibrationDefaults?.methods}`)
const formSettings = ref(null)
const saving = ref(false)
const saveError = ref('')
watch(() => props.step?.id, () => { saveError.value = '' })

async function save(run) {
  if (!props.saveSettings || !props.step || !formSettings.value) return
  const id = props.step.id
  saving.value = true
  saveError.value = await props.saveSettings(id, formSettings.value)
  saving.value = false
  if (!saveError.value && run) emit('run', { fromStep: id })
}

// The bounds the step fits within, read from its own params_for_id: [{name, min, max}], or
// null while unread (or when it names none). A step keeps the file it was set up with, so
// these can differ from the study's params_for_id edited since.
const bounds = ref(null)
watch(() => [props.step?.id, props.step?.params_for_id], async ([id, file]) => {
  bounds.value = null
  if (!id || typeof file !== 'string' || !props.readInput) return
  try {
    const { content } = await props.readInput(id, 'params_for_id')
    const doc = typeof content === 'string' ? JSON.parse(content) : content
    if (props.step?.id !== id) return
    bounds.value = (doc?.params ?? []).map((p) => ({
      name: p.name ?? (p.targets ?? []).join(' + '), min: p.min, max: p.max }))
  } catch {
    bounds.value = null
  }
}, { immediate: true })
// The other steps naming the same params_for_id file: an edit given to one is not theirs.
const sharedWith = computed(() => (typeof props.step?.params_for_id === 'string'
  ? props.steps.filter((s) => s.id !== props.step.id && s.params_for_id === props.step.params_for_id)
    .map((s) => s.id)
  : []))
function fmtBound(v) {
  return typeof v === 'number' ? Number(v.toPrecision(4)).toString() : '—'
}

// The step's obs_data from a file the user picks.
const obsFile = ref(null)
function onObsFile(event) {
  const file = event.target.files?.[0]
  if (file && props.step) emit('pick-input', { stepId: props.step.id, role: 'obs_data', file })
  event.target.value = ''
}

// The step's params_for_id from a file the user picks (JSON, or a CSV CUFLynx converts).
const paramsFile = ref(null)
function onParamsFile(event) {
  const file = event.target.files?.[0]
  if (file && props.step) emit('pick-input', { stepId: props.step.id, role: 'params_for_id', file })
  event.target.value = ''
}

function path(value) {
  if (typeof value === 'string') return value
  return value ? '(inline in the workflow file)' : '—'
}
function num(value) {
  return typeof value === 'number' ? value.toPrecision(6) : '—'
}
</script>

<template>
  <Dialog
    :visible="!!step"
    modal
    :header="step ? `Step ${step.id}` : ''"
    :style="{ width: 'min(720px, 95vw)' }"
    data-testid="workflow-step-detail"
    @update:visible="(v) => { if (!v) emit('close') }"
  >
    <template v-if="step">
      <form v-if="rename" class="sd-rename" @submit.prevent="doRename">
        <label for="sd-rename-input">Name</label>
        <input
          id="sd-rename-input"
          v-model="name"
          :disabled="busy || renaming"
          spellcheck="false"
          data-testid="workflow-step-rename-input"
        />
        <Button
          type="submit"
          label="Rename"
          size="small"
          outlined
          :disabled="busy || renaming || !name.trim() || name.trim() === step.id"
          data-testid="workflow-step-rename"
        />
      </form>
      <p v-if="renameError" class="sd-error" data-testid="workflow-step-rename-error">{{ renameError }}</p>
      <p class="sd-origin" :data-kind="kind">{{ ORIGIN[kind] ?? kind }} · {{ kind.replaceAll('_', ' ') }}</p>
      <p v-if="step.description" class="sd-hint">{{ step.description }}</p>
      <div class="sd-run" data-testid="workflow-step-detail-run">
        <Button
          label="Run this step"
          icon="pi pi-play"
          size="small"
          :disabled="!canRun"
          title="This step alone, with the results of the steps it takes from as they are"
          data-testid="workflow-step-run-only"
          @click="emit('run', { only: step.id })"
        />
        <Button
          label="Run up to this step"
          size="small"
          outlined
          :disabled="!canRun"
          title="Every step this one takes from, then this one"
          data-testid="workflow-step-run-to"
          @click="emit('run', { toStep: step.id })"
        />
        <Button
          label="Run from this step"
          size="small"
          outlined
          :disabled="!canRun"
          title="This step and every step after it"
          data-testid="workflow-step-run-from"
          @click="emit('run', { fromStep: step.id })"
        />
        <Button
          v-if="running"
          label="Cancel workflow"
          icon="pi pi-stop-circle"
          size="small"
          severity="danger"
          data-testid="workflow-step-cancel"
          @click="emit('cancel')"
        />
      </div>
      <dl class="sd-kv">
        <template v-if="kind !== 'figure' && kind !== 'shared_fit'">
          <dt>Model</dt>
          <dd>{{ step.model ? modelLabel(step.model, true) : (detail?.detail || '—') }}</dd>
        </template>
        <template v-if="kind === 'combine'">
          <dt>Values</dt>
          <dd data-testid="workflow-step-detail-combine">
            {{ COMBINE_WORDS[step.combine?.method ?? 'best_fit'] ?? step.combine?.method }}
            of {{ (step.combine_from ?? []).join(', ') }}<template v-if="result?.chosen_from">:
              chose <b>{{ result.chosen_from }}</b></template>
          </dd>
        </template>
        <template v-else-if="kind === 'figure'">
          <dt>Function</dt>
          <dd><code>{{ step.function }}</code></dd>
          <dt>Reads</dt>
          <dd data-testid="workflow-step-detail-inputs">
            <div v-for="[name, input] in inputs" :key="name">
              <code>{{ name }}</code> ← {{ input.kind }} of {{ input.step }}
            </div>
          </dd>
        </template>
        <template v-else-if="kind === 'shared_fit'">
          <dt>Parts</dt>
          <dd data-testid="workflow-step-detail-parts">
            <div v-for="p in step.parts ?? []" :key="p.id" class="sd-part" :data-testid="`workflow-step-detail-part-${p.id}`">
              <b>{{ p.id }}</b>: {{ p.model ? modelLabel(p.model, true) : 'the target' }};
              <code>{{ path(p.obs_data) }}</code>, <code>{{ path(p.params_for_id) }}</code>
            </div>
          </dd>
          <dt>Shared</dt>
          <dd data-testid="workflow-step-detail-tie">
            <template v-if="step.tie?.length">{{ step.tie.map((g) => g.join(' = ')).join('; ') }}</template>
            <template v-else>only values two parts both fit</template>
          </dd>
        </template>
        <template v-else-if="kind !== 'set'">
          <dt>obs_data</dt>
          <dd class="sd-input">
            <code>{{ path(step.obs_data) }}</code>
            <span v-if="configurable" class="sd-input-actions">
              <Button label="Edit" size="small" text :disabled="busy || saving"
                      data-testid="workflow-step-edit-obs"
                      @click="emit('edit-input', { stepId: step.id, role: 'obs_data', preselect: [] })" />
              <Button label="Change…" size="small" text :disabled="busy || saving"
                      title="Give this step an obs_data file of its own"
                      data-testid="workflow-step-change-obs" @click="obsFile?.click()" />
            </span>
          </dd>
          <dt>params_for_id</dt>
          <dd class="sd-input">
            <code>{{ path(step.params_for_id ?? (step.params_for_id_from ? `from ${step.params_for_id_from}` : null)) }}</code>
            <span v-if="configurable" class="sd-input-actions">
              <Button label="Edit" size="small" text :disabled="busy || saving"
                      title="Set the step up again: tick the parameters it fits, or edit the params_for_id"
                      data-testid="workflow-step-edit-params" @click="emit('select', step.id)" />
              <Button label="Change…" size="small" text :disabled="busy || saving"
                      title="Give this step a params_for_id file of its own (JSON, or a CSV)"
                      data-testid="workflow-step-change-params" @click="paramsFile?.click()" />
            </span>
          </dd>
          <template v-if="bounds?.length">
            <dt>fits within</dt>
            <dd data-testid="workflow-step-bounds">
              <div v-for="b in bounds" :key="b.name" class="sd-bound">
                <code>{{ String(b.name).split('/').pop() }}</code>
                {{ fmtBound(b.min) }} … {{ fmtBound(b.max) }}
              </div>
              <div v-if="sharedWith.length" class="sd-shared" data-testid="workflow-step-shared">
                The same file as {{ sharedWith.join(', ') }}: a change given to this step is not
                theirs.
              </div>
            </dd>
          </template>
        </template>
        <template v-else>
          <dt>Values</dt>
          <dd>
            <div v-for="e in step.set ?? []" :key="e.parameter">
              <code>{{ e.parameter }}</code> = {{ e.value ?? `${e.scale} × ${e.of}` }}
              <span class="sd-hint">{{ e.reason }}</span>
            </div>
            <span v-if="step.point" class="sd-hint">A point only: not merged into the target.</span>
          </dd>
        </template>
        <dt v-if="kind !== 'figure'">Takes from</dt>
        <dd v-if="kind !== 'figure'">
          <template v-if="refs.length">
            <div v-for="[key, id] in refs" :key="key + id"><code>{{ key }}</code> {{ id }}</div>
          </template>
          <template v-else>the model's own values</template>
        </dd>
        <dt>Result</dt>
        <dd data-testid="workflow-step-detail-result">
          {{ state }}<template v-if="result?.stale"> (stale: an input changed since it ran)</template>
          <template v-if="result?.best_cost != null"> · cost {{ num(result.best_cost) }}</template>
          <template v-if="result?.duration_s != null"> · {{ num(result.duration_s) }} s</template>
          <template v-if="result?.finished"> · finished {{ result.finished }}</template>
          <template v-if="result?.warning"> · {{ result.warning }}</template>
          <div v-if="result?.error" class="wf-step-error" data-testid="workflow-step-detail-error">
            {{ result.error }}</div>
        </dd>
        <template v-if="detail?.calibrates?.length">
          <dt>Calibrates</dt>
          <dd>{{ detail.calibrates.map((c) => c.target_parameterisation_name ?? c.model_name).join(', ') }}</dd>
        </template>
        <template v-if="drawn.length">
          <dt>Figures</dt>
          <dd class="sd-figures" data-testid="workflow-step-detail-figures">
            <a v-for="f in drawn" :key="f.url" :href="f.url" target="_blank" rel="noopener" :title="f.name">
              <img v-if="f.image" :src="f.url" :alt="f.name" />
              <code v-else>{{ f.name }}</code>
            </a>
          </dd>
        </template>
      </dl>
      <section v-if="configurable" class="sd-config" data-testid="workflow-step-config">
        <h3>Settings</h3>
        <CalibrationSettingsForm
          :key="formKey"
          :defaults="calibrationDefaults"
          :gradient-sources="gradientSources"
          :ad-available="adAvailable"
          :initial="initialSettings"
          for-step
          @change="(s) => (formSettings = s)"
        />
        <div class="sd-config-actions">
          <input
            ref="obsFile"
            type="file"
            accept=".json"
            hidden
            data-testid="workflow-step-obs-file"
            @change="onObsFile"
          />
          <input
            ref="paramsFile"
            type="file"
            accept=".json,.csv"
            hidden
            data-testid="workflow-step-params-file"
            @change="onParamsFile"
          />
          <span class="sd-spacer" />
          <Button
            label="Save"
            size="small"
            :disabled="busy || saving"
            title="Write these settings into the step without running it: it becomes stale"
            data-testid="workflow-step-save"
            @click="save(false)"
          />
          <Button
            label="Save & run"
            icon="pi pi-play"
            size="small"
            :disabled="busy || saving"
            title="Write these settings into the step, then run the workflow from it"
            data-testid="workflow-step-save-run"
            @click="save(true)"
          />
        </div>
        <p v-if="saveError" class="sd-error" data-testid="workflow-step-save-error">{{ saveError }}</p>
      </section>
      <section v-else-if="kind === 'shared_fit'" class="sd-config" data-testid="workflow-step-shared-fit">
        <WorkflowSharedFitEditor
          :step="step"
          :plan-steps="described?.plan?.steps ?? []"
          :methods="calibrationDefaults?.methods ?? []"
          :save="saveSharedFit"
          :busy="busy"
        />
      </section>
      <details v-else class="sd-settings">
        <summary>Settings, as the workflow file has them</summary>
        <pre>{{ settingsText }}</pre>
      </details>
    </template>
    <template #footer>
      <Button
        v-if="panel"
        label="Change its settings"
        size="small"
        :disabled="busy"
        data-testid="workflow-step-detail-edit"
        @click="emit('select', step.id)"
      />
      <Button
        v-if="detail?.viewable !== false"
        label="Open its model"
        size="small"
        outlined
        :disabled="busy"
        title="Load this step's model, with the values earlier steps set, as the current study"
        data-testid="workflow-step-detail-open"
        @click="emit('open-view', step.id)"
      />
      <Button
        label="Copy"
        size="small"
        text
        :disabled="busy"
        title="Paste a copy of this step right below it, with its own obs_data and params_for_id"
        data-testid="workflow-step-detail-copy"
        @click="emit('copy', step.id)"
      />
      <Button
        label="Delete"
        size="small"
        severity="danger"
        text
        :disabled="busy"
        data-testid="workflow-step-detail-delete"
        @click="emit('delete', step.id)"
      />
    </template>
  </Dialog>
</template>

<style scoped>
.wf-step-error {
  margin-top: 0.3rem;
  color: #e84a5f;
  white-space: pre-wrap;
  font-family: ui-monospace, monospace;
  font-size: 0.75rem;
}
.sd-origin {
  margin: 0 0 0.4rem;
  font-size: 0.75rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  font-weight: 600;
}
.sd-origin[data-kind='calibration'] { color: #2f6fde; }
.sd-origin[data-kind='set'] { color: #c8372d; }
.sd-origin[data-kind='emulation'] { color: #8a4fd6; }
.sd-figures {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
}
.sd-figures img {
  max-width: 200px;
  max-height: 150px;
  border: 1px solid var(--p-content-border-color, #ccc);
}
.sd-hint {
  opacity: 0.7;
  font-size: 0.85em;
}
.sd-rename {
  display: flex;
  gap: 0.5rem;
  align-items: center;
  margin-bottom: 0.6rem;
}
.sd-rename input {
  flex: 1;
  min-width: 0;
  font: inherit;
  font-family: ui-monospace, monospace;
  padding: 0.3rem 0.5rem;
  border: 1px solid var(--p-content-border-color, #555);
  border-radius: 4px;
  background: transparent;
  color: inherit;
}
.sd-error {
  color: #e84a5f;
  font-size: 0.85em;
  margin: -0.3rem 0 0.6rem;
}
.sd-run {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin-bottom: 0.6rem;
}
.sd-kv {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 0.35rem 0.9rem;
  margin: 0.4rem 0;
}
.sd-kv dt {
  opacity: 0.7;
}
.sd-kv dd {
  margin: 0;
  min-width: 0;
  overflow-wrap: anywhere;
}
/* an input's path, its Edit and Change… at the row's right end */
.sd-kv dd.sd-input {
  display: flex;
  align-items: baseline;
  gap: 0.4rem;
}
.sd-bound { font-size: 0.9em; }
.sd-shared { font-size: 0.85em; opacity: 0.75; margin-top: 0.2rem; }
.sd-input-actions {
  margin-left: auto;
  display: inline-flex;
  flex: none;
  gap: 0.2rem;
}
.sd-config {
  border-top: 1px solid var(--p-content-border-color, #ccc);
  margin-top: 0.6rem;
  padding-top: 0.4rem;
}
.sd-config h3 {
  margin: 0 0 0.4rem;
  font-size: 0.85rem;
}
.sd-config-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  align-items: center;
  margin-top: 0.6rem;
}
.sd-spacer {
  flex: 1;
}
.sd-settings pre {
  max-height: 260px;
  overflow: auto;
  font-size: 0.78rem;
}
</style>
