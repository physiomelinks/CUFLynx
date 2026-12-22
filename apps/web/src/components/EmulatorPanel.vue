<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import Button from 'primevue/button'
import RunSplitButton from './RunSplitButton.vue'
import Checkbox from 'primevue/checkbox'
import EmulatorBundleDialog from './EmulatorBundleDialog.vue'
import EmulatorSettingsForm from './EmulatorSettingsForm.vue'
import { EXTERNAL_PYTHON_INSTALL_URL } from '../lib/examples'
import { fmtSigFigs } from '../lib/format'
import RomSection from './RomSection.vue'

/**
 * Train a surrogate of the model's scalar observable features, then run the
 * other analyses on it (circulatory_autogen #333).
 *
 * Two steps, two controls, deliberately separate: **Train** fits an emulator
 * against the solver, and the **Use the emulator** tick box makes sensitivity,
 * calibration and UQ evaluate it instead. They are independent because training
 * once and using it across many runs is the normal shape — and because the
 * comparison the tick box enables (emulator beside model on the parameter plots)
 * is worth having without retraining.
 *
 * The settings form (EmulatorSettingsForm) is built from CA's ANALYSIS_OPTIONS['emulation']
 * schema, so a new emulator option in CA appears here without a change to this file.
 */
const props = defineProps({
  // the workflow step open for editing whose settings this panel shows, or null (RunSplitButton)
  step: { type: String, default: null },
  writeCalibratedDefault: { type: Boolean, default: false },
  defaults: { type: Object, default: () => ({}) },
  canRun: { type: Boolean, default: false },
  lines: { type: Array, default: () => [] },
  state: { type: String, default: 'idle' },
  error: { type: String, default: '' },
  mpiexecAvailable: { type: Boolean, default: true },
  // The top bar's Cores, which the form's blank Cores stands for.
  globalCores: { type: Number, default: 1 },
  /** CA's emulator_metadata.json for the trained emulator, or null. */
  metadata: { type: Object, default: null },
  /** Per-feature {label, r2, rmse} rows derived from it. */
  features: { type: Array, default: () => [] },
  /**
   * Whether the emulator directory holds both CA's metadata and the training
   * samples it saved — the two files `emulator_settings.reuse_samples` needs.
   */
  reusable: { type: Boolean, default: false },
  /**
   * Every bundle this study could be read with. More than one means a choice has
   * to be made rather than derived -- see EmulatorBundleDialog.
   */
  choices: { type: Array, default: () => [] },
  /** Directory of the bundle on screen. */
  emulatorDir: { type: String, default: '' },
  /** Whether that bundle is an explicit pick rather than the fallback. */
  chosen: { type: Boolean, default: false },
  /** v-model for the "use the emulator" tick box. */
  modelValue: { type: Boolean, default: false },
  /**
   * How many of the obs_data's prediction_items carry an operation -- the ones
   * "Include prediction items" can add as emulated features. 0 disables the box.
   */
  predictionFeatureCount: { type: Number, default: 0 },
})
const emit = defineEmits(['run', 'cancel', 'change', 'update:modelValue', 'select-bundle'])

// The training settings form (EmulatorSettingsForm): CA's emulation options, the sampling
// stages, include prediction items, cores and DEBUG. Its state is read through here as the
// panel's own (settings, optionValues, stageMethods), as callers did before the form was its
// own component.
const form = ref(null)
const settings = computed(() => form.value?.settings)
const optionValues = computed(() => form.value?.optionValues)
const stageMethods = computed(() => form.value?.stageMethods)

/** Fill the form from a workflow step's settings (lib/workflowTarget panelSettings). */
function applySettings(values) {
  form.value?.applySettings(values)
}
defineExpose({ applySettings, currentSettings: () => form.value?.buildSettings() })

const supported = computed(() => props.defaults.supported !== false)

/**
 * Emulation the interpreter cannot do.
 *
 * The backend probes the interpreter that would train (Settings → Python) for
 * `autoemulate` and answers `available` / `unavailable_reason`. When it cannot,
 * this panel shows the reason and *nothing else*: the settings form degrading —
 * the `models` menu silently becoming a text box, because the registry could not
 * be read — looked like a bug rather than like a missing package (#261).
 *
 * A CA that predates the field sends neither key; `available` is then undefined
 * and the panel behaves exactly as it did before.
 */
const available = computed(() => props.defaults.available !== false)
const unavailableReason = computed(() => props.defaults.unavailable_reason || '')
/**
 * The two messages are not both shown. `supported: false` ("this CA has no
 * emulators at all") is the older, vaguer one; a reason names the interpreter
 * and the command, so it wins wherever the backend sent one.
 */
