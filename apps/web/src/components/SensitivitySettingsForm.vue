<script setup>
/**
 * A sensitivity analysis's settings: the method, CA's Sobol options (ANALYSIS_OPTIONS through
 * SettingsSections) or the local method's own fields, prediction items, cores and DEBUG. The
 * Sensitivity panel runs what it builds; a sensitivity step in the Workflow view saves it into
 * the step. Emits `change` with the settings (buildSettings) whenever they change.
 */
import { reactive, watch, computed } from 'vue'
import Select from 'primevue/select'
import InputNumber from 'primevue/inputnumber'
import SciNumberInput from './SciNumberInput.vue'
import InputText from 'primevue/inputtext'
import Checkbox from 'primevue/checkbox'
import SettingsSections from './SettingsSections.vue'
import { appliesToMethod, currentDefault, differs, marksMethods } from '../lib/advancedSettings'

const props = defineProps({
  defaults: { type: Object, default: () => ({}) },
  // AD gradients are only valid for casadi_python + all-differentiable ops
  // (set in the Settings popup). Gates the AD gradient-source option.
  adAvailable: { type: Boolean, default: false },
  // Gradient sources (FD / AD / FSA) for the current model, from the reactive
  // GET /api/config -> gradient_sources (App.vue re-fetches on every backend
  // change). Same source the calibration menu uses, so the local-SA gradient
  // list tracks the backend solver instead of going stale (see #84). Falls back
  // to the one-time sensitivity defaults when empty.
  gradientSources: { type: Array, default: () => [] },
  // False when no MPI launcher is available for the current interpreter. Cores>1
  // would then silently run on one core, so we mark the Cores field invalid and
  // block the run until it's set back to 1.
  mpiexecAvailable: { type: Boolean, default: true },
  // The top bar's Cores: what a run uses when this form's Cores is left blank.
  globalCores: { type: Number, default: 1 },
  // How many of the obs_data's prediction_items carry an operation -- the ones
  // "Include prediction items" can turn into features. 0 disables the box.
  predictionFeatureCount: { type: Number, default: 0 },
  // The settings of a workflow step rather than of a run: no cores (chosen at Run workflow).
  forStep: { type: Boolean, default: false },
  // Settings to start from (applySettings), applied before the form first renders.
  initial: { type: Object, default: null },
})
const emit = defineEmits(['change'])

// pre_time / sim_time come from the obs_data.json protocol_info (mirrors
// calibration, see #13). The Python interpreter is chosen once in the top bar.
// The Sobol (global) options (sample_type, num_samples, …) are NOT here — they
// come from CA's ANALYSIS_OPTIONS schema (see saOptions/optionValues below), so
// new CA sensitivity options surface automatically.
const settings = reactive({
  method: 'sobol',
  // Cores override (mpiexec -n N); null: the top bar's Cores (the server resolves it).
  num_cores: null,
  // Local (derivative-based) options:
  gradient_method: 'FD',
  rel_step: 0.01,
  nominal: 'current',
  // When true, run a fresh calibration first and linearise about its best fit.
  // The calibration uses whatever is configured in the Calibration panel
  // (folded in by App.vue), so there are no GA controls duplicated here.
  run_calibration_first: false,
  // libcuflynx's sa_options.include_prediction_items: also treat the obs_data's
  // prediction_items that have an operation as features. Sent only when on and
  // the installed libcuflynx supports it (the runner checks again).
  include_prediction_items: false,
  // No dt: a run that names none is given the engine's (Settings, or a study's
  // user_inputs), server-side. A literal here overrode both with 0.01.
  DEBUG: false,
})

// Per-option values for CA's Sobol settings, keyed by option name (seeded from
// each descriptor's default). Merged into the run/change payload flat.
const optionValues = reactive({})

