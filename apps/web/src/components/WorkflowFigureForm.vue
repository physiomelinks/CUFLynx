<script setup>
/**
 * The form of a Draw figures action box: the figure function (libcuflynx's standard figures,
 * or a script beside the workflow) and, per parameter of it, the step it reads and what it
 * reads from that step (CA's input kinds, offered only where the step's kind gives them).
 * Saving makes the box CA's figure step (POST /api/workflow/figure_step), checked by CA; the
 * workflow's Run draws it. Given an existing figure `step` instead of a `draft`, the form opens
 * on its settings and Save rewrites that step in place (`stepId`).
 *
 * "Create your own": the user names the inputs (step and kind each) and a script beside the
 * workflow (figures/<name>.py), opens it (a template taking those inputs, or the file when it
 * exists), edits it, and Plot saves it and draws it from the workflow's run, shown below.
 */
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import { computed, ref, watch } from 'vue'
import { useLate } from '../lib/late'
import { isImage, previewUrl } from '../lib/workflowFigures'

// the Figure menu's "Create your own" entry
const NEW = '__new__'
// the function the template defines, which Plot draws
const DRAW = 'draw'
const IDENTIFIER = /^[A-Za-z_][A-Za-z0-9_]*$/

const props = defineProps({
  // The action box being set up, or null.
  draft: { type: String, default: null },
  // Or the figure step being edited (the workflow file's step object), or null.
  step: { type: Object, default: null },
  // The workflow file's steps ({id, kind}).
  steps: { type: Array, default: () => [] },
  // async () => {functions: [{function, standard, name, parameters, doc}], kinds: {name:
  // {step_kinds, description}}}
  load: { type: Function, required: true },
  // async ({draft | stepId, function, inputs: {param: {kind, step}}, description}) => '' when
  // done, else why not.
  save: { type: Function, required: true },
  // Create your own, each async and throwing on failure:
  // ({name, inputs, description}) => {script, path, text, exists}
  openScript: { type: Function, default: null },
  // ({name, text}) => {script, path, functions}
  writeScript: { type: Function, default: null },
  // ({name, text, function, inputs}) => {path, files}
  plot: { type: Function, default: null },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['close'])

const functions = ref([])
const kinds = ref({})
const loadError = ref('')
const chosen = ref('')
// {param: {step, kind}}
const inputs = ref({})
const description = ref('')
const why = ref('')
const saving = ref(false)
const showSaving = useLate(saving)

const kindOf = (step) => step?.kind ?? 'calibration'
// the box the form is open on: the new one, or the step edited
const boxId = computed(() => props.draft || props.step?.id || null)
// who the save is for: {draft} or {stepId}
const target = () => (props.step && !props.draft ? { stepId: props.step.id } : { draft: props.draft })
const figure = computed(() => functions.value.find((f) => f.function === chosen.value) ?? null)
const groups = computed(() => [
  { label: 'Standard figures (libcuflynx)', items: functions.value.filter((f) => f.standard) },
  { label: 'Scripts beside the workflow', items: functions.value.filter((f) => !f.standard) },
].filter((g) => g.items.length))

/** The input kinds a step gives: those whose step kinds include its kind. */
function kindsFrom(stepId) {
  const step = props.steps.find((s) => s.id === stepId)
  if (!step) return []
  return Object.keys(kinds.value).filter((k) => kinds.value[k].step_kinds.includes(kindOf(step)))
}
// the steps a figure can read: those that give at least one input kind
const readable = computed(() => props.steps.filter((s) => s.kind !== 'figure' && kindsFrom(s.id).length))

/** The input kind named like `param`, or like the function when it has one parameter (the
 * standard figures' `best_fit(fit)`, `laplace(laplace)`), or ''. CA declares no kind per
 * parameter, so a name is the only hint. */
function namedKind(param) {
  const names = [param, ...(figure.value?.parameters.length === 1 ? [figure.value.name] : [])]
  return names.find((n) => kinds.value[n]) ?? ''
}

/** The kind for `param` read from `stepId`: the one it is named like when the step gives it,
 * else the only one the step gives, else none (the user picks). */
function guessKind(param, stepId) {
  const offered = kindsFrom(stepId)
  const named = namedKind(param)
  if (offered.includes(named)) return named
  return offered.length === 1 ? offered[0] : ''
}

// -- Create your own -----------------------------------------------------------------------
const creating = computed(() => chosen.value === NEW)
// name: the script's (figures/<name>.py); rows: [{name, step, kind, auto}], auto while the
// input's name follows its kind; text, path, exists: the script opened, '' until then
const own = ref({ name: '', rows: [], text: '', path: '', exists: false })
// [{name, url, image}]: what the last Plot drew
const plotted = ref([])
const plotting = ref(false)
const showPlotting = useLate(plotting)
const errorText = (e) => e?.response?.data?.detail ?? e?.message ?? String(e)

function newRow() {
  const step = readable.value.at(-1)?.id ?? ''
  const offered = kindsFrom(step)
  const kind = offered.length === 1 ? offered[0] : ''
  return { name: kind, step, kind, auto: true }
}

function startOwn() {
  const name = String(boxId.value || 'my_figure').replace(/\W+/g, '_').replace(/^(\d)/, '_$1')
  own.value = { name, rows: [newRow()], text: '', path: '', exists: false }
  plotted.value = []
}

function pickRowStep(row) {
  const offered = kindsFrom(row.step)
  if (!offered.includes(row.kind)) pickRowKind(row, offered.length === 1 ? offered[0] : '')
}
function pickRowKind(row, kind) {
  row.kind = kind
  if (row.auto) row.name = kind
}

const ownInputs = computed(() => Object.fromEntries(
  own.value.rows.map((r) => [r.name, { kind: r.kind, step: r.step }])))
const rowsReady = computed(() => {
  const names = own.value.rows.map((r) => r.name)
  return own.value.rows.every((r) => IDENTIFIER.test(r.name) && r.name !== 'out_dir' && r.step && r.kind)
    && new Set(names).size === names.length
})
const ownComplete = computed(() => rowsReady.value && !!own.value.text)

async function onOpen() {
  why.value = ''
  try {
    const opened = await props.openScript({ name: own.value.name, inputs: ownInputs.value,
      description: description.value })
    Object.assign(own.value, { text: opened.text, path: opened.path, exists: opened.exists })
  } catch (e) {
    why.value = errorText(e)
  }
}

async function onPlot() {
  plotting.value = true
  why.value = ''
  try {
    const drawn = await props.plot({ name: own.value.name, text: own.value.text, function: DRAW,
      inputs: ownInputs.value })
    Object.assign(own.value, { path: drawn.path, exists: true })
    const version = String(Date.now())
    plotted.value = drawn.files.map((name) => ({ name, url: previewUrl(name, version), image: isImage(name) }))
  } catch (e) {
    plotted.value = []
    why.value = errorText(e)
  }
  plotting.value = false
}

/** Save the script, then make the step draw its `draw` (else its one figure function). */
async function saveOwn() {
  let written
  try {
    written = await props.writeScript({ name: own.value.name, text: own.value.text })
  } catch (e) {
    return errorText(e)
  }
  own.value.exists = true
  const fn = written.functions.find((f) => f.name === DRAW)
    ?? (written.functions.length === 1 ? written.functions[0] : null)
  if (!fn) {
    return `${written.script} defines no function "${DRAW}" taking out_dir, or has no main`
  }
  return props.save({ ...target(), function: fn.function, inputs: ownInputs.value,
    description: description.value })
}

function pickFunction(fn) {
  chosen.value = fn
  if (fn === NEW) {
    startOwn()
    return
  }
  const out = {}
  for (const param of figure.value?.parameters ?? []) {
    // a parameter named like an input kind starts at the latest step that gives it
    const named = namedKind(param)
    const step = named
      ? [...readable.value].reverse().find((s) => kindsFrom(s.id).includes(named))?.id ?? ''
      : ''
    out[param] = { step, kind: step ? guessKind(param, step) : '' }
  }
  inputs.value = out
}

function pickStep(param, step) {
  const kind = inputs.value[param]?.kind
  inputs.value[param] = { step, kind: kindsFrom(step).includes(kind) ? kind : guessKind(param, step) }
}

const complete = computed(() => creating.value ? ownComplete.value : !!figure.value
  && figure.value.parameters.every((p) => inputs.value[p]?.step && inputs.value[p]?.kind))

/** An edited step's settings in the form: its function, each parameter's step and kind (CA
 * writes `{param: {<kind>: <step>}}`) and its description. */
function seed(step) {
  chosen.value = step.function ?? ''
  if (chosen.value && !figure.value) {
    // a script no longer listed (moved, or its function renamed): still the step's, so it is
    // shown with the parameters the step gives it, and CA says what is wrong on Save
    const [, name = chosen.value] = chosen.value.split(/:(?=[^:]*$)/)
    functions.value = [...functions.value, { function: chosen.value, standard: false, name,
      parameters: Object.keys(step.inputs ?? {}), doc: '' }]
  }
  const given = {}
  for (const [param, source] of Object.entries(step.inputs ?? {})) {
    const [kind, from] = Object.entries(source ?? {})[0] ?? ['', '']
    given[param] = { step: from, kind }
  }
  for (const param of figure.value?.parameters ?? []) given[param] ??= { step: '', kind: '' }
  inputs.value = given
  description.value = step.description ?? ''
}

watch(boxId, async (box) => {
  chosen.value = ''
  inputs.value = {}
  own.value = { name: '', rows: [], text: '', path: '', exists: false }
  plotted.value = []
  description.value = ''
  why.value = ''
  loadError.value = ''
  if (!box) return
  const editing = props.draft ? null : props.step
  try {
    const data = await props.load()
    functions.value = data?.functions ?? []
    kinds.value = data?.kinds ?? {}
  } catch (e) {
    loadError.value = e?.response?.data?.detail ?? e?.message ?? String(e)
  }
  if (editing && boxId.value === box) seed(editing)
}, { immediate: true })

async function onSave() {
  saving.value = true
  if (creating.value) {
    why.value = await saveOwn()
  } else {
    const given = {}
    for (const p of figure.value.parameters) given[p] = { ...inputs.value[p] }
    why.value = await props.save({ ...target(), function: chosen.value, inputs: given,
      description: description.value })
  }
  saving.value = false
  if (!why.value) emit('close')
}
</script>

<template>
  <Dialog
    :visible="!!boxId"
    modal
    :header="!boxId ? '' : draft ? `Draw figures: ${draft}` : `Edit ${boxId}`"
    :style="{ width: creating ? 'min(960px, 95vw)' : 'min(680px, 95vw)' }"
    data-testid="workflow-figure-form"
    @update:visible="(v) => !v && emit('close')"
  >
    <template v-if="boxId">
      <p v-if="loadError" class="ff-why" data-testid="workflow-figure-load-error">{{ loadError }}</p>
      <label class="ff-row">
        <span>Figure</span>
        <select v-model="chosen" data-testid="workflow-figure-function"
                @change="pickFunction(chosen)">
          <option value="" disabled>choose a figure</option>
          <option :value="NEW" :disabled="!openScript">Create your own…</option>
          <optgroup v-for="g in groups" :key="g.label" :label="g.label">
            <option v-for="f in g.items" :key="f.function" :value="f.function">
              {{ f.standard ? f.name : f.function }}
            </option>
          </optgroup>
        </select>
      </label>
      <p v-if="figure?.doc" class="ff-doc" data-testid="workflow-figure-doc">{{ figure.doc }}</p>
      <p v-if="(figure || creating) && !readable.length" class="ff-hint">
        The workflow has no step a figure can read yet.
      </p>
      <template v-if="creating">
        <label class="ff-row">
          <span>Script</span>
          <code class="ff-prefix">figures/</code>
          <input v-model="own.name" type="text" :disabled="!!own.text"
                 data-testid="workflow-figure-script-name" />
          <code>.py</code>
        </label>
        <p class="ff-hint">
          Each input is a parameter of <code>draw()</code>, loaded from the step it names.
        </p>
        <table class="ff-inputs" data-testid="workflow-figure-own-inputs">
          <thead><tr><th>Input</th><th>Read from step</th><th>What it reads</th><th /></tr></thead>
          <tbody>
            <tr v-for="(row, i) in own.rows" :key="i" :data-testid="`workflow-figure-own-row-${i}`">
              <td>
                <input v-model="row.name" type="text" :data-testid="`workflow-figure-own-name-${i}`"
                       @input="row.auto = false" />
              </td>
              <td>
                <select v-model="row.step" :data-testid="`workflow-figure-own-step-${i}`"
                        @change="pickRowStep(row)">
                  <option value="" disabled>choose a step</option>
                  <option v-for="s in readable" :key="s.id" :value="s.id">{{ s.id }} ({{ kindOf(s) }})</option>
                </select>
              </td>
              <td>
                <select :value="row.kind" :disabled="!row.step" :title="kinds[row.kind]?.description ?? ''"
                        :data-testid="`workflow-figure-own-kind-${i}`"
                        @change="pickRowKind(row, $event.target.value)">
                  <option value="" disabled>choose</option>
                  <option v-for="k in kindsFrom(row.step)" :key="k" :value="k"
                          :title="kinds[k].description">{{ k }}</option>
                </select>
              </td>
              <td>
                <Button icon="pi pi-times" text size="small" aria-label="Remove input"
                        :disabled="own.rows.length === 1" @click="own.rows.splice(i, 1)" />
              </td>
            </tr>
          </tbody>
        </table>
        <div class="ff-actions">
          <Button label="Add input" icon="pi pi-plus" text size="small"
                  data-testid="workflow-figure-own-add" @click="own.rows.push(newRow())" />
          <Button v-if="!own.text" label="Open the script" icon="pi pi-file-edit" size="small"
                  :disabled="!rowsReady" data-testid="workflow-figure-open" @click="onOpen" />
        </div>
        <template v-if="own.text">
          <p class="ff-path" data-testid="workflow-figure-path">
            {{ own.exists ? 'Saved in' : 'Saved, when you plot or make the step, in' }}
            <code>{{ own.path }}</code>
          </p>
          <textarea v-model="own.text" class="ff-script" spellcheck="false" rows="18"
                    data-testid="workflow-figure-script" />
          <div class="ff-actions">
            <Button label="Plot" icon="pi pi-chart-line" size="small" :loading="showPlotting"
                    :disabled="!rowsReady || plotting || busy" data-testid="workflow-figure-plot"
                    @click="onPlot" />
            <span class="ff-hint">Saves the script and draws it from the workflow's last run.</span>
          </div>
          <div v-if="plotted.length" class="ff-plots" data-testid="workflow-figure-plots">
            <template v-for="file in plotted" :key="file.name">
              <img v-if="file.image" :src="file.url" :alt="file.name" />
              <a v-else :href="file.url" target="_blank" rel="noopener">{{ file.name }}</a>
            </template>
          </div>
        </template>
      </template>
      <table v-if="figure?.parameters.length" class="ff-inputs">
        <thead><tr><th>Input</th><th>Read from step</th><th>What it reads</th></tr></thead>
        <tbody>
          <tr v-for="p in figure.parameters" :key="p" :data-testid="`workflow-figure-input-${p}`">
            <td><code>{{ p }}</code></td>
            <td>
              <select v-model="inputs[p].step" :data-testid="`workflow-figure-step-${p}`"
                      @change="pickStep(p, inputs[p].step)">
                <option value="" disabled>choose a step</option>
                <option v-for="s in readable" :key="s.id" :value="s.id">{{ s.id }} ({{ kindOf(s) }})</option>
              </select>
            </td>
            <td>
              <select v-model="inputs[p].kind" :disabled="!inputs[p].step"
                      :title="kinds[inputs[p]?.kind]?.description ?? ''"
                      :data-testid="`workflow-figure-kind-${p}`">
                <option value="" disabled>choose</option>
                <option v-for="k in kindsFrom(inputs[p]?.step)" :key="k" :value="k"
                        :title="kinds[k].description">{{ k }}</option>
              </select>
            </td>
          </tr>
        </tbody>
      </table>
      <label v-if="figure || creating" class="ff-row">
        <span>Description</span>
        <input v-model="description" type="text" placeholder="optional"
               data-testid="workflow-figure-description" />
      </label>
      <p v-if="why" class="ff-why" data-testid="workflow-figure-why">{{ why }}</p>
    </template>
    <template #footer>
      <Button label="Cancel" text @click="emit('close')" />
      <Button :label="draft ? 'Make the step' : 'Save'" icon="pi pi-check" data-testid="workflow-figure-save"
              :disabled="!complete || saving || busy" :loading="showSaving" @click="onSave" />
    </template>
  </Dialog>
</template>

<style scoped>
.ff-row { display: flex; gap: 0.6rem; align-items: center; margin: 0 0 0.6rem; }
.ff-row > span { min-width: 6rem; }
.ff-row select, .ff-row input { flex: 1; }
.ff-doc, .ff-hint { color: var(--p-text-muted-color, #666); font-size: 0.9rem; margin: 0 0 0.6rem; }
.ff-inputs { width: 100%; border-collapse: collapse; margin: 0 0 0.6rem; }
.ff-inputs th { text-align: left; font-weight: 600; font-size: 0.85rem; padding: 0.2rem 0.4rem; }
.ff-inputs td { padding: 0.2rem 0.4rem; }
.ff-inputs select { width: 100%; }
.ff-why { color: #c8372d; margin: 0.6rem 0 0; white-space: pre-wrap; }
.ff-prefix { margin-right: -0.4rem; }
.ff-inputs input { width: 100%; }
.ff-actions { display: flex; gap: 0.6rem; align-items: center; margin: 0 0 0.6rem; }
.ff-actions .ff-hint { margin: 0; }
.ff-path { font-size: 0.85rem; margin: 0 0 0.3rem; word-break: break-all; }
.ff-script { width: 100%; box-sizing: border-box; font-family: monospace; font-size: 0.85rem;
  tab-size: 4; margin: 0 0 0.6rem; }
.ff-plots { display: flex; flex-direction: column; align-items: flex-start; gap: 0.6rem; }
.ff-plots img { max-width: 100%; border: 1px solid var(--p-content-border-color, #ddd); }
</style>
