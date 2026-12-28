<script setup>
import { ref, watch, nextTick, computed } from 'vue'
import Button from 'primevue/button'
import RunSplitButton from './RunSplitButton.vue'
import CalibrationSettingsForm from './CalibrationSettingsForm.vue'

const props = defineProps({
  // the workflow step open for editing whose settings this panel shows, or null (RunSplitButton)
  step: { type: String, default: null },
  writeCalibratedDefault: { type: Boolean, default: false },
  defaults: { type: Object, default: () => ({}) },
  canRun: { type: Boolean, default: false },
  lines: { type: Array, default: () => [] },
  state: { type: String, default: 'idle' },
  // The workflow step this panel's calibration is running as, while another step's tab is open.
  runningElsewhere: { type: String, default: null },
  cost: { type: Number, default: null },
  error: { type: String, default: '' },
  // URL to download the calibrated CellML saved on finish, or null (issue #114).
  calibratedModelUrl: { type: String, default: null },
  adAvailable: { type: Boolean, default: false },
  // Gradient sources available for the current model (FD / AD / FSA), from the
  // backend's /api/config -> gradient_sources.
  gradientSources: { type: Array, default: () => [] },
  // False when no MPI launcher is available: cores>1 would silently run on one
  // core, so mark the Cores field invalid and block the run until it's set to 1.
  mpiexecAvailable: { type: Boolean, default: true },
  // The top bar's Cores, which the form's blank Cores stands for.
  globalCores: { type: Number, default: 1 },
  // The workflow step this run makes or changes takes its parameters from a reduction (an
  // orange box): {from, parameters}, parameters null when its run finds them; else null.
  fits: { type: Object, default: null },
})
const short = (name) => String(name).split('/').pop()
const emit = defineEmits(['run', 'cancel', 'change'])

// The settings form (CalibrationSettingsForm): the method, CA's options for it, the
// gradient source, the start point, cores and DEBUG. Its state is read through here as the
// panel's own (settings, optionValues), as callers did before the form was its own component.
const form = ref(null)
const settings = computed(() => form.value?.settings)
const optionValues = computed(() => form.value?.optionValues)

/** Fill the form from a workflow step's settings (lib/workflowTarget panelSettings). */
function applySettings(values) {
  form.value?.applySettings(values)
}
defineExpose({ applySettings, currentSettings: () => form.value?.buildSettings() })

const running = computed(() => props.state === 'running' || !!props.runningElsewhere)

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
      <h2>Calibration</h2>
      <span class="cal-state" :data-state="state">{{ state }}</span>
    </header>

    <p v-if="fits" class="cal-fits" data-testid="cal-fits">
      <template v-if="fits.parameters?.length">
        Fits only
        <code v-for="(p, i) in fits.parameters" :key="p" :title="p">{{ short(p) }}<template v-if="i < fits.parameters.length - 1">, </template></code>,
        the parameters chosen in <strong>{{ fits.from }}</strong>.
      </template>
      <template v-else>Fits the parameters <strong>{{ fits.from }}</strong> keeps.</template>
    </p>

    <!-- Surface live settings upward so other panels (e.g. sensitivity "run calibration
         first") reuse the user's calibration configuration. -->
    <CalibrationSettingsForm
      ref="form"
      :defaults="defaults"
      :ad-available="adAvailable"
      :gradient-sources="gradientSources"
      :mpiexec-available="mpiexecAvailable"
      :global-cores="globalCores"
      @change="(s) => emit('change', s)"
    >
      <template #default="{ coresInvalid, buildSettings }">
        <div class="cal-actions">
          <RunSplitButton
            label="Run calibration"
            testid="run-calibration"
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
          <span v-if="cost != null" class="cal-cost">cost: {{ cost.toPrecision(4) }}</span>
        </div>
      </template>
    </CalibrationSettingsForm>

    <p v-if="runningElsewhere" class="hint" data-testid="cal-running-elsewhere">
      The calibration of <strong>{{ runningElsewhere }}</strong> is running: its log, cost and
      curves are on its tab.
    </p>
    <p v-if="state === 'done' && calibratedModelUrl" class="cal-download">
      <a :href="calibratedModelUrl" download data-testid="cal-download-model">
        <i class="pi pi-download" /> Download calibrated model
      </a>
    </p>
    <p v-if="!canRun" class="hint">
      Load a model, an obs_data.json and a params_for_id.json to calibrate.
    </p>
    <p v-if="error" class="cal-error">{{ error }}</p>

    <pre ref="term" class="terminal" data-testid="cal-terminal">{{ lines.join('\n') }}</pre>
  </section>
</template>

<style scoped>
.calibration-panel {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  padding: 0.6rem 0.75rem;
}
.cal-fits {
  margin: 0;
  padding: 0.3rem 0.5rem;
  border-left: 3px solid #e8912d;
  font-size: 0.85rem;
}
.cal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.cal-state {
  font-size: 0.7rem;
  text-transform: uppercase;
  opacity: 0.7;
}
.cal-state[data-state='running'] {
  color: #ffc000;
}
.cal-state[data-state='done'] {
  color: #70ad47;
}
.cal-state[data-state='error'] {
  color: #e84a5f;
}
.cal-actions {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.cal-cost {
  font-size: 0.8rem;
  color: #70ad47;
}
.cal-download {
  font-size: 0.8rem;
  margin: 0.4rem 0 0;
}
.cal-download a {
  color: var(--p-primary-color, #5b9bd5);
  text-decoration: none;
}
.cal-download a:hover {
  text-decoration: underline;
}
.hint,
.cal-error {
  font-size: 0.75rem;
  opacity: 0.7;
  margin: 0;
}
.cal-error {
  color: #e84a5f;
  opacity: 1;
}
.terminal {
  margin: 0.25rem 0 0;
  background: #0c0c0c;
  color: #cfcfcf;
  font-family: ui-monospace, monospace;
  font-size: 0.72rem;
  line-height: 1.25;
  padding: 0.4rem 0.5rem;
  border-radius: 4px;
  height: 140px;
  overflow-y: auto;
  white-space: pre-wrap;
}
</style>
