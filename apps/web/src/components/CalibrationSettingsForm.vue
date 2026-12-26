<script setup>
/**
 * A calibration's settings: the method, CA's options for it (PARAM_ID_METHODS through
 * SettingsSections), the gradient source, the start point, cores and DEBUG. The Calibration
 * panel runs what it builds; a calibration step's dialog in the Workflow view saves it into
 * the step. Emits `change` with the settings (buildSettings) whenever they change.
 */
import { reactive, watch, computed } from 'vue'
import Select from 'primevue/select'
import InputNumber from 'primevue/inputnumber'
import SciNumberInput from './SciNumberInput.vue'
import InputText from 'primevue/inputtext'
import Checkbox from 'primevue/checkbox'
import SettingsSections from './SettingsSections.vue'
import { currentDefault, differs } from '../lib/advancedSettings'

const props = defineProps({
  defaults: { type: Object, default: () => ({}) },
  adAvailable: { type: Boolean, default: false },
  // Gradient sources available for the current model (FD / AD / FSA), from the
  // backend's /api/config -> gradient_sources.
  gradientSources: { type: Array, default: () => [] },
  // False when no MPI launcher is available: cores>1 would silently run on one
  // core, so mark the Cores field invalid.
  mpiexecAvailable: { type: Boolean, default: true },
  // The top bar's Cores: what a run uses when this form's Cores is left blank.
  globalCores: { type: Number, default: 1 },
  // The settings of a workflow step rather than of a run: no start point and no cores.
  forStep: { type: Boolean, default: false },
  // Settings to start from (applySettings), applied before the form first renders.
  initial: { type: Object, default: null },
})
const emit = defineEmits(['change'])

// Note: pre_time / sim_time are intentionally NOT here — calibration timing
// comes from the obs_data.json protocol_info (see #13), which is now the only
// source of the run window anywhere in the app; App.vue states its totals in the
// run payload, so the cost the runner minimises is the cost the Output plots
// show. The Python interpreter is chosen once in the top bar (shared across
// calibration/sensitivity/UQ).
// CUFLynx-level settings that apply to every method (the per-method settings come
// from CA's schema — see optionValues below). num_cores drives mpiexec parallelism;
// gradient_method is the gradient source for gradient-based methods.
const settings = reactive({
  param_id_method: 'genetic_algorithm',
  gradient_method: 'FD',
  // Where gradient descent starts: 'model' (CA's model-default initial values),
  // 'current' (the user's current slider values, #65), or 'best_fit' (the previous
  // completed calibration's best fit, so a stopped run can be continued, #83).
  start_from: 'model',
  // Cores override (mpiexec -n N); null: the top bar's Cores (the server resolves it).
  num_cores: null,
  // No dt: a run that names none is given the engine's (Settings, or a study's
  // user_inputs), server-side. A literal here overrode both with 0.01.
  DEBUG: false,
})

// Start-point choices for gradient methods (label ↔ start_from value).
const startFromOptions = [
  { value: 'model', label: 'Model default values' },
  { value: 'current', label: 'Current parameter values' },
  { value: 'best_fit', label: 'Previous best fit' },
]

// Per-method setting values, keyed by option name (from CA's schema). Seeded from
// each option's default; the run/change payload includes only the current method's.
const optionValues = reactive({})

// Seed the CUFLynx-level settings from server defaults once they arrive.
watch(
  () => props.defaults,
  (d) => {
    if (!d) return
    for (const k of Object.keys(settings)) {
      if (d[k] != null) settings[k] = d[k]
    }
  },
  { immediate: true },
)

// Methods come from CA's PARAM_ID_METHODS schema (GET /api/calibration/defaults),
// each { value, label, gradient_based, options } — never hardcoded, so new CA
// methods and their settings surface automatically. Tolerate the old string-array
// shape (older backend / built-in fallback).
const GRADIENT_FALLBACK = ['sp_minimize', 'multi_start_sp_minimize']
const methods = computed(() => {
  const raw = props.defaults.methods ?? ['genetic_algorithm', 'CMA-ES']
  return raw.map((m) =>
    typeof m === 'string'
      ? { value: m, label: m, gradient_based: GRADIENT_FALLBACK.includes(m), options: [] }
      : {
          value: m.value,
          label: m.label ?? m.value,
          gradient_based: !!m.gradient_based,
          options: m.options ?? [],
        },
  )
})

const selectedMethod = computed(() =>
  methods.value.find((m) => m.value === settings.param_id_method),
)
// The settings CA says this method actually consumes — so gradient-descent methods
// don't show max_patience, etc. The per-method `seed` (currently only on
// multi_start_sp_minimize) is dropped: the random seed is now a single global
// setting (Settings popup) covering every analysis, so this is the one source.
const methodOptions = computed(() =>
  (selectedMethod.value?.options ?? []).filter((o) => o.name !== 'seed'),
)
const isGradientMethod = computed(() => selectedMethod.value?.gradient_based ?? false)