// CA's sensitivity_analysis option descriptors, minus the ones this panel has its own
// control for: `method` (the Sobol/local selector), `gradient_method` (the gradient
// source), `fd_rel_step` (the FD step, sent as rel_step) and `include_prediction_items`
// (its checkbox below, which knows when it cannot apply). CA's defaults are merged last
// into the payload, so forwarding them overrode the user's choice (CA's 'auto' turned a
// chosen FD into AD). Never hardcoded otherwise.
const PANEL_OWNED = new Set(['method', 'gradient_method', 'fd_rel_step', 'include_prediction_items'])
const saOptions = computed(() =>
  (props.defaults.options ?? []).filter((o) => !PANEL_OWNED.has(o.name)),
)
// The options for the method chosen: CA's `methods` marker where it has one, else Sobol's,
// the only method whose form shows CA's options.
const methodOptions = computed(() => saOptions.value.filter(
  (o) => appliesToMethod(o, settings.method, 'sobol', marksMethods(props.defaults.options))))

// "Include prediction items": available only when libcuflynx supports it (the API's
// feature detect) and the obs_data has a prediction_item with an operation. Which
// items become features is libcuflynx's call; this only decides whether to ask.
const predictionFeaturesSupported = computed(
  () => props.defaults.prediction_features_supported === true,
)
const predictionFeaturesReason = computed(() => {
  if (!predictionFeaturesSupported.value)
    return 'The installed libcuflynx cannot include prediction items as features; update it.'
  if (!props.predictionFeatureCount)
    return 'The obs_data has no prediction_items with an operation to include.'
  return ''
})
const predictionFeaturesDisabled = computed(() => !!predictionFeaturesReason.value)
// A box that cannot apply is never left ticked, so the payload never asks for it.
watch(
  predictionFeaturesDisabled,
  (off) => {
    if (off) settings.include_prediction_items = false
  },
  { immediate: true },
)

// Seed each option's default when the schema arrives, keeping any value the user
// already set.
watch(
  saOptions,
  (opts) => {
    for (const o of opts) {
      if (optionValues[o.name] === undefined) optionValues[o.name] = o.default
    }
  },
  { immediate: true },
)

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

