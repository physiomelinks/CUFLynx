<script setup>
/**
 * An emulator's training settings: CA's ANALYSIS_OPTIONS['emulation'] options (through
 * SettingsSections), the per-stage sampling rows, include prediction items, cores and DEBUG.
 * The Surrogate panel trains with what it builds. Emits `change` with the settings
 * (buildSettings) whenever they change.
 *
 * Built from the schema, so a new emulator option in CA appears here without a change to
 * this file.
 */
import { computed, reactive, watch } from 'vue'
import Checkbox from 'primevue/checkbox'
import InputNumber from 'primevue/inputnumber'
import SciNumberInput from './SciNumberInput.vue'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import SettingsSections from './SettingsSections.vue'
import { currentDefault, differs } from '../lib/advancedSettings'

const props = defineProps({
  // CA's emulation schema (GET /api/emulator/defaults): options, models, ...
  defaults: { type: Object, default: () => ({}) },
  // False when no MPI launcher is available: cores>1 would silently run on one core, so
  // mark the Cores field invalid.
  mpiexecAvailable: { type: Boolean, default: true },
  // The top bar's Cores: what a run uses when this form's Cores is left blank.
  globalCores: { type: Number, default: 1 },
  /**
   * Whether the emulator directory holds both CA's metadata and the training samples it
   * saved — the two files `emulator_settings.reuse_samples` needs.
   */
  reusable: { type: Boolean, default: false },
  /**
   * How many of the obs_data's prediction_items carry an operation -- the ones
   * "Include prediction items" can add as emulated features. 0 disables the box.
   */
  predictionFeatureCount: { type: Number, default: 0 },
  // The settings of a workflow step rather than of a run: no cores.
  forStep: { type: Boolean, default: false },
  // Settings to start from (applySettings), applied before the form first renders.
  initial: { type: Object, default: null },
})
const emit = defineEmits(['change'])

// CUFLynx-level settings; every CA emulator option comes from the schema below.
const settings = reactive({
  // Cores override (mpiexec -n N); null: the top bar's Cores (the server resolves it).
  num_cores: null,
  // No dt: a run that names none is given the engine's (Settings, or a study's
  // user_inputs), server-side. A literal here overrode both with 0.01.
  DEBUG: false,
  // libcuflynx's emulator_settings.include_prediction_items: also emulate the
  // prediction_items that have an operation. Sent only when on and supported.
  include_prediction_items: false,
})

// Per-option values for CA's emulator settings, keyed by option name.
const optionValues = reactive({})

// CA's emulation option descriptors. `emulator_dir` is dropped: CUFLynx derives
// it from the working dir on both sides (train and use), and a second way
// to say where the bundle lives is a way for the two to disagree.
// `include_prediction_items` has its own checkbox (below), should CA's schema list it.
const emulatorOptions = computed(() =>
  (props.defaults.options ?? []).filter(
    (o) => o.name !== 'emulator_dir' && o.name !== 'include_prediction_items',
  ),
)

/**
 * "Include prediction items": only when libcuflynx supports it (the API's feature
 * detect) and the obs_data has a prediction_item with an operation. Which items
 * become features is libcuflynx's decision; this only decides whether to ask.
 */
const predictionFeaturesReason = computed(() => {
  if (props.defaults.prediction_features_supported !== true)
    return 'The installed libcuflynx cannot include prediction items as features; update it.'
  if (!props.predictionFeatureCount)
    return 'The obs_data has no prediction_items with an operation to include.'
  return ''
})
const predictionFeaturesDisabled = computed(() => !!predictionFeaturesReason.value)
watch(
  predictionFeaturesDisabled,
  (off) => {
    if (off) settings.include_prediction_items = false
  },
  { immediate: true },
)

watch(
  emulatorOptions,
  (opts) => {
    for (const o of opts) {
      if (optionValues[o.name] === undefined) optionValues[o.name] = o.default
    }
  },
  { immediate: true },
)

