<script setup>
/**
 * Set a box of the workflow up without running it (the Workflow view's Configure dialog): an
 * analysis chosen for a model box, or an existing analysis step's settings. It shows what the
 * step takes (the study's obs_data and params_for_id, or an orange box's parameters), the
 * arrows drawn to it, and the analysis's own settings form (the one its left-hand tab uses).
 * Save writes the step, nothing run (the panel's run with workflow_target.configure_only);
 * Run workflow runs it with the rest. Save and run now runs it at once; Open in the tab is
 * the panel's flow instead.
 */
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import Select from 'primevue/select'
import { computed, ref, watch } from 'vue'
import { useLate } from '../lib/late'
import CalibrationSettingsForm from './CalibrationSettingsForm.vue'
import EmulatorSettingsForm from './EmulatorSettingsForm.vue'
import IASettingsForm from './IASettingsForm.vue'
import ReductionSettingsForm from './ReductionSettingsForm.vue'
import SensitivitySettingsForm from './SensitivitySettingsForm.vue'
import UQSettingsForm from './UQSettingsForm.vue'
import ParamSearch from './ParamSearch.vue'
import { matchesSearch } from '../lib/paramSearch'

const props = defineProps({
  // The box being set up, or null: {id, form, mode: 'draft' | 'step', initial}. `form`: one
  // of FORMS, or 'ia' when a model box's Identifiability still chooses which of its two.
  box: { type: Object, default: null },
  // Each form's props (its defaults and what its fields need), by form.
  formProps: { type: Object, default: () => ({}) },
  // What the step takes from the study: {obsData, params} file names (null: none), and
  // `fits` ({from, parameters}) when an orange box chooses its parameters.
  inputs: { type: Object, default: () => ({}) },
  // The arrows drawn into the box: [{key, source}].
  arrows: { type: Array, default: () => [] },
  // async ({form, settings, run, fit}) => '' when done, else why not. `fit`: the keys of the
  // entries a calibration fits, when only some are ticked; else null.
  save: { type: Function, required: true },
  // The study's params_for_id entries a calibration can fit: [{key, label, min, max}].
  fitChoices: { type: Array, default: () => [] },
  busy: { type: Boolean, default: false },
})
// change-input: {role: 'obs_data' | 'params_for_id', file}, a file chosen to take instead;
// edit-input: role, its editor opened on the study's file
const emit = defineEmits(['close', 'open-tab', 'change-input', 'edit-input'])

const FORMS = {
  calibration: CalibrationSettingsForm,
  sensitivity: SensitivitySettingsForm,
  uq: UQSettingsForm,
  emulation: EmulatorSettingsForm,
  identifiability: IASettingsForm,
  reduction: ReductionSettingsForm,
}
const TITLES = {
  calibration: 'Calibration', sensitivity: 'Sensitivity analysis', uq: 'Uncertainty (UQ)',
  emulation: 'Surrogate (emulator)', identifiability: 'Identifiability analysis',
  reduction: 'Parameter reduction',
}
// what each arrow gives the step, in words
const ARROW_WORDS = {
  start_from: 'starts from', result_from: 'is analysed at', fixed_from: 'fixes the values of',
  params_for_id_from: 'fits the parameters chosen in', emulator_from: 'runs on the emulator of',
  priors_from: 'takes a prior from', sensitivity_from: 'reduces the Sobol indices of',
}
const START_CHOICES = [
  { value: 'model', label: 'The model’s values' },
  { value: 'current', label: 'The current slider values' },
  { value: 'best_fit', label: 'The step a start-point arrow comes from' },
]

const form = ref(null)
// the file pickers behind each Change…
const obsPicker = ref(null)
const paramsPicker = ref(null)
function onPicked(role, event) {
  const [file] = event.target.files ?? []
  event.target.value = ''
  if (file) emit('change-input', { role, file })
}
// a model box's Identifiability: which of the tab's two analyses it is
const iaChoice = ref('identifiability')
const start = ref('model')
// the entries a calibration fits: every one, until some are unticked
const ticked = ref([])
const showsTicks = computed(() => formName.value === 'calibration' && !props.inputs.fits
  && props.fitChoices.length > 0)
// the choices the search box shows; a ticked one it hides stays ticked
const fitSearch = ref('')
const shownChoices = computed(() => props.fitChoices.filter((c) => matchesSearch(fitSearch.value, c.label, c.key)))
watch(() => [props.box?.id, props.fitChoices.map((c) => c.key).join('|')], () => {
  fitSearch.value = ''
  ticked.value = props.fitChoices.map((c) => c.key)
}, { immediate: true })
function fmt(v) {
  return typeof v === 'number' ? Number(v.toPrecision(4)).toString() : '—'
}
const why = ref('')
const saving = ref(false)
const showSaving = useLate(saving)

