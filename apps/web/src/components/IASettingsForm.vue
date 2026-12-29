<script setup>
/**
 * An identifiability analysis's settings (CA's ANALYSIS_OPTIONS['identifiability_analysis']):
 * a Laplace approximation or a profile likelihood about a best fit, run through the UQ
 * runner's laplace method, and whether a fresh calibration is run first. The Identifiability
 * tab runs what it builds; the Workflow view's Configure dialog saves it as a step. Emits
 * `change` with the settings (buildSettings) whenever they change.
 */
import { computed, reactive, ref, watch } from 'vue'
import Checkbox from 'primevue/checkbox'
import InputNumber from 'primevue/inputnumber'
import SciNumberInput from './SciNumberInput.vue'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import SettingsSections from './SettingsSections.vue'
import { differs } from '../lib/advancedSettings'
import { collect, labelledChoices, optionLabel, renderable, seed } from '../lib/optionForms'

const props = defineProps({
  // GET /api/identifiability/defaults: { param_reduction: {options}, ia_options }
  defaults: { type: Object, default: () => ({}) },
  // The settings of a workflow step rather than of a run (no field differs today: the
  // analysis has no cores).
  forStep: { type: Boolean, default: false },
  // Settings to start from (applySettings), applied before the form first renders.
  initial: { type: Object, default: null },
})
const emit = defineEmits(['change'])

const iaDescriptors = computed(() => (props.defaults.ia_options ?? []).filter(renderable))
const iaValues = reactive({})
watch(iaDescriptors, (d) => seed(iaValues, d), { immediate: true })

// When each IA option is read, as {option: [values]}. A descriptor's own `when`
// or `methods` wins; CA's ia_options state these only in their descriptions, so
// this table restates them for the options CA marks with neither.
const IA_APPLIES = {
  gradient_source: { method: ['Laplace'] },
  sub_method: { method: ['Laplace'], gradient_source: ['FD'] },
  num_points: { method: ['profile_likelihood'] },
  range_factor: { method: ['profile_likelihood'] },
  optimiser_options: { method: ['profile_likelihood'] },
}
function applies(o, values) {
  const when = o.when ?? (o.methods ? { method: o.methods } : IA_APPLIES[o.name])
  if (!when) return true
  return Object.entries(when).every(
    ([key, allowed]) => values[key] == null || allowed.includes(values[key]),
  )
}
/** The IA options the current choices read: shown, and the only ones sent. */
const iaShown = computed(() => iaDescriptors.value.filter((o) => applies(o, iaValues)))
const runCalibrationFirst = ref(false)

/** What the tab's Run sends: the UQ runner's method that runs CA's IdentifiabilityAnalysis. */
function buildSettings() {
  return {
    method: 'laplace',
    run_calibration_first: runCalibrationFirst.value,
    ia_options: collect(iaValues, iaShown.value),
  }
}

/** Fill the form from a workflow step's settings (lib/workflowTarget panelSettings). */
function applySettings(values) {
  Object.assign(iaValues, values?.ia_options ?? {})
  if (typeof values?.run_calibration_first === 'boolean') {
    runCalibrationFirst.value = values.run_calibration_first
  }
}

watch([iaValues, runCalibrationFirst], () => emit('change', buildSettings()), { deep: true })
if (props.initial) applySettings(props.initial)

defineExpose({ applySettings, buildSettings, settings: iaValues })
</script>

<template>
  <!-- Standard, then Advanced (lib/advancedSettings.json, "identifiability"). -->
  <SettingsSections tab="identifiability" :items="iaShown" :changed="(o) => differs(iaValues[o.name], o.default)">
    <template #default="{ item: opt }">
        <label v-if="opt.type === 'bool'" class="field checkbox">
          <Checkbox v-model="iaValues[opt.name]" :binary="true"
                    :input-id="'ia-opt-' + opt.name" :data-testid="'ia-opt-' + opt.name" />
          <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
        </label>
        <label v-else-if="opt.type === 'enum'" class="field">
          <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
          <Select v-model="iaValues[opt.name]" :options="labelledChoices(opt)"
                  option-label="label" option-value="value" size="small"
                  :data-testid="'ia-opt-' + opt.name" />
        </label>
        <label v-else-if="opt.type === 'str'" class="field">
          <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
          <InputText v-model="iaValues[opt.name]" size="small"
                     :data-testid="'ia-opt-' + opt.name" />
        </label>
        <label v-else class="field">
          <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
          <!-- floats in scientific notation: a cost convergence of 1e-12 must not show as 0.0 -->
          <SciNumberInput
            v-if="opt.type === 'float'"
            v-model="iaValues[opt.name]"
            class="p-inputtext p-component p-inputtext-sm"
            :data-testid="'ia-opt-' + opt.name"
          />
          <InputNumber
            v-else
            v-model="iaValues[opt.name]"
            size="small"
            :data-testid="'ia-opt-' + opt.name"
          />
        </label>
    </template>
  </SettingsSections>
  <label class="field checkbox">
    <Checkbox v-model="runCalibrationFirst" :binary="true" input-id="ia-fresh-calib" />
    <span title="Otherwise the analysis is about the latest completed calibration's best fit">
      Run a fresh calibration first
    </span>
  </label>
  <slot :build-settings="buildSettings" :cores-invalid="false" />
</template>

<style scoped>
.field {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  font-size: 0.8rem;
}
.field.checkbox {
  justify-content: flex-start;
}
</style>
