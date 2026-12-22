<script setup>
/**
 * What passes along an arrow of the Workflow view's chart, or what an external figure does,
 * when one is clicked: the values one step fixes in the next, the distribution it gives as a
 * prior, the point an analysis is at, the emulator, the model, the values merged into the
 * target -- read from CA's records by the server (`/api/workflow/edge`) -- or the files a
 * figure reads and writes.
 */
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import { errorMessage, getWorkflowEdge } from '../lib/api'
import { fmtSci } from '../lib/format'
import WorkflowEdgeBody from './WorkflowEdgeBody.vue'
import ParamSearch from './ParamSearch.vue'
import { matchesSearch } from '../lib/paramSearch'
import PythonDerivationForm from './PythonDerivationForm.vue'
import { CONSTANTS, recognise, reference, unrecordedConstants } from '../lib/physicalConstants'

const props = defineProps({
  // The clicked arrow ({source, target, key, files}), or null.
  edge: { type: Object, default: null },
  // The clicked external figure ({id, description, command, reads, writes}), or null.
  figure: { type: Object, default: null },
  // The clicked box of values by origin ({id, title, mark, values: [{name, value, units, note,
  // calibrated_by, estimated_by, origin, data_reference, reason, set_in, used_by, in_target,
  // replaced_by: [{step, how}], use}]}).
  origin: { type: Object, default: null },
  // Every box of values by origin, to say where an edited value has gone.
  boxes: { type: Array, default: () => [] },
  // What a value's origin can be (libcuflynx's); empty when origins cannot be recorded.
  originKinds: { type: Array, default: () => [] },
  // async ({name, origin, dataReference, reason, value}) => '' when recorded, else why not
  saveOrigin: { type: Function, default: null },
  // async ({name, min, max, step}) => '' when the value is sent to be calibrated (a step's
  // params_for_id, or a new calibration step with no step), else why not (#517)
  calibrateValue: { type: Function, default: null },
  // async ({values: [{name, min, max}], calibrate, origin, dataReference, reason, step}) => ''
  // when the ticked values are recorded or sent to be calibrated as one edit, with one CA
  // check (#554), else why not, naming the value
  editValues: { type: Function, default: null },
  // The workflow's calibration steps, by id, a value can be added to.
  calibrations: { type: Array, default: () => [] },
  // {read(name), save({output, derivation}), remove(name)} for a value set by a Python
  // derivation (Q-0337; PythonDerivationForm), null when it cannot be written
  pythonDerivations: { type: Object, default: null },
})
// step: a step id named under "used in" or "set in, then replaced by", to open that step; edit-step: a set
// step a value is set or reset in, to open its form (#517); open-origin: a box id
const emit = defineEmits(['close', 'step', 'edit-step', 'open-origin'])


// How a value is set (#517): an origin of libcuflynx's (with its value, reference or reason as
// each needs), a physical constant (measured, with its CODATA reference), or calibrated (into
// a step's params_for_id, or a new calibration step).
const HOW = [
  { id: 'set_by_hand', label: 'Set by hand: a value, and why', fields: ['value', 'reason'] },
  { id: 'measured', label: 'Measured: a value, and where it is from', fields: ['value', 'reference'] },
  { id: 'constant', label: 'A physical constant (CODATA)', fields: ['constant', 'value', 'reference'],
    origin: 'measured' },
  { id: 'derived', label: 'Derived from data', fields: ['reference'] },
  { id: 'python', label: 'Derived by a Python function you write (CellML is the default)',
    fields: ['python'] },
  { id: 'calibrate', label: 'Calibrate it: between bounds, in a calibration step', fields: ['calibrate'] },
  { id: 'inherited', label: 'Inherited from the model', fields: [] },
  { id: '', label: 'Not recorded', fields: [] },
]
// A value a derivation sets takes the derivation's value (Q-0358 [1]): it can only keep a value
// of its own instead, set by hand or calibrated, which drops that one output of the derivation.
const KEEPS = ['set_by_hand', 'calibrate']
// A derivation's own parameter with no value is an obs_data input (Q-0379): each step's obs_data
// gives it, unless it is set by hand or calibrated.
const obsInput = (r) => !!r?.constant_of && (r.value === null || r.value === undefined)
const keepsOnly = (r) => !!r?.derivation || obsInput(r)
// the target's own Python derivation the edited value's derivation is, else null (CellML, a
// module library's, or none): only that one, or a value no derivation sets, can take one
const pythonOf = ref(null)
const hows = computed(() => HOW.filter((h) => {
  if (h.id === 'python') {
    return !!props.pythonDerivations && !editingRow.value?.constant_of
      && (!editingRow.value?.derivation || !!pythonOf.value)
  }
  if (keepsOnly(editingRow.value) && !KEEPS.includes(h.id)) return false
  if (h.id === 'calibrate') return !!props.calibrateValue
  return h.id === '' || props.originKinds.includes(h.origin ?? h.id)
}))
const shows = (field) => (HOW.find((h) => h.id === form.value.how)?.fields ?? []).includes(field)

