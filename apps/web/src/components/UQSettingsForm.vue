<script setup>
/**
 * A UQ run's settings: the method (MCMC or Laplace), CA's uq options for it (ANALYSIS_OPTIONS
 * through SettingsSections), cores, a fresh calibration first and DEBUG. The UQ panel runs
 * what it builds; a UQ step in the Workflow view saves it into the step. Emits `change` with
 * the settings (buildSettings) whenever they change.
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
  // False when no MPI launcher is available: cores>1 would silently run on one
  // core, so mark the Cores field invalid.
  mpiexecAvailable: { type: Boolean, default: true },
  // The top bar's Cores: what a run uses when this form's Cores is left blank.
  globalCores: { type: Number, default: 1 },
  // The settings of a workflow step rather than of a run: no cores (chosen at Run workflow).
  forStep: { type: Boolean, default: false },
  // Settings to start from (applySettings), applied before the form first renders.
  initial: { type: Object, default: null },
})
const emit = defineEmits(['change'])

// pre_time / sim_time come from the obs_data protocol_info (mirrors calibration).
// The Python interpreter is chosen once in the top bar. The MCMC options
// (num_steps, num_walkers, …) are NOT here — they come from CA's ANALYSIS_OPTIONS
// schema (see mcmcOptions/optionValues below), so new CA MCMC options surface
// automatically.
const settings = reactive({
  method: 'mcmc',
  run_calibration_first: false,
  // Cores override (mpiexec -n N); null: the top bar's Cores (the server resolves it).
  num_cores: null,
  // No dt: a run that names none is given the engine's (Settings, or a study's
  // user_inputs), server-side. A literal here overrode both with 0.01.
  DEBUG: false,
})

// Per-option values for CA's MCMC settings, keyed by option name (seeded from
// each descriptor's default). Merged into the run/change payload flat.
const optionValues = reactive({})

// Every setting the form shows, in order: MCMC's CA options (MCMC only), then this tab's
// own fields. SettingsSections puts the ones advancedSettings.json lists under Advanced.
// For a workflow step (forStep) the cores are not a setting: they are the run's.
const settingItems = computed(() => [
  ...methodOptions.value,
  ...(props.forStep ? [] : [{ name: 'num_cores', own: true }]),
  { name: 'run_calibration_first', own: true },
  { name: 'DEBUG', own: true },
])

/** Whether a setting differs from its default (CA's default for its options). */
function settingChanged(item) {
  if (item.name === 'num_cores') return settings.num_cores != null
  return !item.own && differs(optionValues[item.name], currentDefault(item, settings.DEBUG))
}

// CA's UQ option descriptors (num_steps, num_walkers, …), never hardcoded.
const schemaOptions = computed(() => props.defaults.uq_options ?? [])

// CA's uq schema also carries `method`, which this panel already asks for above --
// and CUFLynx offers more than CA's own list does, since `laplace` runs through
// IdentifiabilityAnalysis rather than the uq path. Rendering both put two Method
// dropdowns on the form, and the schema copy silently won: its default ('mcmc')
// was merged over settings.method in buildSettings, so choosing Laplace ran MCMC.
// Anything this panel owns is dropped here, and the panel's value is the one sent.
// Which sampler is selected. CA carries `library` as an ordinary option, so the live
// value is the one in optionValues; before a value exists (first render, or a CA whose
// schema has no library setting) fall back to the descriptor's default.
const selectedLibrary = computed(
  () =>
    optionValues.library ??
    schemaOptions.value.find((o) => o.name === 'library')?.default ??
    null,
)

const mcmcOptions = computed(() =>
  schemaOptions.value
    .filter((o) => !(o.name in settings))
    // The samplers do not take the same settings: num_tune and pymc_method are pyMC's,
    // and CA marks them with `libraries`. Offering them under emcee asks for a tuning
    // count nothing reads and an algorithm that will not run. A descriptor with no
    // `libraries` applies to every backend -- which is also what a CA older than that
    // annotation sends, so this filter is a no-op there rather than an empty form.
    .filter((o) => !o.libraries || o.libraries.includes(selectedLibrary.value)),
)
// The options for the method chosen: CA's `methods` marker where it has one (num_samples
// is Laplace's), else MCMC's, the only method whose form has shown CA's options.
const methodOptions = computed(() => mcmcOptions.value.filter(
  (o) => appliesToMethod(o, settings.method, 'mcmc', marksMethods(schemaOptions.value))))

// Seed each option's default when the schema arrives, keeping any user value.
watch(
  mcmcOptions,
  (opts) => {
    for (const o of opts) {
      if (optionValues[o.name] === undefined) optionValues[o.name] = o.default
    }
  },
  { immediate: true },
)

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