const showUnavailable = computed(
  () => (!available.value || !supported.value) && !!unavailableReason.value,
)
const showUnsupported = computed(() => !supported.value && !showUnavailable.value)

/**
 * Nothing has been loaded yet, so training is blocked on the user regardless of
 * what the environment can do.
 *
 * This leads, because on a fresh app it is both the true blocker and the only
 * step the user can act on. Reported against v0.4.1: opening the tab before
 * loading anything showed only "the emulator options could not be read from
 * circulatory_autogen ... the server log has the import error", which sent
 * someone hunting an import failure in an app that was working — it trained
 * fine once a model was loaded. An environment diagnosis is still worth showing
 * when there is one, but underneath, as context rather than as the instruction.
 */
const needsStudy = computed(() => !props.canRun)

const installUrl = EXTERNAL_PYTHON_INSTALL_URL

/**
 * The reason is a finished sentence written by the backend and is rendered
 * verbatim — except for the install commands inside it, which are meant to be
 * copied, so each is lifted into its own <code> run. The reason may carry more
 * than one (install autoemulate itself, or circulatory_autogen's `[emulation]`
 * extra), and each sits mid-sentence, so the match has to end where the command
 * does: after its arguments, before the prose that follows.
 *
 * `<interpreter> -m` is kept when it is there — which interpreter to install
 * into is the whole point of the message. When the reason names no command at
 * all, the sentence is rendered as plain text.
 */