// the value whose origin is being edited, its form, and the last one recorded
const editing = ref(null)
const editingRow = computed(() => props.origin?.values?.find((v) => v.name === editing.value) ?? null)
const form = ref({})
const saveError = ref('')
const saving = ref(false)
const saved = ref(null)
// the constant the edited value looks like, to offer it
const looksLike = computed(() => (editingRow.value
  ? recognise(editingRow.value.name, editingRow.value.value) : null))

/** Bounds to start from: a decade either side of a positive value. */
function bounds(v) {
  const x = Number(v)
  if (!Number.isFinite(x) || x === 0) return { min: '', max: '' }
  const [a, b] = [x / 10, x * 10]
  return { min: Number(Math.min(a, b).toPrecision(4)), max: Number(Math.max(a, b).toPrecision(4)) }
}

async function startEdit(r) {
  editing.value = r.name
  pythonOf.value = null
  if (r.derivation && props.pythonDerivations) {
    try {
      pythonOf.value = await props.pythonDerivations.read(r.derivation)
    } catch {
      pythonOf.value = null
    }
  }
  form.value = {
    how: pythonOf.value ? 'python' : r.calibrated_by?.length ? 'calibrate'
      : keepsOnly(r) ? 'set_by_hand' : (r.origin ?? ''),
    value: r.value ?? '', dataReference: r.data_reference ?? '', reason: r.reason ?? '',
    constant: '', step: props.calibrations.at(-1) ?? '', ...bounds(r.value),
  }
  saveError.value = ''
  saved.value = null
}

/** A physical constant chosen: its reference, naming the value the model keeps (Q-0534). */
function useConstant(key) {
  const constant = CONSTANTS.find((c) => c.key === key)
  if (!constant) return
  form.value = { ...form.value, how: 'constant', constant: key,
    value: editingRow.value?.value ?? '', dataReference: reference(constant, editingRow.value) }
}

async function save() {
  const f = form.value
  const how = HOW.find((h) => h.id === f.how)
  if (f.how === 'set_by_hand' && !String(f.reason ?? '').trim()) {
    saveError.value = 'say why it has this value: a value set by hand needs a reason'
    return
  }
  saving.value = true
  if (f.how === 'calibrate') {
    saveError.value = (await props.calibrateValue?.({ name: editing.value, min: f.min, max: f.max,
      step: f.step || null })) ?? ''
  } else {
    // the value is written only where the form asks for one, and only when it changed
    const changed = shows('value') && String(f.value) !== String(editingRow.value?.value ?? '')
    saveError.value = (await props.saveOrigin?.({ name: editing.value,
      origin: how?.origin ?? f.how, dataReference: shows('reference') ? f.dataReference : '',
      reason: shows('reason') ? f.reason : '', value: changed ? Number(f.value) : null })) ?? ''
  }
  saving.value = false
  if (!saveError.value) {
    saved.value = editing.value
    editing.value = null
  }
}

// -- several values at once (#517): tick them, then one way for all of them --------------
const ticked = ref([])
const search = ref('')
// the values the search box shows; Tick every value ticks only these
const shownValues = computed(() => (props.origin?.values ?? []).filter((r) => matchesSearch(search.value, r.name)))
const editable = (r) => !(r.set_in ?? []).length
// the set steps that reset a value another source gives
const replacers = (r) => (r.calibrated_by?.length ?? 0) + (r.estimated_by?.length ?? 0) + resets(r).length
const resets = (r) => (r.replaced_by ?? []).filter((x) => x.how === 'reset').map((x) => x.step)
// a derived value, or an obs_data input, is kept one at a time, from its own form
const tickable = computed(() => shownValues.value
  .filter((r) => editable(r) && !keepsOnly(r)).map((r) => r.name))