function optionLabel(name) {
  const s = String(name).replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

/**
 * `reuse_samples` refits the design and simulated features a previous run left
 * in the emulator directory, running no simulations at all. Two consequences the
 * form has to show, or the tick box lies about what CA will do:
 *
 * 1. It needs a previous run's `training_data.npz` beside CA's metadata. Without
 *    both, CA raises EmulatorReuseError at train time — so the box is disabled
 *    rather than the run failing minutes later.
 * 2. With it on, the settings that describe a *design* are ignored. They are
 *    greyed so the form matches the run. Everything about the *fit* — models,
 *    test_fraction, n_iter, n_splits, min_r2, random_seed — still applies, which
 *    is the entire point of reusing.
 */
const REUSE_FLAG = 'reuse_samples'
const REUSE_IGNORES = [
  'num_train_samples',
  'sample_type',
  'log_scale_params',
  'num_stages',
  'frac_per_stage',
  'method_per_stage',
]

/**
 * CA can draw the design in several stages, each with its own share of the sample
 * budget and its own method — so that a later stage can place its points using the
 * features the earlier ones actually returned, rather than over the box in ignorance
 * of the response. `frac_per_stage` and `method_per_stage` carry one entry per stage.
 *
 * A comma-separated box for each would be a poor way to ask for that, and a silent one:
 * the two lists have to stay the same length as `num_stages` or CA refuses the run. So
 * they are rendered as one row per stage, built from `num_stages`, and are hidden
 * entirely while it is 1 — which is the single-stage design every existing study has,
 * where neither setting does anything.
 */
const STAGE_COUNT = 'num_stages'
const STAGE_OPTIONS = ['frac_per_stage', 'method_per_stage', 'weight_per_stage']
const ADAPTIVE_METHODS = ['gradient_weighted', 'error_weighted']
const ADAPTIVE_METHOD = ADAPTIVE_METHODS[0]

const stageCount = computed(() => Math.max(1, Number(optionValues[STAGE_COUNT] ?? 1) || 1))
const multiStage = computed(() => stageCount.value > 1)

// Per-stage menus come from the descriptor, so a method added in CA appears here
// without a change to this file — the same contract as `models`.
const stageMethods = computed(() => {
  const opt = emulatorOptions.value.find((o) => o.name === 'method_per_stage')
  return opt?.item_choices ?? []
})

/** The options rendered by the generic loop: the per-stage pair has its own block. */
const stageFractionTotal = computed(() =>
  asList(optionValues.frac_per_stage).reduce((sum, value) => sum + (Number(value) || 0), 0),
)
const fractionsSumToOne = computed(() => Math.abs(stageFractionTotal.value - 1) <= 1e-6)
const adaptiveFirst = computed(() =>
  ADAPTIVE_METHODS.includes(asList(optionValues.method_per_stage)[0]),
)

/** A weight only means something for a stage that has scores to follow. */
function weightApplies(i) {
  return ADAPTIVE_METHODS.includes(asList(optionValues.method_per_stage)[i])
}

const generalOptions = computed(() =>
  emulatorOptions.value.filter((o) => !STAGE_OPTIONS.includes(o.name)),
)

// Every setting the form shows, in order: the prediction-items box, CA's options, then the
// per-stage rows (shown once there is more than one stage). SettingsSections puts the ones
// advancedSettings.json lists under Advanced settings.
const settingItems = computed(() => [
  { name: 'include_prediction_items', own: true },
  ...generalOptions.value,
  { name: 'sampling_stages', own: true },
])

/** Whether a setting differs from its default (CA's default for its options). */
function settingChanged(item) {
  return !item.own && differs(optionValues[item.name], currentDefault(item))
}

function asList(value) {
  if (Array.isArray(value)) return [...value]
  if (typeof value === 'string' && value.trim())
    return value.split(',').map((part) => part.trim())
  return []
}

/**
 * Keep the two lists exactly `num_stages` long whenever the count changes.
 *
 * Fractions are re-split evenly rather than preserved: they have to sum to 1, and
 * carrying old values across a change in stage count is how a form ends up asking CA
 * for a budget that does not add up. Methods are preserved where they still apply,
 * because the choice of method is a real decision the user made; new stages default to
 * the adaptive one, which is the reason to have asked for more than one stage.
 */
function resizeStages(count) {
  optionValues.frac_per_stage = Array.from({ length: count }, () =>
    Number((1 / count).toFixed(4)),
  )
  const previous = asList(optionValues.method_per_stage)
  optionValues.method_per_stage = Array.from(
    { length: count },
    (_, i) => previous[i] ?? (i === 0 ? (optionValues.sample_type ?? 'sobol') : ADAPTIVE_METHOD),
  )
  const weights = asList(optionValues.weight_per_stage)
  optionValues.weight_per_stage = Array.from(
    { length: count },
    (_, i) => Number(weights[i] ?? 1),
  )
}

watch(
  stageCount,
  (count) => {
    if (count > 1) resizeStages(count)
    // Back to one stage: send nothing, so CA applies its own single-stage default
    // rather than a one-element list this form happened to leave behind.
    else for (const name of STAGE_OPTIONS) optionValues[name] = null
  },
  { immediate: true },
)

const reuseOn = computed(() => optionValues[REUSE_FLAG] === true)

function optionDisabled(name) {
  if (name === REUSE_FLAG) return !props.reusable
  return reuseOn.value && REUSE_IGNORES.includes(name)
}

// An emulator directory that loses its samples (a different study, a bundle from
// an older circulatory_autogen) must not leave the box ticked: the run would be
// refused, and CUFLynx would have asked for it.
watch(
  () => props.reusable,
  (ok) => {
    if (!ok && optionValues[REUSE_FLAG] !== undefined) optionValues[REUSE_FLAG] = false
  },
)

function buildSettings() {
  const opts = {}
  for (const o of emulatorOptions.value) opts[o.name] = optionValues[o.name]
  return { ...settings, ...opts }
}

/**
 * Fill the form from a workflow step's settings (lib/workflowTarget panelSettings), when
 * the step is clicked in the Workflow view: a key the form holds is set, any other is an
 * emulation option.
 */
function applySettings(values) {
  for (const [k, v] of Object.entries(values ?? {})) {
    if (v === undefined) continue
    if (k in settings) settings[k] = v
    else optionValues[k] = v
  }
}

/**
 * `models` is a runtime registry (whatever autoemulate has registered), so it is
 * offered as a menu when the backend could read it and left as free text when it
 * could not — an empty menu would read as "there are none".
 */
const modelChoices = computed(() => {
  const names = props.defaults.models ?? []
  if (!names.length) return []
  return ['default', 'all', ...names]
})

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

defineExpose({ applySettings, buildSettings, coresInvalid, settings, optionValues, stageMethods })
</script>

<template>
  <div class="cal-form" data-testid="emu-settings">
    <!-- The settings, standard then Advanced (lib/advancedSettings.json): CA's ANALYSIS_OPTIONS['emulation'] options and this tab's own fields. -->
    <SettingsSections tab="emulator" :items="settingItems" :changed="settingChanged">
      <template #default="{ item: opt }">
        <template v-if="opt.own">
          <template v-if="opt.name === 'include_prediction_items'">
            <label
              class="field checkbox"
              :class="{ 'opt-off': predictionFeaturesDisabled }"
              :title="predictionFeaturesReason"
              data-testid="emu-include-prediction-items-field"
            >
              <Checkbox
                v-model="settings.include_prediction_items"
                :binary="true"
                :disabled="predictionFeaturesDisabled"
                input-id="emu-include-prediction-items"
                data-testid="emu-include-prediction-items"
              />
              <span>Include prediction items</span>
            </label>
            <small class="hint" data-testid="emu-include-prediction-items-hint">
              Prediction items with an operation become features; the others are skipped.
            </small>
          </template>
          <template v-else-if="opt.name === 'sampling_stages'">
            <!-- One row per sampling stage, shown only once there is more than one.
                 CA needs frac_per_stage and method_per_stage to be exactly num_stages
                 long and the fractions to sum to 1, so the rows are generated from the
                 count rather than typed as lists. -->
            <div v-if="multiStage" class="emu-stages" data-testid="emu-stages">
              <span class="emu-stages-title">Sampling stages</span>
              <p class="hint">
                The sample budget is split across these stages in order. A
                <code>gradient_weighted</code> stage places its points between the
                neighbouring samples whose features differ most; an
                <code>error_weighted</code> one places them where a cheap surrogate of the
                samples so far is worst. Either can only sharpen what an earlier stage found,
                so leave the first stage big enough to find it — and neither can be the first
                stage. Clustering points on a cliff helps an emulator that can represent one
                (a forest, or a <code>two_phase_</code> model) and hurts a smooth global fit,
                so match the stage to the emulator you are fitting.
              </p>
              <div v-for="(_, i) in stageCount" :key="i" class="emu-stage-row">
                <span class="emu-stage-label">Stage {{ i + 1 }}</span>
                <label class="field">
                  <span title="Share of num_train_samples drawn in this stage.">Fraction</span>
                  <InputNumber
                    v-model="optionValues.frac_per_stage[i]"
                    :min="0"
                    :max="1"
                    :min-fraction-digits="1"
                    :max-fraction-digits="4"
                    :disabled="optionDisabled('frac_per_stage')"
                    size="small"
                    :data-testid="'emu-stage-frac-' + i"
                  />
                </label>
                <label class="field">
                  <span title="How this stage draws its points.">Method</span>
                  <Select
                    v-model="optionValues.method_per_stage[i]"
                    :options="stageMethods"
                    :disabled="optionDisabled('method_per_stage')"
                    size="small"
                    :data-testid="'emu-stage-method-' + i"
                  />
                </label>
                <!-- Only shown for a stage that has scores to follow; a space-filling
                     stage has none, and CA ignores the value. -->
                <label v-if="weightApplies(i)" class="field">
                  <span
                    title="0 ignores the scores, 0.5 half-follows them, 1 draws in proportion to them, above 1 concentrates harder."
                    >Weight</span
                  >
                  <InputNumber
                    v-model="optionValues.weight_per_stage[i]"
                    :min="0"
                    :min-fraction-digits="1"
                    :max-fraction-digits="3"
                    :disabled="optionDisabled('weight_per_stage')"
                    size="small"
                    :data-testid="'emu-stage-weight-' + i"
                  />
                </label>
              </div>
              <!-- CA refuses a plan whose shares do not add up, and refuses it after the
                   model has been generated. Said here instead. -->
              <small v-if="!fractionsSumToOne" class="hint" data-testid="emu-stages-sum">
                The fractions add up to {{ stageFractionTotal.toFixed(3) }}, not 1 — CA will
                refuse this plan.
              </small>
              <small v-if="adaptiveFirst" class="hint" data-testid="emu-stages-first">
                Stage 1 cannot be <code>{{ ADAPTIVE_METHOD }}</code>: it places points using
                features an earlier stage simulated, and at the first stage there are none.
              </small>
            </div>


            <!-- A workflow step's cores are the run's, not a setting of the step. -->
            <label v-if="!forStep" class="field" :class="{ 'opt-off': reuseOn }">
              <span
                :title="
                  reuseOn
                    ? 'A reuse run refits samples already on disk and runs no simulations, so one process is all it needs.'
                    : 'mpiexec -n N: the training simulations are split across ranks'
                "
              >Cores</span>
              <InputNumber
                v-model="settings.num_cores"
                :min="1"
                :max="64"
                size="small"
                :placeholder="`${globalCores} (top bar)`"
                :invalid="coresInvalid"
                data-testid="emu-cores"
              />
              <small v-if="coresInvalid" class="cores-invalid" data-testid="emu-cores-invalid">
                Cores &gt; 1 not available (no MPI launcher). Set to 1, or pick a Python
                interpreter marked MPI ✓ in the top bar.
              </small>
            </label>

            <label class="field checkbox">
              <Checkbox v-model="settings.DEBUG" :binary="true" input-id="emu-debug" />
              <span>DEBUG (more output info)</span>
            </label>
          </template>
        </template>
        <template v-else>
          <label
            v-if="opt.type === 'bool'"
            class="field checkbox"
            :class="{ 'opt-off': optionDisabled(opt.name) }"
          >
            <Checkbox
              v-model="optionValues[opt.name]"
              :binary="true"
              :disabled="optionDisabled(opt.name)"
              :input-id="'emu-opt-' + opt.name"
              :data-testid="'emu-opt-' + opt.name"
            />
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
          </label>
          <label
            v-else-if="opt.type === 'enum'"
            class="field"
            :class="{ 'opt-off': optionDisabled(opt.name) }"
          >
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <Select
              v-model="optionValues[opt.name]"
              :options="opt.choices"
              :disabled="optionDisabled(opt.name)"
              size="small"
              :data-testid="'emu-opt-' + opt.name"
            />
          </label>
          <!-- `models` is a runtime registry: a menu when the backend could read
               it, free text when it could not. -->
          <label v-else-if="opt.name === 'models' && modelChoices.length" class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <Select
              v-model="optionValues[opt.name]"
              :options="modelChoices"
              :editable="true"
              size="small"
              :data-testid="'emu-opt-' + opt.name"
            />
          </label>
          <label v-else-if="opt.type === 'str'" class="field">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <InputText
              v-model="optionValues[opt.name]"
              size="small"
              :data-testid="'emu-opt-' + opt.name"
            />
          </label>
          <label v-else class="field" :class="{ 'opt-off': optionDisabled(opt.name) }">
            <span :title="opt.description">{{ optionLabel(opt.name) }}</span>
            <!-- floats in scientific notation: a cost convergence of 1e-12 must not show as 0.0 -->
            <SciNumberInput
              v-if="opt.type === 'float'"
              v-model="optionValues[opt.name]"
              class="p-inputtext p-component p-inputtext-sm"
              :data-testid="'emu-opt-' + opt.name"
            />
            <InputNumber
              v-else
              v-model="optionValues[opt.name]"
              :disabled="optionDisabled(opt.name)"
              size="small"
              :data-testid="'emu-opt-' + opt.name"
            />
          </label>
          <!-- Why the reuse box cannot be ticked: there is nothing on disk to
               refit. Said here rather than left to a failed run. -->
          <small
            v-if="opt.name === REUSE_FLAG && !reusable"
            class="hint"
            data-testid="emu-reuse-unavailable"
          >
            Train an emulator first — reuse refits samples a previous run simulated.
          </small>
          <small
            v-else-if="opt.name === REUSE_FLAG && reuseOn"
            class="hint"
            data-testid="emu-reuse-on"
          >
            Reusing the saved design: no simulations are run, so the design settings
            below are ignored. The fit settings still apply.
          </small>
        </template>
      </template>
    </SettingsSections>
  </div>
  <!-- What acts on the settings (the panel's Train button), given whether Cores is invalid
       and the settings, as they are at this render. -->
  <slot :cores-invalid="coresInvalid" :build-settings="buildSettings" />
</template>

<style scoped>
.cal-form {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 0.15rem;
  font-size: 0.8rem;
}
.field.checkbox {
  flex-direction: row;
  align-items: center;
  gap: 0.4rem;
}
/* A setting circulatory_autogen will ignore on this run, or one it cannot accept
   yet: greyed so the form says what the run will actually do. */
.field.opt-off {
  opacity: 0.5;
}
.hint,
.cores-invalid {
  font-size: 0.72rem;
  opacity: 0.8;
}

.emu-stages {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  padding: 0.6rem 0.75rem;
  border: 1px solid var(--p-content-border-color, #d4d4d8);
  border-radius: 6px;
}
.emu-stages-title {
  font-weight: 600;
  font-size: 0.9rem;
}
.emu-stage-row {
  display: flex;
  align-items: end;
  gap: 0.75rem;
  flex-wrap: wrap;
}
.emu-stage-label {
  min-width: 4.5rem;
  font-variant-numeric: tabular-nums;
  padding-bottom: 0.4rem;
}
</style>