const formName = computed(() => {
  const f = props.box?.form
  return f === 'ia' ? iaChoice.value : f
})
watch(() => props.box?.id, () => {
  why.value = ''
  iaChoice.value = 'identifiability'
  start.value = props.box?.initial?.start_from ?? 'model'
})

const fitsNames = computed(() => (props.inputs.fits?.parameters ?? [])
  .map((p) => String(p).split('/').pop()).join(', '))
const startArrow = computed(() => props.arrows.find((a) => a.key === 'start_from'))
const arrowRows = computed(() => props.arrows.filter((a) => ARROW_WORDS[a.key]))

async function onSave(run) {
  const built = form.value?.buildSettings?.() ?? {}
  const settings = formName.value === 'calibration' ? { ...built, start_from: start.value } : built
  if (showsTicks.value && !ticked.value.length) {
    why.value = 'tick at least one parameter to calibrate'
    return
  }
  const fit = showsTicks.value && ticked.value.length < props.fitChoices.length
    ? [...ticked.value] : null
  saving.value = true
  why.value = await props.save({ form: formName.value, settings, run, fit })
  saving.value = false
  if (!why.value) emit('close')
}
</script>

<template>
  <Dialog
    :visible="!!box"
    :modal="false"
    :header="box ? `Set up ${box.id}: ${TITLES[formName] ?? 'analysis'}` : ''"
    :style="{ width: 'min(760px, 96vw)' }"
    data-testid="workflow-configure"
    @update:visible="(v) => !v && emit('close')"
  >
    <template v-if="box">
      <p class="wc-hint">
        Saved, the step waits in the workflow until <strong>Run workflow</strong> runs it with
        the rest; nothing runs now unless you choose <em>Save and run now</em>.
      </p>

      <div v-if="box.form === 'ia' && box.mode === 'draft'" class="wc-choice"
           data-testid="workflow-configure-ia-choice">
        <label><input v-model="iaChoice" type="radio" value="identifiability" />
          Identifiability analysis</label>
        <label><input v-model="iaChoice" type="radio" value="reduction" />
          Parameter reduction (a Sobol analysis first)</label>
      </div>

      <section class="wc-section" data-testid="workflow-configure-inputs">
        <h4>Takes</h4>
        <div class="wc-row">
          <span>obs_data</span>
          <code v-if="inputs.obsData">{{ inputs.obsData }}</code>
          <em v-else class="wc-missing">none: give it one</em>
          <span class="wc-actions">
            <Button :label="inputs.obsData ? 'Edit' : 'Create'" size="small" text
                    data-testid="workflow-configure-obs-edit" @click="emit('edit-input', 'obs_data')" />
            <Button label="Change…" size="small" text data-testid="workflow-configure-obs"
                    @click="obsPicker?.click()" />
          </span>
          <input ref="obsPicker" type="file" accept=".json" hidden
                 data-testid="workflow-configure-obs-file" @change="onPicked('obs_data', $event)" />
        </div>
        <div class="wc-row">
          <span>params_for_id</span>
          <template v-if="inputs.fits">
            <span data-testid="workflow-configure-fits"><template
              v-if="inputs.fits.parameters?.length">only <code>{{ fitsNames }}</code>, </template>chosen in <strong>{{ inputs.fits.from }}</strong></span>
          </template>
          <template v-else>
            <code v-if="inputs.params">{{ inputs.params }}</code>
            <em v-else class="wc-missing">no params_for_id: give it one</em>
            <span class="wc-actions">
              <Button :label="inputs.params ? 'Edit' : 'Create'" size="small" text
                      data-testid="workflow-configure-params-edit"
                      @click="emit('edit-input', 'params_for_id')" />
              <Button label="Change…" size="small" text data-testid="workflow-configure-params"
                      @click="paramsPicker?.click()" />
            </span>
            <input ref="paramsPicker" type="file" accept=".json,.csv" hidden
                   data-testid="workflow-configure-params-file"
                   @change="onPicked('params_for_id', $event)" />
          </template>
        </div>
        <p v-if="inputs.paramsEdited" class="wc-missing" data-testid="workflow-configure-params-edited">
          The params_for_id has changed since this step was set up: Save gives {{ box.id }} the
          new one.
        </p>
        <p v-if="inputs.sharedWith?.length" class="wc-note" data-testid="workflow-configure-params-shared">
          {{ inputs.sharedWith.join(', ') }} {{ inputs.sharedWith.length === 1 ? 'uses' : 'use' }}
          the same params_for_id: set {{ inputs.sharedWith.length === 1 ? 'it' : 'them' }} up again
          to give {{ inputs.sharedWith.length === 1 ? 'it' : 'them' }} a change too.
        </p>
        <div v-if="showsTicks" class="wc-fits" data-testid="workflow-configure-ticks">
          <span>calibrates</span>
          <div class="wc-tick-list">
            <ParamSearch v-if="fitChoices.length > 1" v-model="fitSearch" testid="workflow-configure-ticks-search" />
            <label v-for="c in shownChoices" :key="c.key" class="wc-tick">
              <input v-model="ticked" type="checkbox" :value="c.key"
                     :data-testid="`workflow-configure-tick-${c.key}`" />
              <code>{{ c.label }}</code>
              <span class="wc-bounds">{{ fmt(c.min) }} … {{ fmt(c.max) }}</span>
            </label>
          </div>
        </div>
        <div v-for="a in arrowRows" :key="`${a.key}:${a.source}`" class="wc-row"
             :data-testid="`workflow-configure-arrow-${a.key}`">
          <span>arrow</span>
          <span>{{ ARROW_WORDS[a.key] }} <strong>{{ a.source }}</strong></span>
        </div>
        <p v-if="!arrowRows.length" class="wc-note">
          No arrows drawn to it. Draw one in the workflow to start from, or be analysed at,
          another step's result.
        </p>
      </section>

      <section v-if="formName === 'calibration'" class="wc-section">
        <h4>Starts from</h4>
        <Select v-model="start" :options="START_CHOICES" option-label="label" option-value="value"
                data-testid="workflow-configure-start" />
        <p v-if="start === 'best_fit' && !startArrow" class="wc-missing">
          Draw a start-point arrow into {{ box.id }} from the calibration it continues.
        </p>
      </section>

      <section class="wc-section">
        <h4>Settings</h4>
        <component
          :is="FORMS[formName]"
          v-if="FORMS[formName]"
          :key="`${box.id}:${formName}`"
          ref="form"
          v-bind="formProps[formName] ?? {}"
          for-step
          :initial="box.initial ?? null"
        />
      </section>
      <p v-if="why" class="wc-why" data-testid="workflow-configure-why">{{ why }}</p>
    </template>
    <template #footer>
      <Button :label="`Open in the ${box?.tab ?? 'analysis'} tab`" text
              data-testid="workflow-configure-open-tab" @click="emit('open-tab')" />
      <span class="wc-gap" />
      <Button label="Cancel" text @click="emit('close')" />
      <Button label="Save" icon="pi pi-check" outlined data-testid="workflow-configure-save"
              :disabled="saving || busy" :loading="showSaving" @click="onSave(false)" />
      <Button label="Save and run now" icon="pi pi-play" data-testid="workflow-configure-run"
              :disabled="saving || busy" :loading="showSaving" @click="onSave(true)" />
    </template>
  </Dialog>