const INSTALL_RE =
  /(?:\S+\s+-m\s+)?(?:pip|pip3|conda|uv)\s+install(?:\s+(?:"[^"]*"|'[^']*'|[^\s"'(]+))+/g

const reasonParts = computed(() => {
  const text = unavailableReason.value
  if (!text) return []
  const parts = []
  let last = 0
  for (const m of text.matchAll(INSTALL_RE)) {
    let cmd = m[0]
    // Stop at a sentence break: an unquoted argument otherwise runs on into the
    // next sentence, and the command would swallow the prose after it.
    const stop = cmd.search(/\.\s/)
    if (stop !== -1) cmd = cmd.slice(0, stop)
    // A sentence-ending period is punctuation, not part of the command.
    cmd = cmd.replace(/[.,;:\s]+$/, '')
    if (!cmd) continue
    if (m.index > last) parts.push({ text: text.slice(last, m.index), code: false })
    parts.push({ text: cmd, code: true })
    last = m.index + cmd.length
  }
  if (last < text.length) parts.push({ text: text.slice(last), code: false })
  return parts
})

const running = computed(() => props.state === 'running')

const worstR2 = computed(() => props.metadata?.worst_r2 ?? null)

/** Whether there is anything to choose between. One bundle is not a decision. */
const hasChoice = computed(() => (props.choices?.length ?? 0) > 1)
const showBundleDialog = ref(false)
/** The configured refusal threshold, so the panel judges by the same number CA will. */
const minR2 = computed(() => Number(optionValues.value?.min_r2 ?? 0.9))
const belowThreshold = computed(
  () => worstR2.value != null && worstR2.value < minR2.value,
)

function fmt(value, digits = 4) {
  if (value == null || Number.isNaN(Number(value))) return '—'
  return Number(value).toFixed(digits)
}

const trainingBox = computed(() => {
  const meta = props.metadata
  if (!meta) return []
  return (meta.param_entry_labels ?? []).map((label, i) => ({
    label,
    min: meta.param_mins?.[i],
    max: meta.param_maxs?.[i],
  }))
})

const term = ref(null)
watch(
  () => props.lines.length,
  async () => {
    await nextTick()
    if (term.value) term.value.scrollTop = term.value.scrollHeight
  },
)

// cores>1 only runs with an MPI launcher available; otherwise invalid + blocked (the form
// says which, at the render the click comes from).
function onRun(coresInvalid, buildSettings, which = null) {
  if (coresInvalid) return
  emit('run', buildSettings(), which)
}
</script>

<template>
  <section class="calibration-panel">
    <header class="cal-header">
      <h2>Surrogate</h2>
      <span class="cal-state" :data-state="state">{{ state }}</span>
    </header>
    <!-- One subheading per kind of surrogate: Emulator here, Reduced-order model (RomSection) below. -->
    <h3 class="section-title" data-testid="surrogate-emulator-heading">Emulator</h3>

    <!-- Emulation the chosen interpreter cannot do: the explanation, and nothing
         else. No settings, no Train button, no use tick box — every one of them
         would be a control that cannot work, and the degraded form is what read
         as a bug in the first place. -->
    <p v-if="needsStudy" class="hint" data-testid="emu-needs-study">
      Load a model, an obs_data.json and a params_for_id.json to train an emulator.
    </p>

    <div v-if="showUnavailable" class="emu-unavailable" data-testid="emu-unavailable">
      <p class="emu-reason" data-testid="emu-unavailable-reason"><template
        v-for="(p, i) in reasonParts"
        :key="i"
      ><code v-if="p.code" class="emu-install">{{ p.text }}</code><span v-else>{{ p.text }}</span></template></p>
      <p class="hint">
        Until then, sensitivity, calibration and UQ evaluate the solver directly;
        nothing else in the app is affected.
      </p>
      <p class="hint">
        <a :href="installUrl" target="_blank" rel="noopener" data-testid="emu-install-link">
          Installing the model's dependencies
        </a>
        in the External Python tutorial covers which environment this has to go
        into and why.
      </p>
    </div>

    <p v-else-if="showUnsupported" class="hint" data-testid="emu-unsupported">
      This libcuflynx has no emulator support. Update it, or point the CA directory
      (gear icon) at a circulatory_autogen checkout that has emulators.
    </p>

    <template v-else>
      <!-- The use switch. First, because it is what the other tabs read. -->
      <div class="use-row" :class="{ disabled: !metadata }" data-testid="emu-use-row">
        <label class="field checkbox">
          <Checkbox
            :model-value="modelValue"
            :binary="true"
            :disabled="!metadata"
            input-id="use-emulator"
            data-testid="use-emulator"
            @update:model-value="(v) => emit('update:modelValue', v)"
          />
          <span
            title="Sensitivity, calibration and UQ evaluate the trained emulator instead of the solver. The parameter sliders keep using the solver, and draw the emulator's prediction beside it."
          >
            Use the emulator for sensitivity / calibration / UQ
          </span>
        </label>
        <p v-if="!metadata" class="hint" data-testid="emu-none">
          No emulator trained for this study yet.
        </p>
        <p v-else-if="belowThreshold" class="cal-error" data-testid="emu-below-threshold">
          Worst held-out R² is {{ fmt(worstR2) }}, below the min_r2 of {{ minR2 }} —
          circulatory_autogen will refuse to use this emulator. Train it with more
          samples, or lower the threshold if you accept the error.
        </p>
      </div>

      <!--
        Which emulator, when the study holds more than one. Above the numbers
        rather than below, because every number under it belongs to the bundle
        named here and reading them without knowing which is to read them wrong.
      -->
      <div v-if="metadata && hasChoice" class="emu-choice" data-testid="emu-choice">
        <span class="emu-choice-text">
          <strong>{{ (metadata.model_name ?? 'emulator').replace(/^two_phase_/, '') }}</strong>
          <span v-if="!chosen" class="emu-choice-warn">
            — most recent of {{ choices.length }}, not chosen
          </span>
          <span v-else class="emu-choice-of">of {{ choices.length }} trained</span>
        </span>
        <Button
          label="Choose…"
          size="small"
          severity="secondary"
          outlined
          data-testid="emu-choose"
          @click="showBundleDialog = true"
        />
      </div>

      <!-- What was trained: the numbers that decide whether to trust it. -->
      <div v-if="metadata" class="emu-summary" data-testid="emu-summary">
        <table class="emu-table">
          <thead>
            <tr><th>Feature</th><th>held-out R²</th><th>RMSE</th></tr>
          </thead>
          <tbody>
            <tr v-for="f in features" :key="f.label">
              <td class="emu-feature">
                {{ f.label }}
                <span v-if="f.prediction" class="pred-tag" data-testid="emu-prediction-tag" title="A prediction item's feature (include_prediction_items)">prediction</span>
              </td>
              <td :class="{ bad: f.r2 != null && f.r2 < minR2 }">{{ fmt(f.r2) }}</td>
              <td>{{ fmtSigFigs(f.rmse) || '—' }}</td>
            </tr>
          </tbody>
        </table>
        <small class="emu-meta">
          {{ metadata.model_name ?? 'emulator' }} ·
          {{ metadata.design?.num_used ?? metadata.design?.num_train_samples ?? '?' }} samples ·
          {{ metadata.design?.sample_type ?? '?' }} design
        </small>
        <details class="emu-box">
          <summary>Valid parameter range</summary>
          <ul>
            <li v-for="b in trainingBox" :key="b.label">
              {{ b.label }}: {{ fmt(b.min, 4) }} … {{ fmt(b.max, 4) }}
            </li>
          </ul>
          <small>
            Outside this box the emulator is extrapolating with no error estimate;
            circulatory_autogen refuses such a run unless out_of_bounds says otherwise.
          </small>
        </details>
      </div>

      <EmulatorSettingsForm
        ref="form"
        :defaults="defaults"
        :mpiexec-available="mpiexecAvailable"
        :global-cores="globalCores"
        :reusable="reusable"
        :prediction-feature-count="predictionFeatureCount"
        @change="(s) => emit('change', s)"
      >
        <template #default="{ coresInvalid, buildSettings }">
          <div class="cal-actions">
            <RunSplitButton
              :label="metadata ? 'Retrain emulator' : 'Train emulator'"
              testid="train-emulator"
              :disabled="!canRun || running || coresInvalid"
              :step="step"
              :write-calibrated-default="writeCalibratedDefault"
              @run="(which) => onRun(coresInvalid, buildSettings, which)"
            />
            <Button
              v-if="running"
              label="Cancel"
              icon="pi pi-times"
              severity="danger"
              size="small"
              text
              @click="emit('cancel')"
            />
          </div>
        </template>
      </EmulatorSettingsForm>
      <p class="hint">
        Training runs the solver once per sample and is paid up front — worth it for
        Sobol, UQ and repeated calibrations, not for a single run.
      </p>
      <p v-if="error" class="cal-error">{{ error }}</p>

      <pre ref="term" class="terminal" data-testid="emu-terminal">{{ lines.join('\n') }}</pre>
    </template>

    <!-- The second kind of surrogate. Independent of the study loaded above and of emulation being available: a
         reduced-order model is set up by its own file. -->
    <RomSection />
  </section>

    <EmulatorBundleDialog
      v-model:visible="showBundleDialog"
      :choices="choices"
      :current-dir="emulatorDir"
      :chosen="chosen"
      @select="(dir) => emit('select-bundle', dir)"
    />
</template>

<style scoped>
.emu-choice {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin: 0.5rem 0;
  padding: 0.4rem 0.55rem;
  border: 1px solid var(--p-content-border-color, #d4d4d8);
  border-radius: 6px;
}
.emu-choice-text {
  font-size: 0.85rem;
  min-width: 0;
  overflow-wrap: anywhere;
}
.emu-choice-warn {
  color: var(--p-orange-400, #d97706);
}
.emu-choice-of {
  opacity: 0.7;
}
.calibration-panel {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  padding: 0.6rem 0.75rem;
}
.cal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.section-title {
  margin: 0.2rem 0 0;
  font-size: 0.85rem;
  font-weight: 600;
}
.cal-state {
  font-size: 0.7rem;
  text-transform: uppercase;
  opacity: 0.7;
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
.pred-tag {
  margin-left: 0.3rem;
  padding: 0 0.3rem;
  border-radius: 3px;
  font-size: 0.62rem;
  background: var(--p-orange-500, #e08a2c);
  color: #111;
  vertical-align: middle;
}
.use-row {
  border: 1px solid var(--p-content-border-color, #ddd);
  border-radius: 4px;
  padding: 0.4rem 0.5rem;
}
.use-row.disabled {
  opacity: 0.7;
}
/* The same amber the app uses for its other "works, but not this part" states
   (the compiler warning banner, the running dot) — not a new colour. */
.emu-unavailable {
  border: 1px solid var(--p-message-warn-color, #ffc000);
  border-radius: 4px;
  padding: 0.5rem 0.6rem;
}
.emu-reason {
  margin: 0 0 0.4rem;
  font-size: 0.8rem;
  color: var(--p-message-warn-color, #ffc000);
}
/* The command is the actionable half of the sentence, so it is copy-pasteable
   rather than prose. */
.emu-install {
  display: inline-block;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.75rem;
  white-space: pre-wrap;
  word-break: break-all;
  padding: 0 0.2rem;
  border-radius: 3px;
  background: rgba(127, 127, 127, 0.18);
  color: var(--p-text-color, inherit);
}
.emu-summary {
  font-size: 0.75rem;
}
.emu-table {
  width: 100%;
  border-collapse: collapse;
}
.emu-table th,
.emu-table td {
  text-align: left;
  padding: 0.1rem 0.25rem;
  border-bottom: 1px solid var(--p-content-border-color, #eee);
}
.emu-table td.bad {
  color: var(--p-red-500, #d33);
  font-weight: 600;
}
.emu-feature {
  max-width: 12rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.emu-meta {
  opacity: 0.75;
}
.emu-box ul {
  margin: 0.2rem 0;
  padding-left: 1rem;
}
.cal-actions {
  display: flex;
  gap: 0.4rem;
}
.hint {
  font-size: 0.72rem;
  opacity: 0.8;
}
.cal-error {
  font-size: 0.75rem;
  color: var(--p-red-500, #d33);
}
.terminal {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.7rem;
  background: var(--p-content-background, #111);
  color: var(--p-text-color, #ddd);
  padding: 0.4rem;
  border-radius: 4px;
  max-height: 14rem;
  overflow: auto;
  white-space: pre-wrap;
}
</style>
