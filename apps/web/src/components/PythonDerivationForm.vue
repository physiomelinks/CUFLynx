<script setup>
/**
 * A value of the workflow's target set by a Python function the user writes (Q-0337, Q-0379):
 * the derivation's name, its inputs (a parameter of the target, or an obs_data input_item or
 * data_item), its fixed constants (value, units, and where each is from) and the function.
 * CellML derivations are the default; this is the other way. libcuflynx makes each obs_data
 * input and fixed constant a parameter of the model, `derivation_<name>/<symbol>`, which can be
 * set by hand or calibrated, and runs the function again whenever a parameter it reads is set.
 */
import { ref, watch } from 'vue'
import Button from 'primevue/button'

const props = defineProps({
  // The value the derivation sets ({name, value, units}).
  row: { type: Object, required: true },
  // The target's own Python derivation that sets it now (as the server reads it), or null.
  existing: { type: Object, default: null },
  // The target's values, a parameter input can name.
  parameters: { type: Array, default: () => [] },
  // async ({output, derivation}) => '' when written, else why not
  save: { type: Function, required: true },
  // async (name) => '' when removed, else why not
  remove: { type: Function, default: null },
})
const emit = defineEmits(['done', 'cancel'])

const KINDS = [
  { id: 'parameter', label: 'a parameter of the target' },
  { id: 'input_item', label: 'an obs_data input_item' },
  { id: 'data_item', label: 'an obs_data data_item' },
]
const CONSTANT_ORIGINS = [
  { id: 'set_by_hand', label: 'set by hand' },
  { id: 'measured', label: 'measured' },
  { id: 'inherited', label: 'inherited' },
]

/** A Python identifier from a parameter's variable name. */
const symbolOf = (name) => (String(name).split('/').pop().replace(/\W/g, '_').replace(/^(\d)/, '_$1') || 'out')

function template(symbol) {
  return 'def derive(inputs, units):\n'
    + '    """inputs: {symbol: value} of the inputs and fixed constants; units: {symbol: units}."""\n'
    + `    return {"${symbol}": inputs["x"]}\n`
}

const form = ref({})
const error = ref('')
const busy = ref(false)

function start() {
  const e = props.existing
  const symbol = e ? (Object.entries(e.outputs ?? {}).find(([, p]) => p === props.row.name)?.[0]
    ?? symbolOf(props.row.name)) : symbolOf(props.row.name)
  form.value = {
    name: e?.name ?? `${symbolOf(props.row.name)}_derivation`,
    symbol,
    inputs: e ? Object.entries(e.inputs ?? {}).map(([s, source]) => {
      const [kind, target] = Object.entries(source)[0] ?? ['parameter', '']
      return { symbol: s, kind, target }
    }) : [{ symbol: 'x', kind: 'parameter', target: '' }],
    constants: (e?.fixed_constants ?? []).map((c) => ({ name: c.name, value: c.value ?? '',
      units: c.units ?? '', origin: c.origin ?? 'set_by_hand', reason: c.reason ?? '',
      dataReference: c.data_reference ?? '' })),
    source: e?.source || template(symbol),
    comment: e?.comment ?? '',
  }
  error.value = ''
}
watch(() => [props.row?.name, props.existing], start, { immediate: true })

const addInput = () => form.value.inputs.push({ symbol: '', kind: 'parameter', target: '' })
const addConstant = () => form.value.constants.push({ name: '', value: '', units: '',
  origin: 'set_by_hand', reason: '', dataReference: '' })

/** The form as the server takes it. */
function derivation() {
  const f = form.value
  return {
    name: f.name.trim(),
    symbol: f.symbol.trim(),
    source: f.source,
    inputs: Object.fromEntries(f.inputs.filter((i) => i.symbol.trim())
      .map((i) => [i.symbol.trim(), { [i.kind]: i.target.trim() }])),
    fixed_constants: f.constants.filter((c) => c.name.trim()).map((c) => ({
      name: c.name.trim(), value: c.value === '' ? null : Number(c.value), units: c.units.trim(),
      origin: c.origin, reason: c.reason.trim(), data_reference: c.dataReference.trim() })),
    comment: f.comment.trim(),
  }
}

async function submit() {
  busy.value = true
  error.value = (await props.save({ output: props.row.name, derivation: derivation() })) ?? ''
  busy.value = false
  if (!error.value) emit('done')
}

async function drop() {
  busy.value = true
  error.value = (await props.remove?.(props.existing.name)) ?? ''
  busy.value = false
  if (!error.value) emit('done')
}
</script>

