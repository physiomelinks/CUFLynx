<script setup>
/**
 * A parameter reduction's settings (CA's ANALYSIS_OPTIONS['param_reduction']): the Sobol run
 * it reduces (an existing one, or one run first), the method and the options that method
 * reads. The Identifiability tab runs what it builds; the Workflow view's Configure dialog
 * saves it as a step. Emits `change` with the settings (buildSettings) whenever they change.
 */
import { computed, reactive, ref, watch } from 'vue'
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import InputNumber from 'primevue/inputnumber'
import SciNumberInput from './SciNumberInput.vue'
import InputText from 'primevue/inputtext'
import RadioButton from 'primevue/radiobutton'
import Select from 'primevue/select'
import SettingsSections from './SettingsSections.vue'
import { differs } from '../lib/advancedSettings'
import { collect, optionLabel, renderable, seed } from '../lib/optionForms'

const props = defineProps({
  // GET /api/identifiability/defaults: { param_reduction: {options}, ia_options }
  defaults: { type: Object, default: () => ({}) },
  sobolRuns: { type: Array, default: () => [] },
  // The settings of a workflow step rather than of a run (no field differs today: the
  // reduction has no cores).
  forStep: { type: Boolean, default: false },
  // Settings to start from (applySettings), applied before the form first renders.
  initial: { type: Object, default: null },
})
const emit = defineEmits(['change', 'refresh-runs'])

const reductionDescriptors = computed(() => props.defaults.param_reduction?.options ?? [])
const methodDescriptor = computed(() =>
  reductionDescriptors.value.find((o) => o.name === 'method'),
)
// CA's reduction methods, but "manual" (CA #686): parameters chosen by hand are picked in
// the Workflow view (a model box's Choose parameters, from the study's params_for_id), and
// this form has no field for its list of names.
const reductionMethods = computed(() =>
  (methodDescriptor.value?.choices ?? []).filter((m) => m !== 'manual'),
)
const reductionValues = reactive({})
watch(reductionDescriptors, (d) => seed(reductionValues, d), { immediate: true })

const source = ref('existing') // 'existing' | 'sobol_first'
const SOBOL_RUN_OPTION = 'sensitivity_dir'
// Not form fields: the Sobol run is chosen with its own picker (a run of this study, not a
// typed path), and the reduction's output_dir is left to CA, which writes it under that
// Sobol run, inside the working dir: a path box here could send it anywhere.
const NOT_FIELDS = [SOBOL_RUN_OPTION, 'output_dir']

/** The options the chosen method reads, plus the ones every method reads. */
const reductionOptions = computed(() =>
  reductionDescriptors.value
    .filter((o) => o !== methodDescriptor.value && renderable(o))
    .filter((o) => !o.methods || o.methods.includes(reductionValues.method))
    .filter((o) => !NOT_FIELDS.includes(o.name)),
)

// The runs found, and the chosen one when it is not among them: the Sobol step a workflow
// step takes from, before it has run.
const sobolRunChoices = computed(() => {
  const choices = props.sobolRuns.map((r) => ({
    value: r.dir,
    label: `${r.dir} (n=${r.num_samples ?? '?'}${r.has_samples ? '' : ', indices only'})`,
  }))
  const chosen = reductionValues[SOBOL_RUN_OPTION]
  if (chosen && !choices.some((c) => c.value === chosen)) {
    choices.unshift({ value: chosen, label: `${chosen} (no results yet)` })
  }
  return choices
})

/** Whether it says enough to run: a Sobol run to reduce, or one run first. */
const ready = computed(
  () => reductionDescriptors.value.length > 0
    && (source.value === 'sobol_first' || !!reductionValues[SOBOL_RUN_OPTION]),
)

/** {source, param_reduction_options}: what the tab's Reduce sends. */
function buildSettings() {
  const options = {
    ...(methodDescriptor.value ? { method: reductionValues.method } : {}),
    ...collect(reductionValues, reductionOptions.value),
    // the run picked (run-first reads the Sobol run it has just made)
    ...(source.value === 'existing' && reductionValues[SOBOL_RUN_OPTION]
      ? { [SOBOL_RUN_OPTION]: reductionValues[SOBOL_RUN_OPTION] } : {}),
  }
  return { source: source.value, param_reduction_options: options }
}