const allTicked = computed(() => tickable.value.length > 0
  && tickable.value.every((n) => ticked.value.includes(n)))
function tickAll(on) {
  const rest = ticked.value.filter((n) => !tickable.value.includes(n))
  ticked.value = on ? [...rest, ...tickable.value] : rest
}
// no value of its own, nor a constant, for several: each keeps its value
const bulkHows = computed(() => hows.value.filter((h) => !['constant'].includes(h.id)))
const bulk = ref({ how: 'set_by_hand', reason: '', dataReference: '', step: '' })
const bulkShows = (field) => (HOW.find((h) => h.id === bulk.value.how)?.fields ?? []).includes(field)
const applying = ref(false)

async function applyBulk() {
  const b = bulk.value
  const how = HOW.find((h) => h.id === b.how)
  if (b.how === 'set_by_hand' && !String(b.reason ?? '').trim()) {
    saveError.value = 'say why they have these values: a value set by hand needs a reason'
    return
  }
  applying.value = true
  const rows = (props.origin?.values ?? []).filter((r) => ticked.value.includes(r.name))
  const calibrate = b.how === 'calibrate'
  saveError.value = !props.editValues ? 'editing is not available' : (await props.editValues({
    values: rows.map((r) => ({ name: r.name, ...(calibrate ? bounds(r.value) : {}) })),
    calibrate, step: b.step || null, origin: how?.origin ?? b.how,
    dataReference: bulkShows('reference') ? b.dataReference : '',
    reason: bulkShows('reason') ? b.reason : '' })) ?? ''
  if (!saveError.value) ticked.value = []
  applying.value = false
}

// the box's recognised physical constants not yet recorded as measured, to record at once
const constantsHere = computed(() => (props.originKinds.includes('measured')
  ? unrecordedConstants(props.origin?.values) : []))
const recording = ref(false)
async function recordConstants() {
  recording.value = true
  saveError.value = ''
  for (const m of constantsHere.value) {
    const why = await props.saveOrigin?.({ name: m.row.name, origin: 'measured',
      dataReference: reference(m.constant, m.row), reason: '' })
    if (why) {
      saveError.value = `${m.row.name}: ${why}`
      break
    }
  }
  recording.value = false
}

// where the value last recorded is now: null while it is in this box
const movedTo = computed(() => {
  if (!saved.value || props.origin?.values?.some((v) => v.name === saved.value)) return null
  return props.boxes.find((b) => b.values?.some((v) => v.name === saved.value)) ?? null
})

// a new box (or none) forgets the form
watch(() => props.origin?.id, (id, before) => {
  if (id === before) return
  editing.value = null
  ticked.value = []
  search.value = ''
  saveError.value = ''
  if (!id) saved.value = null
})

const detail = ref(null)
const error = ref('')
const loading = ref(false)

function name(id) {
  if (id === 'model') return 'the model'
  if (id === 'target') return 'the target'
  return String(id).replace(/^figure:/, '')
}

watch(
  () => props.edge,
  async (edge) => {
    detail.value = null
    error.value = ''
    if (!edge) return
    if (edge.key === 'reads') {
      detail.value = { what: 'files the figures read', rows: [], files: edge.files ?? [] }
      return
    }
    loading.value = true
    try {
      detail.value = await getWorkflowEdge(edge.source, edge.target, edge.key)
    } catch (e) {
      error.value = errorMessage(e)
    } finally {
      loading.value = false
    }
  },
  { immediate: true },
)

/** A parameter's component (with its slash) and its own name, so the name can lead and wrap. */
function splitName(qname) {
  const at = String(qname).lastIndexOf('/')
  return at < 0 ? ['', String(qname)] : [qname.slice(0, at + 1), qname.slice(at + 1)]
}
</script>