// A short field label from an option name (num_samples -> "Num samples").
function optionLabel(name) {
  const s = String(name).replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

// The run/change payload: CUFLynx-level settings + the Sobol option values.
function buildSettings() {
  const opts = {}
  for (const o of saOptions.value) {
    if (appliesToMethod(o, settings.method)) opts[o.name] = optionValues[o.name]
  }
  return { ...settings, ...opts }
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
// Surface live settings upward so the pipeline export can capture them.
watch([settings, optionValues], () => emit('change', buildSettings()), {
  deep: true,
  immediate: true,
})

const METHOD_LABELS = { sobol: 'Sobol (global)', local: 'Local (derivative-based)' }
const methods = computed(() =>
  (props.defaults.methods ?? ['sobol']).map((m) => ({
    label: METHOD_LABELS[m] ?? m,
    value: m,
  })),
)
// Gradient sources for local SA come from the backend's CA gradient_sources
// accessor for the current model (FD always; AD for casadi_python; FSA for
// cellml + CVODE_myokit). Prefer the reactive `gradientSources` prop (the
// same /api/config source the calibration menu uses, re-fetched on every backend
// change) so the list tracks the backend solver; the one-time sensitivity
// defaults are only a fallback (see #84). Sources flagged
// requires_all_differentiable (CasADi AD) need every in-use op differentiable, so
// they're gated here against adAvailable — the per-model check the model-agnostic
// endpoint can't do. FD / FSA are never gated. Re-gating here flips AD as the
// backend solver toggles without a refetch.
// Whether the chosen gradient source takes a finite-difference step at all.
// Derived from the source's own `do_ad` flag rather than from the string 'FD':
// an analytic source (CasADi AD, AADC, Myokit FSA) has no step to take, and CA
// is what decides which sources are analytic. Defaults to showing the field, so
// a payload without the flag never hides a control the run still uses.
const usesFdStep = computed(() => {
  const chosen = gradientMethods.value.find((o) => o.value === settings.gradient_method)
  return chosen?.do_ad !== true
})

const gradientMethods = computed(() => {
  const base = props.gradientSources?.length
    ? props.gradientSources
    : props.defaults.gradient_methods ?? [{ value: 'FD', label: 'Finite difference' }]
  return base.map((o) => {
    // `disabled_here` marks a gradient the *local* path cannot do for the
    // current backend (its AD is CasADi-specific), with a reason — the option
    // stays visible so the menu does not read as "this backend has no AD".
    if (o.disabled_here) {
      return { ...o, disabled: true, label: `${o.label} — ${o.reason ?? 'not available here'}` }
    }
    return o.requires_all_differentiable
      ? { ...o, disabled: !props.adAvailable }
      : { ...o, disabled: false }
  })
})

// If the current gradient source isn't offered/enabled for this model (backend
// solver switched, or AD gated off), fall back to FD.
watch(
  gradientMethods,
  (opts) => {
    const ok = opts.some((o) => o.value === settings.gradient_method && !o.disabled)
    if (!ok) settings.gradient_method = 'FD'
  },
  { immediate: true },
)
const nominals = computed(() =>
  (props.defaults.nominals ?? ['midpoint', 'geometric']).map((m) => ({
    label: m,
    value: m,
  })),
)

const isLocal = computed(() => settings.method === 'local')

// Every setting the form shows, in order: Sobol's CA options and its cores, or the local
// method's own fields; then those of both. SettingsSections puts the ones
// advancedSettings.json lists under Advanced settings.
// For a workflow step (forStep) the cores are not a setting: they are the run's.
const settingItems = computed(() => [
  ...(isLocal.value
    ? [{ name: 'gradient_method', own: true },
       ...(usesFdStep.value ? [{ name: 'rel_step', own: true }] : []),
       { name: 'nominal', own: true }, { name: 'run_calibration_first', own: true }]
    : [...methodOptions.value, ...(props.forStep ? [] : [{ name: 'num_cores', own: true }])]),
  { name: 'include_prediction_items', own: true },
  { name: 'DEBUG', own: true },
])

/** Whether a setting differs from its default (CA's default for its options). */
function settingChanged(item) {
  if (item.name === 'num_cores') return settings.num_cores != null
  if (item.own) return item.name === 'rel_step' && differs(settings.rel_step, props.defaults.rel_step)
  return differs(optionValues[item.name], currentDefault(item, settings.DEBUG))
}
// Cores>1 only applies to the Sobol (global) method, and only runs when an MPI
// launcher is available. Otherwise the field is invalid (the panel blocks the run).
const coresInvalid = computed(
  () =>
    !props.forStep && !isLocal.value && !props.mpiexecAvailable && Number(settings.num_cores ?? props.globalCores) > 1,
)


// Applied here, before the first render: PrimeVue's InputNumber shows the value it mounts
// with and not a later programmatic change.
if (props.initial) applySettings(props.initial)

defineExpose({ applySettings, buildSettings, coresInvalid, settings, optionValues })
</script>

<template>
  <div class="cal-form" data-testid="sa-settings">
    <label class="field">
      <span>Method</span>
      <Select
        v-model="settings.method"
        :options="methods"
        option-label="label"
        option-value="value"
        size="small"
      />
    </label>
    <!-- The settings, standard then Advanced (lib/advancedSettings.json): Sobol's options from CA's ANALYSIS_OPTIONS[sensitivity_analysis], or local's own fields, then both's. -->
    <SettingsSections tab="sensitivity" :items="settingItems" :changed="settingChanged">
      <template #default="{ item: opt }">
        <template v-if="opt.own">
          <template v-if="opt.name === 'num_cores'">
            <label class="field">
              <span title="mpiexec -n N: parallel sample evaluation">Cores</span>
              <InputNumber
                v-model="settings.num_cores"
                :min="1"
                :max="64"
                size="small"
                :placeholder="`${globalCores} (top bar)`"
                :invalid="coresInvalid"
                data-testid="sa-cores"
              />
              <small v-if="coresInvalid" class="cores-invalid" data-testid="sa-cores-invalid">
                Cores &gt; 1 not available (no MPI launcher). Set to 1, or pick a Python
                interpreter marked MPI ✓ in the top bar (Windows: install Microsoft MPI).
              </small>
            </label>
          </template>
          <template v-else-if="opt.name === 'gradient_method'">
            <label class="field">
              <span title="Gradient source for the local sensitivity. FD (finite difference) works for any model; AD (CasADi) needs casadi_python with differentiable ops; FSA (Myokit CVODES forward sensitivities) needs cellml + CVODE_myokit.">Gradient source</span>
              <Select
                v-model="settings.gradient_method"
                :options="gradientMethods"
                option-label="label"
                option-value="value"
                :option-disabled="(o) => o.disabled"
                size="small"
                data-testid="gradient-method"
              />
            </label>
          </template>
          <template v-else-if="opt.name === 'rel_step'">
            <label class="field" data-testid="rel-step-field">
              <span title="Relative central-difference step about the nominal parameter value">Rel. step</span>
              <InputNumber
                v-model="settings.rel_step"
                :min="1e-6"
                :max="0.5"
                :min-fraction-digits="2"
                :max-fraction-digits="6"
                size="small"
              />
            </label>
          </template>
          <template v-else-if="opt.name === 'nominal'">
            <label class="field">
              <span title="Parameter point to linearise about. 'current' uses the model's current values; 'best_fit' reuses a completed calibration.">Nominal point</span>
              <Select
                v-model="settings.nominal"
                :options="nominals"
                option-label="label"
                option-value="value"
                :disabled="settings.run_calibration_first"
                size="small"
              />
            </label>
          </template>
          <template v-else-if="opt.name === 'run_calibration_first'">
            <label class="field checkbox">
              <Checkbox
                v-model="settings.run_calibration_first"
                :binary="true"
                input-id="sa-run-calib-first"
                data-testid="sa-run-calib-first"
              />
              <span title="Run a fresh calibration (using the Calibration tab's settings), then take the local sensitivity about that best fit">
                Run calibration first (about best fit)
              </span>
            </label>
          </template>
          <template v-else-if="opt.name === 'include_prediction_items'">
            <!-- Both methods: libcuflynx reports the prediction features for Sobol and
                 local alike (sa_options.include_prediction_items). -->
            <label
              class="field checkbox"
              :class="{ 'opt-off': predictionFeaturesDisabled }"
              :title="predictionFeaturesReason"
              data-testid="sa-include-prediction-items-field"
            >
              <Checkbox
                v-model="settings.include_prediction_items"
                :binary="true"
                :disabled="predictionFeaturesDisabled"
                input-id="sa-include-prediction-items"
                data-testid="sa-include-prediction-items"
              />
              <span>Include prediction items</span>
            </label>
            <small class="hint" data-testid="sa-include-prediction-items-hint">
              Prediction items with an operation become features; the others are skipped.
              <template v-if="isLocal">Their rows are finite differences.</template>
            </small>
          </template>
          <template v-else-if="opt.name === 'DEBUG'">
            <label class="field checkbox">
              <Checkbox v-model="settings.DEBUG" :binary="true" input-id="sa-debug" />
              <span>DEBUG (more output info)</span>
            </label>
          </template>
        </template>
        <template v-else>
          <label v-if="opt.type === 'bool'" class="field checkbox">
            <Checkbox v-model="optionValues[opt.name]" :binary="true" :input-id="'sa-opt-' + opt.name" />
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
          </label>
          <label v-else-if="opt.type === 'enum'" class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <Select
              v-model="optionValues[opt.name]"
              :options="opt.choices"
              size="small"
              :data-testid="'sa-opt-' + opt.name"
            />
          </label>
          <!-- 'str' needs a text box: falling through to InputNumber coerces a
               string default (e.g. sample_type='saltelli') to NaN. -->
          <label v-else-if="opt.type === 'str'" class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <InputText
              v-model="optionValues[opt.name]"
              size="small"
              :data-testid="'sa-opt-' + opt.name"
            />
          </label>
          <label v-else class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <!-- floats in scientific notation: a cost convergence of 1e-12 must not show as 0.0 -->
            <SciNumberInput
              v-if="opt.type === 'float'"
              v-model="optionValues[opt.name]"
              class="p-inputtext p-component p-inputtext-sm"
              :data-testid="'sa-opt-' + opt.name"
            />
            <InputNumber
              v-else
              v-model="optionValues[opt.name]"
              size="small"
              :data-testid="'sa-opt-' + opt.name"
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
.field.opt-off {
  opacity: 0.55;
}
.hint {
  font-size: 0.75rem;
  opacity: 0.7;
  margin: 0;
}
.cores-invalid {
  display: block;
  margin-top: 0.15rem;
  color: #e84a5f;
  font-size: 0.72rem;
}
</style>
