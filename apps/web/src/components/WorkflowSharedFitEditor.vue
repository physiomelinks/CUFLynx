<script setup>
/**
 * A shared fit step (CA's `kind: shared_fit`), in its step's detail: what it does, its parts,
 * the values it fits as one (its `tie`) and its optimiser. The ties and the optimiser are
 * saved into the step (POST /api/workflow/shared_fit), checked by CA; its parts are written in
 * the workflow file.
 */
import { computed, ref, watch } from 'vue'
import { useLate } from '../lib/late'
import Button from 'primevue/button'

const props = defineProps({
  // The shared fit step as the workflow file has it.
  step: { type: Object, required: true },
  // CA's plan of the workflow's steps, for the values the step's parts fit.
  planSteps: { type: Array, default: () => [] },
  // CA's calibration methods (as the Calibration panel is given them).
  methods: { type: Array, default: () => [] },
  // async ({stepId, tie, paramIdMethod, optimiserOptions}) => '' when done, else why not.
  save: { type: Function, default: null },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['saved'])

const parts = computed(() => (props.step.parts ?? []).map((p) => p.id))

/**
 * The target names the step's parts fit, the names a tie gives them (CA's plan).
 *
 * @returns {string[]} Each name once.
 */
const candidates = computed(() => {
  const plan = props.planSteps.find((s) => s.id === props.step.id)
  return [...new Set((plan?.calibrates ?? [])
    .map((c) => c.target_parameterisation_name || c.target_model_name).filter(Boolean))]
})

// non-gradient methods: a shared fit step fits by optimisation only
const methodOptions = computed(() => props.methods
  .map((m) => (typeof m === 'string' ? { value: m, gradient_based: false } : m))
  .filter((m) => !m.gradient_based).map((m) => m.value))

const ties = ref([])
const method = ref('')
const calls = ref(null)
const patience = ref(null)
const why = ref('')
const saving = ref(false)
const showSaving = useLate(saving)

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
 * The names a group may still take: every part's, less those in any group.
 *
 * @returns {string[]} The free names.
 */
const free = computed(() => {
  const used = new Set(ties.value.flat())
  return candidates.value.filter((n) => !used.has(n))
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
  <section class="je" data-testid="workflow-shared-fit">
    <p class="je-about" data-testid="workflow-shared-fit-about">
      Fits <b>{{ parts.join(', ') || 'no parts' }}</b> in one fit: each part runs its own model,
      obs_data and params_for_id, and one optimiser minimises one cost, the mean over all their
      observables, starting from their params_for_id. The parts are not fitted on their own first.
      A value two parts both fit is one value; each shared constant below makes the values it
      names one value too. Its values reach later steps and the target as a calibration's do.
    </p>

    <h3>Shared constants</h3>
    <p v-if="!ties.length" class="je-hint" data-testid="workflow-shared-fit-none">
      None: only the values two parts both fit are shared.
    </p>
    <div v-for="(group, i) in ties" :key="i" class="je-tie" :data-testid="`workflow-shared-fit-tie-${i}`">
      <template v-for="(name, j) in group" :key="name">
        <span v-if="j" class="je-eq">=</span>
        <span class="je-chip" :class="{ unknown: !candidates.includes(name) }"
              :title="candidates.includes(name) ? '' : 'none of the parts fits this'">
          <code>{{ name }}</code>
          <button type="button" class="je-x" :aria-label="`Take ${name} out`"
                  :data-testid="`workflow-shared-fit-remove-${i}-${j}`" @click="removeName(i, name)">×</button>
        </span>
      </template>
      <select v-if="free.length" class="je-add" :aria-label="`Add a value to constant ${i + 1}`"
              :data-testid="`workflow-shared-fit-add-${i}`" @change="addName(i, $event)">
        <option value="">{{ group.length ? '= …' : 'choose a value…' }}</option>
        <option v-for="n in free" :key="n" :value="n">{{ n }}</option>
      </select>
    </div>
    <Button label="Add a shared constant" icon="pi pi-plus" size="small" text
            :disabled="!free.length" data-testid="workflow-shared-fit-new" @click="ties.push([])" />

    <h3>Optimiser</h3>
    <div class="je-opts">
      <label>Method
        <select v-model="method" data-testid="workflow-shared-fit-method">
          <option value="">CA's default</option>
          <option v-for="m in methodOptions" :key="m" :value="m">{{ m }}</option>
          <option v-if="method && !methodOptions.includes(method)" :value="method">{{ method }}</option>
        </select>
      </label>
      <label>Calls
        <input v-model.number="calls" type="number" min="1" data-testid="workflow-shared-fit-calls" />
      </label>
      <label>Patience
        <input v-model.number="patience" type="number" min="1" data-testid="workflow-shared-fit-patience" />
      </label>
    </div>

    <p v-if="short" class="je-hint">A shared constant names two or more values.</p>
    <p v-if="why" class="je-why" data-testid="workflow-shared-fit-why">{{ why }}</p>
    <div class="je-actions">
      <Button label="Save" size="small" :disabled="!save || !changed || short || saving || busy"
              :loading="showSaving" data-testid="workflow-shared-fit-save" @click="onSave" />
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