<template>
  <Dialog
    :visible="!!(edge || figure || origin)"
    modal
    :header="origin ? origin.title : figure ? `Figures: ${figure.id}` : edge ? `${name(edge.source)} → ${name(edge.target)}` : ''"
    :style="{ width: 'min(1000px, 95vw)' }"
    data-testid="workflow-edge-detail"
    @update:visible="(v) => { if (!v) emit('close') }"
  >
    <template v-if="origin">
      <p class="ed-hint">
        Each value's origin and its reason or data reference come from the model's parameters
        files. "Used in, then replaced by" names the steps whose model uses a value (one the
        final model does not keep is marked "replaced in the final model"), the set step that
        gives it, and the steps that replace it by calibration, estimation or a reset.
        <template v-if="originKinds.length">Edit sets a value by hand, records where it is from,
          or sends it to be calibrated; the value then moves to its box.</template>
      </p>
      <p v-if="movedTo" class="ed-moved" data-testid="workflow-origin-moved">
        <code>{{ saved }}</code> is now in
        <a href="#" @click.prevent="emit('open-origin', movedTo.id)">{{ movedTo.title }}</a>.
      </p>
      <p v-else-if="saved" class="ed-moved" data-testid="workflow-origin-moved">
        Recorded for <code>{{ saved }}</code>.
      </p>
      <p v-if="constantsHere.length" class="ed-constants" data-testid="workflow-origin-constants">
        {{ constantsHere.length }} of these look{{ constantsHere.length === 1 ? 's' : '' }} like
        physical constants:
        {{ constantsHere.map((m) => `${m.row.name.split('/').pop()} (${m.constant.label})`).join(', ') }}.
        <Button
          type="button"
          size="small"
          outlined
          :disabled="recording"
          :label="`Record ${constantsHere.length === 1 ? 'it' : 'them'} as measured (CODATA 2018)`"
          data-testid="workflow-origin-record-constants"
          @click="recordConstants"
        />
      </p>
      <form
        v-if="ticked.length"
        class="ed-form ed-bulk"
        data-testid="workflow-origin-bulk"
        @submit.prevent="applyBulk"
      >
        <strong class="ed-wide">{{ ticked.length }} ticked: set them all the same way</strong>
        <label class="ed-how">How
          <select v-model="bulk.how" data-testid="workflow-origin-bulk-kind">
            <option v-for="h in bulkHows" :key="h.id" :value="h.id">{{ h.label }}</option>
          </select>
        </label>
        <label v-if="bulkShows('reference')" class="ed-grow">Data reference
          <input v-model="bulk.dataReference" data-testid="workflow-origin-bulk-reference" />
        </label>
        <label v-if="bulkShows('reason')" class="ed-grow">Reason
          <input v-model="bulk.reason" data-testid="workflow-origin-bulk-reason" />
        </label>
        <label v-if="bulkShows('calibrate')">In
          <select v-model="bulk.step" data-testid="workflow-origin-bulk-step">
            <option v-for="c in calibrations" :key="c" :value="c">{{ c }}</option>
            <option value="">a new calibration step</option>
          </select>
        </label>
        <p v-if="bulkShows('value') || bulkShows('calibrate')" class="ed-hint ed-wide">
          Each keeps its own value<template v-if="bulkShows('calibrate')">, and is calibrated
          between a tenth and ten times it (edit one to change its bounds)</template>.
        </p>
        <span class="ed-form-buttons">
          <Button type="submit" size="small" label="Apply" :disabled="applying" data-testid="workflow-origin-bulk-apply" />
          <Button type="button" size="small" text severity="secondary" label="Untick" @click="ticked = []" />
        </span>
      </form>
      <p v-if="saveError && !editing" class="ed-error" data-testid="workflow-origin-error">{{ saveError }}</p>
      <p v-if="!origin.values.length" class="ed-hint">No values are left in this box.</p>
      <ParamSearch v-if="origin.values.length > 1" v-model="search" testid="workflow-origin-search" />
      <div v-if="origin.values.length" class="ed-scroll">
      <table class="ed-table" data-testid="workflow-origin-values">
        <tr>
          <th v-if="originKinds.length" class="ed-tick">
            <input
              type="checkbox"
              :checked="allTicked"
              :disabled="!tickable.length"
              title="Tick every value, to set them all one way"
              data-testid="workflow-origin-tick-all"
              @change="tickAll($event.target.checked)"
            />
          </th>
          <th>parameter</th><th class="ed-num-cell">value</th><th>units</th><th>why</th><th>used in, then replaced by</th>
          <th v-if="originKinds.length" />
        </tr>
        <template v-for="r in shownValues" :key="r.name">
          <tr>
            <td v-if="originKinds.length" class="ed-tick">
              <input
                v-if="tickable.includes(r.name)"
                v-model="ticked"
                type="checkbox"
                :value="r.name"
                :data-testid="`workflow-origin-tick-${r.name}`"
              />
            </td>
            <td class="ed-name" :title="r.name">
              <code><span class="ed-comp">{{ splitName(r.name)[0] }}</span><wbr />{{ splitName(r.name)[1] }}</code>
            </td>
            <td class="ed-num-cell">{{ fmtSci(r.value) }}</td><td class="ed-units">{{ r.units }}</td>
            <td class="ed-hint ed-why">{{ r.note }}</td>
            <td class="ed-steps" :title="r.use || null">
              <div v-if="r.used_by?.length || r.in_target === false" class="ed-line">
              <span v-if="r.used_by?.length" class="ed-steplabel">used in</span>
              <a
                v-for="s in r.used_by ?? []"
                :key="`use-${s}`"
                href="#"
                class="ed-step"
                title="Its model uses this value"
                :data-testid="`workflow-origin-used-in-${s}`"
                @click.prevent="emit('step', s)"
              >{{ s }}</a>
              <span
                v-if="r.in_target === false"
                class="ed-hint ed-replaced"
                :data-testid="`workflow-origin-not-kept-${r.name}`"
              >replaced in the final model</span>
              </div>
              <div v-if="(r.set_in ?? []).length || replacers(r)" class="ed-line">
              <span v-if="r.set_in?.length" class="ed-steplabel">set in</span>
              <a
                v-for="s in r.set_in ?? []"
                :key="`set-${s}`"
                href="#"
                class="ed-step"
                title="Set by hand in this step: open its form to change it"
                :data-testid="`workflow-origin-set-in-${s}`"
                @click.prevent="emit('edit-step', s)"
              >{{ s }}</a>
              <span v-if="r.calibrated_by?.length" class="ed-steplabel">calibrated</span>
              <a
                v-for="s in r.calibrated_by ?? []"
                :key="s"
                href="#"
                class="ed-step"
                :data-testid="`workflow-origin-step-${s}`"
                @click.prevent="emit('step', s)"
              >{{ s }}</a>
              <span v-if="r.estimated_by?.length" class="ed-steplabel">estimated</span>
              <a
                v-for="s in r.estimated_by ?? []"
                :key="`est-${s}`"
                href="#"
                class="ed-step"
                title="Estimated in this uq step"
                :data-testid="`workflow-origin-estimated-in-${s}`"
                @click.prevent="emit('step', s)"
              >{{ s }}</a>
              <span v-if="resets(r).length" class="ed-steplabel">reset</span>
              <a
                v-for="s in resets(r)"
                :key="`reset-${s}`"
                href="#"
                class="ed-step"
                title="Reset by hand in this set step: open its form"
                :data-testid="`workflow-origin-reset-in-${s}`"
                @click.prevent="emit('edit-step', s)"
              >{{ s }}</a>
              </div>
            </td>
            <td v-if="originKinds.length" class="ed-action">
              <Button
                v-if="editing !== r.name && editable(r)"
                type="button"
                size="small"
                text
                icon="pi pi-pencil"
                label="Edit"
                :data-testid="`workflow-origin-edit-${r.name}`"
                @click="startEdit(r)"
              />
            </td>
          </tr>
          <tr v-if="editing === r.name" class="ed-form-row">
            <td colspan="7">
              <form class="ed-form" data-testid="workflow-origin-form" @submit.prevent="save">
                <p v-if="r.derivation" class="ed-hint" data-testid="workflow-origin-derived">
                  Derivation <code>{{ r.derivation }}</code> sets this value. Set it by hand or
                  calibrate it to keep a value of its own: the derivation then no longer sets it.
                </p>
                <p v-else-if="r.constant_of" class="ed-hint" data-testid="workflow-origin-constant-of">
                  A constant of derivation <code>{{ r.constant_of }}</code>: the values it derives
                  follow this one, in a calibration too.<template v-if="obsInput(r)"> Each step's
                  obs_data gives its value; set it by hand or calibrate it to use a value of its
                  own.</template>
                </p>
                <label class="ed-how">How is it set?
                  <select v-model="form.how" data-testid="workflow-origin-kind">
                    <option v-for="h in hows" :key="h.id" :value="h.id">{{ h.label }}</option>
                  </select>
                </label>
                <p
                  v-if="looksLike && form.how !== 'constant' && hows.some((h) => h.id === 'constant')"
                  class="ed-hint ed-wide"
                  data-testid="workflow-origin-looks-like"
                >
                  This looks like the {{ looksLike.constant.label }}.
                  <a href="#" @click.prevent="useConstant(looksLike.constant.key)">Record it as one</a>.
                </p>
                <label v-if="shows('constant')">Constant
                  <select
                    :value="form.constant"
                    data-testid="workflow-origin-constant"
                    @change="useConstant($event.target.value)"
                  >
                    <option value="" disabled>choose one</option>
                    <option v-for="c in CONSTANTS" :key="c.key" :value="c.key">{{ c.label }} ({{ c.key }})</option>
                  </select>
                </label>
                <label v-if="shows('value')">Value
                  <input v-model="form.value" type="number" step="any" data-testid="workflow-origin-value" />
                </label>
                <label v-if="shows('reference')" class="ed-grow">Data reference
                  <input v-model="form.dataReference" data-testid="workflow-origin-reference"
                         placeholder="a citation, a data file, a derivation" />
                </label>
                <label v-if="shows('reason')" class="ed-grow">Reason
                  <input v-model="form.reason" data-testid="workflow-origin-reason"
                         placeholder="why this value" />
                </label>
                <template v-if="shows('calibrate')">
                  <label>In
                    <select v-model="form.step" data-testid="workflow-origin-step">
                      <option v-for="c in calibrations" :key="c" :value="c">{{ c }}</option>
                      <option value="">a new calibration step</option>
                    </select>
                  </label>
                  <label>Between
                    <input v-model="form.min" type="number" step="any" class="ed-num"
                           data-testid="workflow-origin-min" />
                  </label>
                  <label>and
                    <input v-model="form.max" type="number" step="any" class="ed-num"
                           data-testid="workflow-origin-max" />
                  </label>
                  <p v-if="!form.step" class="ed-hint ed-wide">
                    A new calibration step fits the study's obs_data, on the target's model.
                  </p>
                </template>
                <span v-if="form.how !== 'python'" class="ed-form-buttons">
                  <Button type="submit" size="small" label="Save" :disabled="saving" data-testid="workflow-origin-save" />
                  <Button type="button" size="small" text severity="secondary" label="Cancel" @click="editing = null" />
                </span>
              </form>
              <PythonDerivationForm
                v-if="form.how === 'python' && pythonDerivations"
                :row="r"
                :existing="pythonOf"
                :parameters="(boxes ?? []).flatMap((b) => b.values ?? []).filter((v) => !v.constant_of).map((v) => v.name)"
                :save="pythonDerivations.save"
                :remove="pythonDerivations.remove"
                @done="saved = editing; editing = null"
                @cancel="editing = null"
              />
              <p v-if="saveError" class="ed-error" data-testid="workflow-origin-error">{{ saveError }}</p>
            </td>
          </tr>
        </template>
      </table>
      </div>
    </template>

    <template v-else-if="figure">
      <p v-if="figure.description">{{ figure.description }}</p>
      <p class="ed-label">Command</p>
      <pre class="ed-code">{{ figure.command }}</pre>
      <p class="ed-label">Reads</p>
      <ul class="ed-files"><li v-for="f in figure.reads ?? []" :key="f"><code>{{ f }}</code></li></ul>
      <p class="ed-label">Writes</p>
      <ul class="ed-files"><li v-for="f in figure.writes ?? []" :key="f"><code>{{ f }}</code></li></ul>
    </template>

    <template v-else-if="edge">
      <p v-if="loading" class="ed-hint late-loader">Reading the run…</p>
      <p v-if="error" class="ed-error">{{ error }}</p>
      <WorkflowEdgeBody v-if="detail" :edge="edge" :detail="detail" />
    </template>
  </Dialog>