/** Fill the form from a workflow step's settings (lib/workflowTarget panelSettings). */
function applySettings(values) {
  Object.assign(reductionValues, values?.param_reduction_options ?? {})
  // a reduction step reduces its Sobol step's run, which the picker then shows
  if (values?.param_reduction_options?.[SOBOL_RUN_OPTION]) source.value = 'existing'
  if (values?.source) source.value = values.source
}

watch([reductionValues, source], () => emit('change', buildSettings()), { deep: true })
if (props.initial) applySettings(props.initial)

defineExpose({ applySettings, buildSettings, ready, settings: reductionValues })
</script>

<template>
  <div class="field checkbox">
    <RadioButton v-model="source" value="existing" input-id="pr-source-existing"
                 data-testid="pr-source-existing" />
    <label for="pr-source-existing">Reduce an existing Sobol run</label>
  </div>
  <div class="field checkbox">
    <RadioButton v-model="source" value="sobol_first" input-id="pr-source-sobol"
                 data-testid="pr-source-sobol" />
    <label for="pr-source-sobol"
           title="Runs a Sobol analysis with the Sensitivity tab's settings, then reduces it">
      Run a Sobol analysis first
    </label>
  </div>
  <label v-if="source === 'existing'" class="field">
    <span>Sobol run</span>
    <span class="field-input">
      <Select
        v-model="reductionValues[SOBOL_RUN_OPTION]"
        :options="sobolRunChoices"
        option-label="label"
        option-value="value"
        placeholder="choose a run"
        size="small"
        data-testid="pr-sobol-run"
      />
      <Button icon="pi pi-refresh" size="small" text title="Look for Sobol runs again"
              data-testid="pr-refresh-runs" @click="emit('refresh-runs')" />
    </span>
  </label>
  <label v-if="methodDescriptor" class="field">
    <span :title="methodDescriptor.description">Method</span>
    <Select
      v-model="reductionValues.method"
      :options="reductionMethods"
      size="small"
      data-testid="pr-opt-method"
    />
  </label>
  <!-- Standard, then Advanced (lib/advancedSettings.json, "reduction"). -->
  <SettingsSections tab="reduction" :items="reductionOptions" :changed="(o) => differs(reductionValues[o.name], o.default)">
    <template #default="{ item: opt }">
        <label v-if="opt.type === 'bool'" class="field checkbox">
          <Checkbox v-model="reductionValues[opt.name]" :binary="true"
                    :input-id="'pr-opt-' + opt.name" :data-testid="'pr-opt-' + opt.name" />
          <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
        </label>
        <label v-else-if="opt.type === 'enum'" class="field">
          <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
          <Select v-model="reductionValues[opt.name]" :options="opt.choices ?? []" size="small"
                  :data-testid="'pr-opt-' + opt.name" />
        </label>
        <label v-else-if="opt.type === 'str'" class="field">
          <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
          <InputText v-model="reductionValues[opt.name]" size="small"
                     :data-testid="'pr-opt-' + opt.name" />
        </label>
        <label v-else class="field">
          <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
          <!-- floats in scientific notation: a cost convergence of 1e-12 must not show as 0.0 -->
          <SciNumberInput
            v-if="opt.type === 'float'"
            v-model="reductionValues[opt.name]"
            class="p-inputtext p-component p-inputtext-sm"
            :data-testid="'pr-opt-' + opt.name"
          />
          <InputNumber
            v-else
            v-model="reductionValues[opt.name]"
            size="small"
            :data-testid="'pr-opt-' + opt.name"
          />
        </label>
    </template>
  </SettingsSections>
  <slot :build-settings="buildSettings" :ready="ready" :cores-invalid="false" />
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
.field-input {
  display: flex;
  align-items: center;
  gap: 0.25rem;
  min-width: 0;
}
</style>
