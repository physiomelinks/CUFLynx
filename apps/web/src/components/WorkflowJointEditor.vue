<script setup>
/**
 * A joint step (CA's `kind: joint`), in its step's detail: what it does, the calibrations it
 * refits (its arrows), the values it fits as one (its `tie`) and its optimiser. The ties and
 * the optimiser are saved into the step (POST /api/workflow/joint), checked by CA; the parts
 * change by drawing or removing an arrow into its box.
 */
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'

const props = defineProps({
  // The joint step as the workflow file has it.
  step: { type: Object, required: true },
  // CA's plan of the workflow's steps, for the values each part fits.
  planSteps: { type: Array, default: () => [] },
  // CA's calibration methods (as the Calibration panel is given them).
  methods: { type: Array, default: () => [] },
  // async ({stepId, tie, paramIdMethod, optimiserOptions}) => '' when done, else why not.
  save: { type: Function, default: null },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['saved'])

const parts = computed(() => props.step.joint_from ?? [])

/**
 * The target names each part fits, the names a tie gives them.
 *
 * @returns {{part: string, names: string[]}[]} One entry per part, in its order.
 */
const candidates = computed(() => parts.value.map((part) => {
  const plan = props.planSteps.find((s) => s.id === part)
  const names = (plan?.calibrates ?? [])
    .map((c) => c.target_parameterisation_name || c.target_model_name).filter(Boolean)
  return { part, names: [...new Set(names)] }
}))

// non-gradient methods: a joint step fits by optimisation only
const methodOptions = computed(() => props.methods
  .map((m) => (typeof m === 'string' ? { value: m, gradient_based: false } : m))
  .filter((m) => !m.gradient_based).map((m) => m.value))

const ties = ref([])
const method = ref('')
const calls = ref(null)
const patience = ref(null)
const why = ref('')
const saving = ref(false)

/** Start the form again from the step as the file has it. */
function reset() {
  ties.value = (props.step.tie ?? []).map((g) => [...g])
  const s = props.step.settings ?? {}
  method.value = s.param_id_method ?? ''
  calls.value = s.optimiser_options?.num_calls_to_function ?? null
  patience.value = s.optimiser_options?.max_patience ?? null
  why.value = ''
}
watch(() => props.step, reset, { immediate: true })

/**
 * Where a target name comes from, for its chip's tooltip.
 *
 * @param {string} name - A target name ("vessel/param").
 * @returns {string} The parts that fit it, or that none does.
 */
function fittedBy(name) {
  const by = candidates.value.filter((c) => c.names.includes(name)).map((c) => c.part)
  return by.length ? `fitted by ${by.join(', ')}` : 'no calibration refitted here fits this'
}

/**
 * The names a group may still take: every part's, less those in any group.
 *
 * @returns {{part: string, names: string[]}[]} The free names, by part.
 */
const free = computed(() => {
  const used = new Set(ties.value.flat())
  return candidates.value.map((c) => ({ part: c.part, names: c.names.filter((n) => !used.has(n)) }))
    .filter((c) => c.names.length)
})

/**
 * Put a name in a group.
 *
 * @param {number} i - The group's index.
 * @param {Event} event - The select's change.
 */
function addName(i, event) {
  const name = event.target.value
  event.target.value = ''
  if (name) ties.value[i].push(name)
}

/**
 * Take a name out of a group; a group left empty goes.
 *
 * @param {number} i - The group's index.
 * @param {string} name - The name.
 */
function removeName(i, name) {
  ties.value[i] = ties.value[i].filter((n) => n !== name)
  if (!ties.value[i].length) ties.value.splice(i, 1)
}

const changed = computed(() => {
  const s = props.step.settings ?? {}
  return JSON.stringify(ties.value) !== JSON.stringify(props.step.tie ?? [])
    || method.value !== (s.param_id_method ?? '')
    || calls.value !== (s.optimiser_options?.num_calls_to_function ?? null)
    || patience.value !== (s.optimiser_options?.max_patience ?? null)
})
const short = computed(() => ties.value.some((g) => g.length < 2))

/** Save the ties and the optimiser into the step. */
async function onSave() {
  if (!props.save) return
  saving.value = true
  why.value = await props.save({
    stepId: props.step.id,
    tie: ties.value.filter((g) => g.length),
    paramIdMethod: method.value || null,
    optimiserOptions: { num_calls_to_function: calls.value || null, max_patience: patience.value || null },
  })
  saving.value = false
  if (!why.value) emit('saved')
}
</script>

<template>
  <section class="je" data-testid="workflow-joint">
    <p class="je-about" data-testid="workflow-joint-about">
      Refits <b>{{ parts.join(', ') || 'nothing yet' }}</b> together: each on its own model,
      obs_data and params_for_id, with one cost, the mean over all their observables. It starts
      from their best fits, and its values replace theirs in later steps and in the target.
      Each shared constant below is fitted as one value wherever it appears.
      Draw an arrow into this box (<i>refitted</i>) to add a calibration; remove the arrow to
      take it out.
    </p>

    <h3>Shared constants</h3>
    <p v-if="!ties.length" class="je-hint" data-testid="workflow-joint-none">
      None: each calibration keeps its own values, fitted with the others' observables.
    </p>
    <div v-for="(group, i) in ties" :key="i" class="je-tie" :data-testid="`workflow-joint-tie-${i}`">
      <template v-for="(name, j) in group" :key="name">
        <span v-if="j" class="je-eq">=</span>
        <span class="je-chip" :class="{ unknown: !candidates.some((c) => c.names.includes(name)) }"
              :title="fittedBy(name)">
          <code>{{ name }}</code>
          <button type="button" class="je-x" :aria-label="`Take ${name} out`"
                  :data-testid="`workflow-joint-remove-${i}-${j}`" @click="removeName(i, name)">×</button>
        </span>
      </template>
      <select v-if="free.length" class="je-add" :aria-label="`Add a value to constant ${i + 1}`"
              :data-testid="`workflow-joint-add-${i}`" @change="addName(i, $event)">
        <option value="">{{ group.length ? '= …' : 'choose a value…' }}</option>
        <optgroup v-for="c in free" :key="c.part" :label="c.part">
          <option v-for="n in c.names" :key="n" :value="n">{{ n }}</option>
        </optgroup>
      </select>
    </div>
    <Button label="Add a shared constant" icon="pi pi-plus" size="small" text
            :disabled="!free.length" data-testid="workflow-joint-new" @click="ties.push([])" />

    <h3>Optimiser</h3>
    <div class="je-opts">
      <label>Method
        <select v-model="method" data-testid="workflow-joint-method">
          <option value="">CA's default</option>
          <option v-for="m in methodOptions" :key="m" :value="m">{{ m }}</option>
          <option v-if="method && !methodOptions.includes(method)" :value="method">{{ method }}</option>
        </select>
      </label>
      <label>Calls
        <input v-model.number="calls" type="number" min="1" data-testid="workflow-joint-calls" />
      </label>
      <label>Patience
        <input v-model.number="patience" type="number" min="1" data-testid="workflow-joint-patience" />
      </label>
    </div>

    <p v-if="short" class="je-hint">A shared constant names two or more values.</p>
    <p v-if="why" class="je-why" data-testid="workflow-joint-why">{{ why }}</p>
    <div class="je-actions">
      <Button label="Save" size="small" :disabled="!save || !changed || short || saving || busy"
              :loading="saving" data-testid="workflow-joint-save" @click="onSave" />
      <Button label="Undo changes" size="small" text :disabled="!changed" @click="reset" />
    </div>
  </section>
</template>

<style scoped>
.je h3 { margin: 0.8rem 0 0.4rem; font-size: 0.95rem; }
.je-about { margin: 0; line-height: 1.45; }
.je-hint { color: var(--p-text-muted-color, #666); font-size: 0.9rem; margin: 0.2rem 0; }
.je-tie { display: flex; flex-wrap: wrap; align-items: center; gap: 0.3rem; margin-bottom: 0.35rem; }
.je-eq { color: var(--p-text-muted-color, #666); }
.je-chip { display: inline-flex; align-items: center; gap: 0.2rem; padding: 0.1rem 0.4rem;
  border-radius: 999px; background: var(--p-content-hover-background, #f1f3f5); }
.je-chip.unknown { outline: 1px solid #c8372d; }
.je-x { border: 0; background: none; cursor: pointer; padding: 0 0.1rem; line-height: 1; }
.je-add { font-size: 0.85rem; }
.je-opts { display: flex; flex-wrap: wrap; gap: 0.8rem; }
.je-opts label { display: flex; flex-direction: column; gap: 0.2rem; font-size: 0.85rem; }
.je-opts input { width: 7rem; }
.je-why { color: #c8372d; margin: 0.4rem 0 0; white-space: pre-wrap; }
.je-actions { display: flex; gap: 0.4rem; margin-top: 0.5rem; }
</style>