// Every setting the form shows, in order: this tab's own fields ({name, own: true}) where
// they apply, and the method's CA options. SettingsSections puts the ones
// advancedSettings.json lists under Advanced settings.
// For a workflow step (forStep) neither the start point nor the cores are settings: where it
// starts is an arrow on the chart, and the cores are the run's.
const settingItems = computed(() => [
  ...(isGradientMethod.value ? [{ name: 'gradient_method', own: true }] : []),
  ...(showStartFrom.value && !props.forStep ? [{ name: 'start_from', own: true }] : []),
  ...methodOptions.value,
  ...(props.forStep ? [] : [{ name: 'num_cores', own: true }]),
  { name: 'DEBUG', own: true },
])

/** Whether a setting differs from its default (a CA option's, its DEBUG one when on). */
function settingChanged(item) {
  if (item.own) return item.name === 'num_cores' && settings.num_cores != null
  return differs(optionValues[item.name], currentDefault(item, settings.DEBUG))
}
// Multi-start methods draw their own starting points by sampling (schema signal:
// a num_starts / start_sampling option), so a single "Start from" point doesn't
// apply to them.
const isMultiStart = computed(() =>
  methodOptions.value.some((o) => o.name === 'num_starts' || o.name === 'start_sampling'),
)
// The single start point only applies to single-start gradient descent.
const showStartFrom = computed(() => isGradientMethod.value && !isMultiStart.value)

// Under DEBUG the genetic algorithm runs a small "quick-run" population. CA
// advertises those per-option in the schema as `debug_default` (never hardcoded
// here); toggling DEBUG swaps the affected fields to them and restores the prior
// values when it's turned off. Options without a `debug_default` (every non-GA
// setting, and any CA that predates the field) are left untouched — DEBUG then
// simply has no visible effect, as before.
const preDebugValues = {}
function applyDebugDefaults(on) {
  if (on) {
    for (const o of methodOptions.value) {
      if (o.debug_default == null) continue
      if (!(o.name in preDebugValues)) preDebugValues[o.name] = optionValues[o.name]
      optionValues[o.name] = o.debug_default
    }
  } else {
    // Restore every snapshot (across methods), so switching method under DEBUG
    // and toggling off can't leave a stale debug value behind.
    for (const name of Object.keys(preDebugValues)) {
      optionValues[name] = preDebugValues[name]
      delete preDebugValues[name]
    }
  }
}

// Seed each option's default when the selected method's options change, keeping any
// value the user already set for a like-named option.
watch(
  methodOptions,
  (opts) => {
    for (const o of opts) {
      if (optionValues[o.name] === undefined) optionValues[o.name] = o.default
    }
    // Keep DEBUG's quick-run values applied to a newly-selected method's options.
    if (settings.DEBUG) applyDebugDefaults(true)
  },
  { immediate: true },
)

watch(
  () => settings.DEBUG,
  (dbg, was) => {
    if (dbg !== was) applyDebugDefaults(dbg)
  },
)

// Gradient sources (FD / AD / FSA) come from the backend, derived from the current
// model (GET /api/config -> gradient_sources); never hardcoded, so FSA shows for
// cellml + CVODE_myokit.
//
// Sources CA flags `requires_all_differentiable` (CasADi AD) only apply when every
// operation the loaded obs_data uses is @differentiable. That's a per-model
// property the model-agnostic /api/config can't evaluate, so it's gated here
// against `adAvailable` (App.vue's in-use differentiability check).
const gradientOptions = computed(() => {
  const base = props.gradientSources?.length
    ? props.gradientSources
    : [{ value: 'FD', label: 'Finite difference' }]
  return base.filter((o) => !o.requires_all_differentiable || props.adAvailable)
})

// If the current gradient source isn't offered for this model, fall back to FD;
// the gradient method itself still runs (CA uses finite differences).
watch(
  gradientOptions,
  (opts) => {
    if (!opts.some((o) => o.value === settings.gradient_method)) settings.gradient_method = 'FD'
  },
  { immediate: true },
)