</template>

<style scoped>
.wc-hint { margin: 0 0 0.6rem; opacity: 0.8; font-size: 0.9em; }
.wc-choice { display: flex; gap: 1.2rem; margin-bottom: 0.6rem; }
.wc-section { margin: 0.4rem 0 0.8rem; }
.wc-section h4 { margin: 0 0 0.3rem; font-size: 0.85em; text-transform: uppercase; opacity: 0.7; }
.wc-row { display: flex; gap: 0.6rem; align-items: baseline; flex-wrap: wrap; }
.wc-row > span:first-child { min-width: 6.5rem; opacity: 0.75; }
.wc-missing { color: #d29922; }
/* a row's Edit and Change…, at its right end */
.wc-actions { margin-left: auto; display: inline-flex; gap: 0.2rem; }
.wc-fits { display: flex; gap: 0.6rem; align-items: baseline; margin-top: 0.2rem; }
.wc-fits > span:first-child { min-width: 6.5rem; opacity: 0.75; }
.wc-tick-list { display: flex; flex-direction: column; gap: 0.15rem; }
.wc-tick { display: flex; gap: 0.4rem; align-items: baseline; }
.wc-bounds { opacity: 0.65; font-size: 0.85em; }
.wc-note { margin: 0.2rem 0 0; opacity: 0.7; font-size: 0.85em; }
.wc-why { color: #c8372d; margin: 0.4rem 0 0; }
.wc-gap { flex: 1; }
</style>
