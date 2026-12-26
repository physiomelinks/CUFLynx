<script setup>
/**
 * The form of a Sweep action box: the merged target run over the protocol of the study's
 * obs_data, once per point of the parameters swept. Each parameter is swept over a range
 * (min to max, a number of points, evenly or by ratio; the bounds of the study's params_for_id
 * filled in when it names the parameter) or over multiples of its own value. All
 * combinations, or one parameter at a time; parameters put in one group move together (CA's
 * ``zip``: the i-th point of a group takes each member's i-th value). Saving makes the box CA's sweep step
 * (POST /api/workflow/sweep), checked by CA.
 *
 * Given an existing simulate or sweep `step` instead of a `draft`, the form opens on its
 * settings (its swept parameters, design and the variables it records; its own obs_data) and
 * Save rewrites that step in place (`stepId`): with no parameter swept it is a simulate step.
 */
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import { computed, ref, watch } from 'vue'

const props = defineProps({
  // The action box being set up, or null.
  draft: { type: String, default: null },
  // Or the simulate or sweep step being edited (the workflow file's step object), or null.
  step: { type: Object, default: null },
  // async () => {candidates: [{name, min, max}]} from the study's params_for_id, or throws.
  load: { type: Function, default: null },
  // Constants of the model: component/name.
  parametersOffered: { type: Array, default: () => [] },
  // The study's obs_data file, whose protocol the sweep runs, or '' when it has none.
  obsData: { type: String, default: '' },
  // async ({draft, parameters, design, zip?}) or, editing, ({stepId, parameters, design,
  // outputs, zip?}) => '' when done, else why not. `zip` only when some parameters move together.
  save: { type: Function, required: true },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['close', 'edit-obs-data'])

const DEFAULT_FACTORS = '0.5, 1, 2'
const GROUPS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'

const candidates = ref([])
const rows = ref([])
const design = ref('grid')
// the variables recorded, as text (editing: the step's; empty: what its obs_data names)
const outputs = ref('')
const why = ref('')
const saving = ref(false)

// the box the form is open on: the new one, or the step edited
const editing = computed(() => (props.draft ? null : props.step))
const boxId = computed(() => props.draft || props.step?.id || null)
// the protocol the runs follow: the step's own obs_data when editing, else the study's
const protocol = computed(() => (editing.value ? (typeof editing.value.obs_data === 'string'
  ? editing.value.obs_data : '') : props.obsData))

function newRow() {
  return { parameter: '', mode: 'factors', min: null, max: null, points: 5, scale: 'linear',
           factors: DEFAULT_FACTORS, values: '', group: '' }
}

/** A row for one of CA's sweep ranges (a range, multiples of its value, or values). */
function rowOf(parameter, range) {
  const row = { ...newRow(), parameter }
  if (Array.isArray(range?.factors)) return { ...row, factors: range.factors.join(', ') }
  if (Array.isArray(range?.values)) return { ...row, mode: 'values', values: range.values.join(', ') }
  return { ...row, mode: 'range', min: range?.min ?? null, max: range?.max ?? null,
    points: range?.points ?? 5, scale: range?.scale ?? 'linear' }
}

watch(boxId, async (box) => {
  const step = editing.value
  rows.value = step ? Object.entries(step.sweep?.parameters ?? {}).map(([n, r]) => rowOf(n, r))
    : [newRow()]
  for (const [g, members] of (step?.sweep?.zip ?? []).entries()) {
    for (const row of rows.value) if (members.includes(row.parameter)) row.group = GROUPS[g]
  }
  design.value = step?.sweep?.design ?? 'grid'
  outputs.value = (step?.sweep?.outputs ?? step?.simulate?.outputs ?? []).join(', ')
  why.value = ''
  candidates.value = []
  if (!box || !props.load) return
  try {
    candidates.value = (await props.load())?.candidates ?? []
  } catch {
    // no params_for_id: names come from the model, with no bounds
  }
}, { immediate: true })

/** Names offered: the params_for_id's single-name entries first (they have bounds), then the
 * model's other constants. */
const offered = computed(() => {
  const named = candidates.value.map((c) => c.name).filter((n) => !n.includes('+'))
  return [...named, ...props.parametersOffered.filter((p) => !named.includes(p))]
})

/** A parameter the params_for_id bounds: sweep it over that range. */
function onName(row) {
  const c = candidates.value.find((x) => x.name === row.parameter.trim())
  if (c && Number.isFinite(c.min) && Number.isFinite(c.max)) {
    row.mode = 'range'
    row.min = c.min
    row.max = c.max
    row.scale = c.min > 0 && c.max / c.min >= 100 ? 'log' : 'linear'
  }
}

function factorList(text) {
  return String(text ?? '').split(/[\s,;]+/).filter(Boolean).map(Number)
}

function pointsOf(row) {
  if (row.mode === 'range') return Number(row.points) || 0
  return factorList(row.mode === 'values' ? row.values : row.factors).length
}

const filled = computed(() => rows.value.filter((r) => r.parameter.trim()))
// the groups a row can join (a group needs two parameters), and any a row is still in
const groupNames = computed(() => {
  const used = Math.max(0, ...rows.value.map((r) => GROUPS.indexOf(r.group) + 1))
  return GROUPS.slice(0, Math.max(1, Math.floor(filled.value.length / 2), used)).split('')
})
// the rows of each group that moves together, by group name, while 2+ parameters are swept
const groups = computed(() => {
  const out = {}
  if (filled.value.length < 2) return out
  for (const r of filled.value) if (r.group) (out[r.group] ??= []).push(r)
  return out
})
// a removed row that leaves fewer than two rows clears every group: a group left over would come
// back unseen when a row is added. An emptied name keeps its group, so retyping it loses nothing.
watch(() => rows.value.length, (n) => {
  if (n < 2) for (const r of rows.value) r.group = ''
})
/** Why the groups cannot be saved, or ''. */
const groupProblem = computed(() => {
  for (const [g, members] of Object.entries(groups.value)) {
    const names = members.map((r) => r.parameter.trim())
    if (members.length < 2) {
      return `Group ${g} has only ${names[0]}: give it a second parameter, or set it on its own.`
    }
    const counts = members.map(pointsOf)
    if (new Set(counts).size > 1) {
      return `Group ${g} moves ${names.join(', ')} together, so each needs the same `
        + `number of values (now ${counts.join(', ')}).`
    }
  }
  return ''
})
/** The sweep's axes: a group counts once, where its first member is. */
const axes = computed(() => filled.value.filter((r) => !r.group || !groups.value[r.group]
  || groups.value[r.group][0] === r))
/** How many runs the sweep makes: every combination, or each axis's points in turn. */
const runs = computed(() => {
  const counts = axes.value.map(pointsOf)
  if (!counts.length) return editing.value ? 1 : 0
  return design.value === 'grid' ? counts.reduce((a, b) => a * b, 1) : counts.reduce((a, b) => a + b, 0)
})

/** The rows as CA's sweep parameters, or why they are not ready. */
function parameters() {
  // an edited step with nothing swept is one run (CA's simulate step)
  if (!filled.value.length && editing.value) return [{}, '']
  if (!filled.value.length) return [null, 'Choose at least one parameter to sweep.']
  const out = {}
  for (const r of filled.value) {
    const name = r.parameter.trim()
    if (out[name]) return [null, `${name} is in the sweep twice.`]
    if (r.mode === 'range') {
      if (!Number.isFinite(r.min) || !Number.isFinite(r.max) || r.min >= r.max) {
        return [null, `${name}: give a min below its max.`]
      }
      if (!Number.isInteger(r.points) || r.points < 2) return [null, `${name}: give at least 2 points.`]
      if (r.scale === 'log' && r.min <= 0) return [null, `${name}: a log range needs a min above 0.`]
      out[name] = { min: r.min, max: r.max, points: r.points, scale: r.scale }
    } else if (r.mode === 'values') {
      const values = factorList(r.values)
      if (!values.length || !values.every(Number.isFinite)) {
        return [null, `${name}: give the values as numbers, e.g. 1, 2, 5.`]
      }
      out[name] = { values }
    } else {
      const factors = factorList(r.factors)
      if (!factors.length || !factors.every(Number.isFinite)) {
        return [null, `${name}: give the multiples as numbers, e.g. ${DEFAULT_FACTORS}.`]
      }
      out[name] = { factors }
    }
  }
  if (groupProblem.value) return [null, groupProblem.value]
  return [out, '']
}

/** CA's `zip`: the names in each group, groups in order. */
function zipGroups() {
  return Object.keys(groups.value).sort().map((g) => groups.value[g].map((r) => r.parameter.trim()))
}

async function onSave() {
  const [swept, wrong] = parameters()
  why.value = wrong
  if (!swept) return
  saving.value = true
  const zip = zipGroups()
  why.value = await props.save({
    ...(editing.value
      ? { stepId: editing.value.id, parameters: swept, design: design.value,
          outputs: String(outputs.value).split(/[\s,;]+/).filter(Boolean) }
      : { draft: props.draft, parameters: swept, design: design.value }),
    ...(zip.length ? { zip } : {}),
  })
  saving.value = false
  if (!why.value) emit('close')
}
</script>

<template>
  <Dialog
    :visible="!!boxId"
    modal
    :header="!boxId ? '' : draft ? `Sweep: ${draft}` : `Edit ${boxId}`"
    :style="{ width: 'min(1040px, 95vw)' }"
    data-testid="workflow-sweep-form"
    @update:visible="(v) => !v && emit('close')"
  >
    <template v-if="boxId">
      <p class="sw-hint">
        <template v-if="editing">
          Runs its model once per point below; with no parameter swept, once (a simulation).
        </template>
        <template v-else>
          Runs the target, with every calibrated and set value merged, once per point below.
        </template>
      </p>
      <div v-if="editing" class="sw-obs" data-testid="workflow-sweep-obs">
        <span v-if="protocol">Each run follows the protocol of <code>{{ protocol }}</code>.</span>
        <label class="sw-outputs">
          Records
          <input v-model="outputs" placeholder="the variables its obs_data's items name"
                 data-testid="workflow-sweep-outputs" />
        </label>
      </div>
      <div v-else class="sw-obs" :class="{ missing: !obsData }" data-testid="workflow-sweep-obs">
        <template v-if="obsData">
          Each run follows the protocol of <code>{{ obsData }}</code> and records the variables
          its items name.
        </template>
        <template v-else>
          A sweep needs an obs_data: its protocol says how long each run is and what it records.
        </template>
        <Button
          :label="obsData ? 'Open the obs_data' : 'Write its obs_data'"
          icon="pi pi-file-edit"
          size="small"
          text
          data-testid="workflow-sweep-edit-obs"
          @click="emit('edit-obs-data')"
        />
      </div>
      <datalist id="sw-params"><option v-for="p in offered" :key="p" :value="p" /></datalist>
      <div v-for="(r, i) in rows" :key="i" class="sw-row" :data-testid="`workflow-sweep-row-${i}`">
        <input
          v-model="r.parameter"
          list="sw-params"
          class="sw-name"
          :title="r.parameter"
          placeholder="component/parameter"
          data-testid="workflow-sweep-name"
          @change="onName(r)"
        />
        <select v-model="r.mode" class="sw-mode" data-testid="workflow-sweep-mode">
          <option value="range">from … to</option>
          <option value="factors">times its value</option>
          <option value="values">these values</option>
        </select>
        <template v-if="r.mode === 'range'">
          <input v-model.number="r.min" type="number" step="any" class="sw-num" placeholder="min" />
          <input v-model.number="r.max" type="number" step="any" class="sw-num" placeholder="max" />
          <input v-model.number="r.points" type="number" min="2" step="1" class="sw-pts" title="points" />
          <span class="sw-unit">points</span>
          <select v-model="r.scale" class="sw-scale">
            <option value="linear">evenly</option>
            <option value="log">by ratio (log)</option>
          </select>
        </template>
        <input
          v-else-if="r.mode === 'values'"
          v-model="r.values"
          class="sw-factors"
          placeholder="1, 2, 5"
          data-testid="workflow-sweep-values"
        />
        <input
          v-else
          v-model="r.factors"
          class="sw-factors"
          placeholder="0.5, 1, 2"
          data-testid="workflow-sweep-factors"
        />
        <select
          v-if="filled.length > 1"
          v-model="r.group"
          class="sw-group"
          title="Parameters in one group move together: the i-th run takes each one's i-th value"
          data-testid="workflow-sweep-group"
        >
          <option value="">on its own</option>
          <option v-for="g in groupNames" :key="g" :value="g">with group {{ g }}</option>
        </select>
        <Button icon="pi pi-times" text size="small" title="Remove" @click="rows.splice(i, 1)" />
      </div>
      <Button label="Add a parameter" icon="pi pi-plus" text size="small" data-testid="workflow-sweep-add"
              @click="rows.push(newRow())" />
      <p v-if="Object.keys(groups).length" class="sw-hint" data-testid="workflow-sweep-zip-hint">
        Parameters in one group move together, as one: the first run takes each one's first
        value, the second run each one's second value, and so on.
      </p>
      <div v-if="filled.length > 1" class="sw-design">
        <label><input v-model="design" type="radio" value="grid" /> every combination</label>
        <label><input v-model="design" type="radio" value="one_at_a_time" />
          one parameter{{ Object.keys(groups).length ? ' or group' : '' }} at a time</label>
      </div>
      <p class="sw-runs" data-testid="workflow-sweep-runs">
        <template v-if="groupProblem">{{ groupProblem }}</template>
        <template v-else>{{ runs }} run{{ runs === 1 ? '' : 's' }}</template>
      </p>
      <p v-if="why" class="sw-error" data-testid="workflow-sweep-error">{{ why }}</p>
    </template>
    <template #footer>
      <Button label="Cancel" text :disabled="saving" @click="emit('close')" />
      <Button
        :label="editing ? 'Save' : 'Add sweep'"
        :disabled="busy || saving || !(editing || obsData)"
        :title="editing || obsData ? '' : 'Give the study an obs_data first'"
        data-testid="workflow-sweep-save"
        @click="onSave"
      />
    </template>
  </Dialog>
</template>

<style scoped>
input,
select {
  font: inherit;
  padding: 0.2rem 0.4rem;
  border: 1px solid var(--p-content-border-color, #555);
  border-radius: 4px;
  background: transparent;
  color: inherit;
}
input[type='radio'] {
  padding: 0;
}
.sw-hint {
  margin: 0 0 0.4rem;
  opacity: 0.85;
}
.sw-obs {
  display: flex;
  flex-wrap: wrap;
  gap: 0.3rem 0.6rem;
  align-items: center;
  margin-bottom: 0.6rem;
  font-size: 0.9em;
}
.sw-obs.missing {
  color: #e0a040;
}
.sw-row {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  align-items: center;
  margin-bottom: 0.3rem;
}
.sw-name {
  flex: 2 1 13rem;
  min-width: 13rem;
}
.sw-num {
  width: 7.5rem;
}
.sw-pts {
  width: 4rem;
}
.sw-unit {
  font-size: 0.85em;
  opacity: 0.75;
}
.sw-factors {
  flex: 1 1 8rem;
  min-width: 8rem;
}
.sw-group {
  width: 8.5rem;
}
.sw-outputs {
  display: flex;
  flex: 1 1 100%;
  gap: 0.4rem;
  align-items: center;
}
.sw-outputs input {
  flex: 1;
}
.sw-design {
  display: flex;
  gap: 1rem;
  margin-top: 0.5rem;
  font-size: 0.9em;
}
.sw-runs {
  margin: 0.5rem 0 0;
  font-size: 0.9em;
  opacity: 0.8;
}
.sw-error {
  color: #e84a5f;
  font-size: 0.9em;
}
</style>