// A short field label from an option name (num_calls_to_function -> "Num calls to function").
function optionLabel(name) {
  const s = String(name).replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

// The run/change payload: CUFLynx-level settings + the selected method's option
// values (only those), plus the gradient source for gradient methods.
function buildSettings() {
  const opts = {}
  for (const o of methodOptions.value) opts[o.name] = optionValues[o.name]
  return {
    param_id_method: settings.param_id_method,
    num_cores: settings.num_cores,
    DEBUG: settings.DEBUG,
    ...(isGradientMethod.value ? { gradient_method: settings.gradient_method } : {}),
    ...(showStartFrom.value ? { start_from: settings.start_from } : {}),
    ...opts,
  }
}

/**
 * Fill the form from a workflow step's settings (lib/workflowTarget panelSettings), when
 * the step is clicked in the Workflow view: a key the panel holds is set, any other is a
 * method option (CA's schema seeds only options that have no value, so these stay).
 */
function applySettings(values) {
  for (const [k, v] of Object.entries(values ?? {})) {
    if (v === undefined) continue
    if (k in settings) settings[k] = v
    else optionValues[k] = v
  }
}

// cores>1 only runs with an MPI launcher available; otherwise invalid (the panel blocks).
const coresInvalid = computed(
  () => !props.forStep && !props.mpiexecAvailable && Number(settings.num_cores ?? props.globalCores) > 1,
)

watch([settings, optionValues], () => emit('change', buildSettings()), {
  deep: true,
  immediate: true,
})

// Applied here, before the first render: PrimeVue's InputNumber shows the value it mounts
// with and not a later programmatic change.
if (props.initial) applySettings(props.initial)

defineExpose({ applySettings, buildSettings, coresInvalid, settings, optionValues })
</script>

<template>
  <div class="cal-form" data-testid="calib-settings">
    <label class="field">
      <span>Method</span>
      <Select
        v-model="settings.param_id_method"
        :options="methods"
        option-label="label"
        option-value="value"
        size="small"
        data-testid="calib-method"
      />
    </label>
    <!-- The settings, standard then Advanced (lib/advancedSettings.json): this tab's own
         fields and the method's options from CA's PARAM_ID_METHODS[method].options. -->
    <SettingsSections tab="calibration" :items="settingItems" :changed="settingChanged">
      <template #default="{ item: opt }">
        <template v-if="opt.own">
          <label v-if="opt.name === 'gradient_method'" class="field">
            <span title="Gradient source: finite difference, or automatic differentiation / forward sensitivity where the model supports it">Gradient</span>
            <Select
              v-model="settings.gradient_method"
              :options="gradientOptions"
              option-label="label"
              option-value="value"
              size="small"
              data-testid="calib-gradient-method"
            />
          </label>
          <label v-else-if="opt.name === 'start_from'" class="field">
            <span title="Where gradient descent starts: the model's initial values, the current slider values, or the previous completed calibration's best fit (to continue a stopped run).">Start from</span>
            <Select
              v-model="settings.start_from"
              :options="startFromOptions"
              option-label="label"
              option-value="value"
              size="small"
              data-testid="calib-start-from"
            />
          </label>
          <label v-else-if="opt.name === 'num_cores'" class="field">
            <span title="mpiexec -n N: parallel population evaluation">Cores</span>
            <InputNumber
              v-model="settings.num_cores"
              :min="1"
              :max="64"
              size="small"
              :placeholder="`${globalCores} (top bar)`"
              :invalid="coresInvalid"
              data-testid="calib-cores"
            />
            <small v-if="coresInvalid" class="cores-invalid" data-testid="calib-cores-invalid">
              Cores &gt; 1 not available (no MPI launcher). Set to 1, or pick a Python
              interpreter marked MPI ✓ in the top bar (Windows: install Microsoft MPI).
            </small>
          </label>
          <label v-else-if="opt.name === 'DEBUG'" class="field checkbox">
            <Checkbox v-model="settings.DEBUG" :binary="true" input-id="cal-debug" />
            <span>DEBUG (small population, fast)</span>
          </label>
        </template>
        <template v-else>
          <label v-if="opt.type === 'bool'" class="field checkbox">
            <Checkbox v-model="optionValues[opt.name]" :binary="true" :input-id="'opt-' + opt.name" />
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
          </label>
          <label v-else-if="opt.type === 'enum'" class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <Select
              v-model="optionValues[opt.name]"
              :options="opt.choices"
              size="small"
              :data-testid="'calib-opt-' + opt.name"
            />
          </label>
          <!-- 'str' needs a text box: falling through to InputNumber coerces a
               string default to NaN. -->
          <label v-else-if="opt.type === 'str'" class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <InputText
              v-model="optionValues[opt.name]"
              size="small"
              :data-testid="'calib-opt-' + opt.name"
            />
          </label>
          <label v-else class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <!-- floats in scientific notation: a cost convergence of 1e-12 must not show as 0.0 -->
            <SciNumberInput
              v-if="opt.type === 'float'"
              v-model="optionValues[opt.name]"
              class="p-inputtext p-component p-inputtext-sm"
              :data-testid="'calib-opt-' + opt.name"
            />
            <!--
              PrimeVue InputNumber binds its <input> via `defaultValue` (uncontrolled):
              it reflects the model on mount but NOT on a later programmatic change.
              Toggling DEBUG swaps the value in place, so remount the field (key on the
              DEBUG state) for options that have a debug_default, or the displayed
              number wouldn't change (issue: DEBUG "doesn't toggle").
            -->
            <InputNumber
              v-else
              :key="opt.name + (settings.DEBUG && opt.debug_default != null ? '-debug' : '')"
              v-model="optionValues[opt.name]"
              size="small"
              :data-testid="'calib-opt-' + opt.name"
            />
          </label>
        </template>
      </template>
    </SettingsSections>
  </div>
  <!-- What acts on the settings (the panel's Run button), given whether Cores is invalid
       and the settings, as they are at this render. -->
  <slot :cores-invalid="coresInvalid" :build-settings="buildSettings" />
</template>

<style scoped>
.cal-form {
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
}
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
.cores-invalid {
  display: block;
  margin-top: 0.15rem;
  color: #e84a5f;
  font-size: 0.72rem;
}
</style>