// A short field label from an option name (num_steps -> "Num steps").
function optionLabel(name) {
  const s = String(name).replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

// The run/change payload: CUFLynx-level settings + the MCMC option values.
function buildSettings() {
  const opts = {}
  for (const o of mcmcOptions.value) {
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

const methods = computed(() =>
  (props.defaults.methods ?? ['mcmc', 'laplace']).map((m) => ({
    label: m === 'mcmc' ? 'MCMC' : 'Laplace',
    value: m,
  })),
)

// cores>1 only runs with an MPI launcher available; otherwise invalid (the panel blocks).
const coresInvalid = computed(
  () => !props.forStep && !props.mpiexecAvailable && Number(settings.num_cores ?? props.globalCores) > 1,
)


// Applied here, before the first render: PrimeVue's InputNumber shows the value it mounts
// with and not a later programmatic change.
if (props.initial) applySettings(props.initial)

defineExpose({ applySettings, buildSettings, coresInvalid, settings, optionValues })
</script>

<template>
  <div class="cal-form" data-testid="uq-settings">
    <label class="field">
      <span title="MCMC (emcee) posterior, or Laplace Gaussian approximation">Method</span>
      <Select
        v-model="settings.method"
        :options="methods"
        option-label="label"
        option-value="value"
        size="small"
      />
    </label>
    <!-- The settings, standard then Advanced (lib/advancedSettings.json): MCMC's options from CA's uq schema, then this tab's own fields. -->
    <SettingsSections tab="uq" :items="settingItems" :changed="settingChanged">
      <template #default="{ item: opt }">
        <template v-if="opt.own">
          <template v-if="opt.name === 'num_cores'">
            <label class="field">
              <span title="mpiexec -n N: parallel sampling / calibration">Cores</span>
              <InputNumber
                v-model="settings.num_cores"
                :min="1"
                :max="64"
                size="small"
                :placeholder="`${globalCores} (top bar)`"
                :invalid="coresInvalid"
                data-testid="uq-cores"
              />
              <small v-if="coresInvalid" class="cores-invalid" data-testid="uq-cores-invalid">
                Cores &gt; 1 not available (no MPI launcher). Set to 1, or pick a Python
                interpreter marked MPI ✓ in the top bar (Windows: install Microsoft MPI).
              </small>
            </label>
          </template>
          <template v-else-if="opt.name === 'run_calibration_first'">
            <label class="field checkbox">
              <Checkbox
                v-model="settings.run_calibration_first"
                :binary="true"
                input-id="uq-fresh-calib"
              />
              <span title="Otherwise UQ reuses the best fit of the latest calibration fitted to this obs_data and params_for_id">
                Run a fresh calibration first
              </span>
            </label>
          </template>
          <template v-else-if="opt.name === 'DEBUG'">
            <label class="field checkbox">
              <Checkbox v-model="settings.DEBUG" :binary="true" input-id="uq-debug" />
              <span>DEBUG (small/fast)</span>
            </label>
          </template>
        </template>
        <template v-else>
          <label v-if="opt.type === 'bool'" class="field checkbox">
            <Checkbox v-model="optionValues[opt.name]" :binary="true" :input-id="'mcmc-opt-' + opt.name" />
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
          </label>
          <label v-else-if="opt.type === 'enum'" class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <Select
              v-model="optionValues[opt.name]"
              :options="opt.choices"
              size="small"
              :data-testid="'mcmc-opt-' + opt.name"
            />
          </label>
          <!-- 'str' needs a text box: falling through to InputNumber coerces a
               string default (e.g. sub_method='parabola_fit') to NaN. -->
          <label v-else-if="opt.type === 'str'" class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <InputText
              v-model="optionValues[opt.name]"
              size="small"
              :data-testid="'mcmc-opt-' + opt.name"
            />
          </label>
          <label v-else class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <!-- floats in scientific notation: a cost convergence of 1e-12 must not show as 0.0 -->
            <SciNumberInput
              v-if="opt.type === 'float'"
              v-model="optionValues[opt.name]"
              class="p-inputtext p-component p-inputtext-sm"
              :data-testid="'mcmc-opt-' + opt.name"
            />
            <InputNumber
              v-else
              v-model="optionValues[opt.name]"
              size="small"
              :data-testid="'mcmc-opt-' + opt.name"
            />
          </label>
        </template>
      </template>
    </SettingsSections>
  </div>

  <!-- What acts on the settings (the panel's Run button and hints), given whether Cores is
       invalid and the settings, as they are at this render. -->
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