</template>

<style scoped>
.ed-what {
  margin: 0 0 0.4rem;
}
.ed-hint {
  opacity: 0.7;
  font-size: 0.88em;
}
.ed-error {
  color: #e84a5f;
}
.ed-label {
  margin: 0.6rem 0 0.2rem;
  font-size: 0.72rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  opacity: 0.7;
}
.ed-code {
  white-space: pre-wrap;
  font-size: 0.8rem;
  margin: 0;
}
.ed-files {
  margin: 0;
  padding-left: 1.2rem;
  font-size: 0.82rem;
  max-height: 220px;
  overflow: auto;
}
.ed-scroll {
  overflow-x: auto;
  margin: 0.6rem 0 0;
}
.ed-table {
  border-collapse: collapse;
  font-size: 0.84rem;
  width: 100%;
}
.ed-table th,
.ed-table td {
  text-align: left;
  padding: 6px 10px;
  border-bottom: 1px solid var(--p-content-border-color, #444);
  font-variant-numeric: tabular-nums;
  vertical-align: middle;
}
.ed-table th {
  opacity: 0.7;
  font-weight: 600;
  font-size: 0.78rem;
  white-space: nowrap;
}
.ed-table tr:not(.ed-form-row):hover td {
  background: color-mix(in srgb, var(--p-primary-color, #10b981) 5%, transparent);
}
/* A parameter's own name leads; its component is muted, and the name breaks after the slash. */
.ed-name { min-width: 12rem; }
.ed-name code { overflow-wrap: anywhere; }
.ed-comp { opacity: 0.6; }
.ed-table th.ed-num-cell,
.ed-table td.ed-num-cell { text-align: right; white-space: nowrap; }
.ed-units { white-space: nowrap; }
.ed-table td.ed-why {
  min-width: 10rem;
  opacity: 1;
  color: var(--p-text-muted-color, #888);
}
.ed-steps .ed-step { white-space: nowrap; color: var(--p-primary-color, #10b981); }
.ed-action { text-align: right; white-space: nowrap; }
.ed-step + .ed-step, .ed-step + .ed-replaced { margin-left: 0.5em; }
.ed-steplabel { white-space: nowrap; font-size: 0.82em; color: var(--p-text-muted-color, #888); margin-right: 0.3em; }
.ed-steplabel:not(:first-child) { margin-left: 0.6em; }
.ed-replaced { font-size: 0.85em; white-space: nowrap; }
.ed-moved {
  margin: 0.3rem 0;
  font-size: 0.88em;
}
.ed-grow { flex: 1 1 14rem; }
.ed-tick { width: 1.4rem; }
.ed-bulk {
  margin: 0.6rem 0;
  padding: 0.6rem 0.8rem;
  border: 1px solid var(--p-content-border-color, #444);
  border-radius: 8px;
}
.ed-grow input { width: 100%; }
.ed-wide { flex-basis: 100%; margin: 0; }
.ed-num { width: 7rem; }
.ed-constants {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.4rem 0.8rem;
  margin: 0.6rem 0;
  font-size: 0.88em;
}
.ed-form {
  display: flex;
  flex-wrap: wrap;
  gap: 0.6rem 1rem;
  align-items: flex-end;
}
/* The open edit sits apart from the rows around it. */
.ed-form-row > td {
  padding: 0.7rem 0.9rem;
  background: color-mix(in srgb, var(--p-primary-color, #10b981) 7%, transparent);
}
.ed-form label {
  display: flex;
  flex-direction: column;
  font-size: 0.75rem;
  gap: 4px;
  opacity: 0.9;
}
.ed-how { flex: 1 1 18rem; }
.ed-form input,
.ed-form select {
  min-width: 10rem;
  padding: 0.4rem 0.55rem;
  border: 1px solid var(--p-content-border-color, #555);
  border-radius: 6px;
  background: var(--p-content-background, transparent);
  color: inherit;
  font: inherit;
  font-size: 0.85rem;
}
.ed-form input:focus,
.ed-form select:focus {
  outline: none;
  border-color: var(--p-primary-color, #10b981);
}
.ed-form-buttons {
  display: flex;
  gap: 0.4rem;
  margin-left: auto;
}
</style>
