<script setup>
/**
 * The form of a model box's Choose parameters: the entries of the study's params_for_id (the
 * candidates, named as circulatory_autogen labels them) with their bounds, a tick for each
 * one to keep, and why. Saving makes the box CA's reduction chosen by hand (an orange box,
 * POST /api/workflow/choose_parameters), which a calibration takes with params_for_id_from.
 */
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import { computed, ref, watch } from 'vue'
import { useLate } from '../lib/late'
import ParamSearch from './ParamSearch.vue'
import { matchesSearch } from '../lib/paramSearch'

const props = defineProps({
  // The model box being set up, or null.
  draft: { type: String, default: null },
  // The reduction its Edit settings opened this on ({id, settings}), or null (#517): the form
  // starts from what it keeps and why, from its own params_for_id, and saving rewrites it.
  step: { type: Object, default: null },
  // async (stepId) => {params_for_id, candidates: [{name, min, max}]}, or throws why not.
  load: { type: Function, required: true },
  // async ({draft, stepId, parameters, reason, calibrate}) => '' when done, else why not;
  // calibrate: a calibration of the step is made next (Save and calibrate).
  save: { type: Function, required: true },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['close'])

const candidates = ref([])
const file = ref('')
const kept = ref([])
const reason = ref('')
const why = ref('')
const saving = ref(false)
const showSaving = useLate(saving)
const search = ref('')
// the candidates the search box shows; a ticked one hidden by it stays ticked
const shown = computed(() => candidates.value.filter((c) => matchesSearch(search.value, c.name)))

// the box or step the form is on
const on = computed(() => props.draft ?? props.step?.id ?? null)

watch(on, async (id) => {
  const options = props.step?.settings?.param_reduction_options ?? {}
  candidates.value = []
  kept.value = props.draft ? [] : [...(options.parameters ?? [])]
  reason.value = props.draft ? '' : (options.reason ?? '')
  why.value = ''
  search.value = ''
  if (!id) return
  try {
    const got = await props.load(props.draft ? null : props.step?.id)
    candidates.value = got?.candidates ?? []
    file.value = got?.params_for_id ?? ''
  } catch (err) {
    why.value = err?.response?.data?.detail ?? err?.message ?? String(err)
  }
}, { immediate: true })

const ready = computed(() => kept.value.length > 0 && reason.value.trim() !== '')

function fmt(v) {
  return typeof v === 'number' ? Number(v.toPrecision(4)).toString() : '—'
}

async function onSave(calibrate = false) {
  saving.value = true
  why.value = await props.save({ draft: props.draft, stepId: props.draft ? null : props.step?.id,
    parameters: [...kept.value], reason: reason.value.trim(), calibrate })
  saving.value = false
  if (!why.value) emit('close')
}
</script>

<template>
  <Dialog
    :visible="!!on"
    modal
    :header="on ? `Parameters to calibrate: ${on}` : ''"
    :style="{ width: 'min(640px, 95vw)' }"
    data-testid="workflow-choose-params-form"
    @update:visible="(v) => !v && emit('close')"
  >
    <template v-if="on">
      <p class="cp-hint">
        Tick the parameters a calibration should fit<template v-if="file">, from
        <code>{{ file }}</code></template>. A calibration that takes this box fits only these, in
        their bounds: <em>and calibrate</em> places one, ready to run. This chooses <em>which</em> parameters are
        calibrated; to fix a value instead, use New step → Set values by hand, or the value's
        origin box.
      </p>
      <ParamSearch v-model="search" testid="workflow-choose-params-search" />
      <div class="cp-list" data-testid="workflow-choose-params-list">
        <label v-for="c in shown" :key="c.name" class="cp-row">
          <input v-model="kept" type="checkbox" :value="c.name" :data-testid="`workflow-choose-param-${c.name}`" />
          <code>{{ c.name }}</code>
          <span class="cp-bounds">{{ fmt(c.min) }} … {{ fmt(c.max) }}</span>
        </label>
      </div>
      <label class="cp-reason">
        Why these parameters
        <textarea v-model="reason" rows="2" data-testid="workflow-choose-params-reason"
                  placeholder="e.g. the data constrain only these; the rest are measured" />
      </label>
      <p v-if="why" class="cp-why" data-testid="workflow-choose-params-why">{{ why }}</p>
    </template>
    <template #footer>
      <Button label="Cancel" text @click="emit('close')" />
      <Button :label="draft ? 'Make the step' : 'Save'" icon="pi pi-check" outlined
              data-testid="workflow-choose-params-save"
              :disabled="!ready || saving || busy" :loading="showSaving" @click="onSave()" />
      <Button :label="draft ? 'Make the step and calibrate' : 'Save and calibrate'"
              icon="pi pi-arrow-right" data-testid="workflow-choose-params-calibrate"
              title="Then a calibration box right of it, fitting only these, opened in the Calibration tab"
              :disabled="!ready || saving || busy" :loading="showSaving" @click="onSave(true)" />
    </template>
  </Dialog>
</template>

<style scoped>
.cp-hint { margin: 0 0 0.5rem; }
.cp-list { display: flex; flex-direction: column; gap: 0.25rem; max-height: 50vh; overflow: auto; }
.cp-row { display: flex; gap: 0.5rem; align-items: baseline; }
.cp-bounds { opacity: 0.7; font-size: 0.85em; }
.cp-reason { display: flex; flex-direction: column; gap: 0.25rem; margin-top: 0.6rem; }
.cp-reason textarea { font: inherit; }
.cp-why { color: #c8372d; margin: 0.6rem 0 0; }
</style>