<template>
  <form class="pd" data-testid="python-derivation-form" @submit.prevent="submit">
    <p class="pd-hint">
      A Python function sets <code>{{ row.name }}</code> from its inputs and constants, before
      every simulation in which one of them changes. CellML derivations are the default: use
      this for what CellML cannot say (a fit, a lookup, an implicit solve). Each obs_data input
      and fixed constant becomes a parameter, <code>derivation_{{ form.name || '…' }}/&lt;symbol&gt;</code>,
      you can set by hand or calibrate.
    </p>
    <div class="pd-row">
      <label>Derivation name
        <input v-model="form.name" :disabled="!!existing" data-testid="python-derivation-name" />
      </label>
      <label>Returns the value as
        <input v-model="form.symbol" class="pd-sym" data-testid="python-derivation-symbol" />
      </label>
    </div>

    <p class="pd-label">Inputs</p>
    <table class="pd-table"><tbody>
      <tr v-for="(i, n) in form.inputs" :key="`in-${n}`">
        <td><input v-model="i.symbol" class="pd-sym" placeholder="symbol" :data-testid="`python-derivation-input-symbol-${n}`" /></td>
        <td>
          <select v-model="i.kind" :data-testid="`python-derivation-input-kind-${n}`">
            <option v-for="k in KINDS" :key="k.id" :value="k.id">{{ k.label }}</option>
          </select>
        </td>
        <td>
          <select v-if="i.kind === 'parameter'" v-model="i.target" :data-testid="`python-derivation-input-target-${n}`">
            <option value="" disabled>choose one</option>
            <option v-for="p in parameters.filter((p) => p !== row.name)" :key="p" :value="p">{{ p }}</option>
          </select>
          <input v-else v-model="i.target" placeholder="data_item_name" :data-testid="`python-derivation-input-target-${n}`" />
        </td>
        <td><Button type="button" size="small" text icon="pi pi-times" aria-label="Remove input" @click="form.inputs.splice(n, 1)" /></td>
      </tr>
    </tbody></table>
    <Button type="button" size="small" text icon="pi pi-plus" label="Input" data-testid="python-derivation-add-input" @click="addInput" />

    <p class="pd-label">Fixed constants <span class="pd-hint">(such as a ratio of 0.02: each can then vary)</span></p>
    <table class="pd-table"><tbody>
      <tr v-for="(c, n) in form.constants" :key="`c-${n}`">
        <td><input v-model="c.name" class="pd-sym" placeholder="symbol" :data-testid="`python-derivation-constant-name-${n}`" /></td>
        <td><input v-model="c.value" type="number" step="any" class="pd-num" placeholder="value" :data-testid="`python-derivation-constant-value-${n}`" /></td>
        <td><input v-model="c.units" class="pd-sym" placeholder="units" :data-testid="`python-derivation-constant-units-${n}`" /></td>
        <td>
          <select v-model="c.origin" :data-testid="`python-derivation-constant-origin-${n}`">
            <option v-for="o in CONSTANT_ORIGINS" :key="o.id" :value="o.id">{{ o.label }}</option>
          </select>
        </td>
        <td>
          <input v-if="c.origin === 'set_by_hand'" v-model="c.reason" placeholder="why this value" :data-testid="`python-derivation-constant-reason-${n}`" />
          <input v-else v-model="c.dataReference" placeholder="where it is from" :data-testid="`python-derivation-constant-reference-${n}`" />
        </td>
        <td><Button type="button" size="small" text icon="pi pi-times" aria-label="Remove constant" @click="form.constants.splice(n, 1)" /></td>
      </tr>
    </tbody></table>
    <Button type="button" size="small" text icon="pi pi-plus" label="Fixed constant" data-testid="python-derivation-add-constant" @click="addConstant" />

    <label class="pd-label pd-block">Function
      <textarea v-model="form.source" class="pd-code" rows="7" spellcheck="false" data-testid="python-derivation-source" />
    </label>
    <label class="pd-block">Comment
      <input v-model="form.comment" placeholder="why the equation holds" data-testid="python-derivation-comment" />
    </label>
    <span class="pd-buttons">
      <Button type="submit" size="small" label="Save" :disabled="busy" data-testid="python-derivation-save" />
      <Button
        v-if="existing && remove"
        type="button"
        size="small"
        severity="danger"
        text
        label="Remove the derivation"
        :disabled="busy"
        data-testid="python-derivation-remove"
        @click="drop"
      />
      <Button type="button" size="small" text severity="secondary" label="Cancel" @click="emit('cancel')" />
    </span>
    <p v-if="error" class="pd-error" data-testid="python-derivation-error">{{ error }}</p>
  </form>
</template>

<style scoped>
.pd { display: flex; flex-direction: column; gap: 0.35rem; font-size: 0.85rem; }
.pd-row { display: flex; gap: 0.75rem; flex-wrap: wrap; }
.pd label { display: flex; flex-direction: column; gap: 0.15rem; }
.pd-block input, .pd-block textarea { width: 100%; }
.pd-label { margin: 0.35rem 0 0; font-weight: 600; }
.pd-hint { color: var(--p-text-muted-color, #666); font-weight: normal; margin: 0; }
.pd-table td { padding: 0.1rem 0.25rem 0.1rem 0; }
.pd-sym { width: 8rem; }
.pd-num { width: 7rem; }
.pd-code { font-family: monospace; font-size: 0.8rem; }
.pd-buttons { display: flex; gap: 0.5rem; margin-top: 0.25rem; }
.pd-error { color: var(--p-red-600, #c00); margin: 0; white-space: pre-wrap; }
</style>
