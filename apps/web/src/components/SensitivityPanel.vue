<script setup>
import { ref, watch, nextTick, computed } from 'vue'
import Button from 'primevue/button'
import RunSplitButton from './RunSplitButton.vue'
import SensitivitySettingsForm from './SensitivitySettingsForm.vue'

const props = defineProps({
  // the workflow step open for editing whose settings this panel shows, or null (RunSplitButton)
  step: { type: String, default: null },
  writeCalibratedDefault: { type: Boolean, default: false },
  defaults: { type: Object, default: () => ({}) },
  canRun: { type: Boolean, default: false },
  lines: { type: Array, default: () => [] },
  state: { type: String, default: 'idle' },
  // The workflow step this panel's sensitivity analysis is running as, while another step's tab is open.
  runningElsewhere: { type: String, default: null },
  error: { type: String, default: '' },
  // AD gradients are only valid for casadi_python + all-differentiable ops
  // (set in the Settings popup). Gates the AD gradient-source option.
  adAvailable: { type: Boolean, default: false },
  // Gradient sources (FD / AD / FSA) for the current model, from GET /api/config ->
  // gradient_sources (see SensitivitySettingsForm).
  gradientSources: { type: Array, default: () => [] },
  // False when no MPI launcher is available for the current interpreter: Cores>1 is
  // marked invalid and the run is blocked until it's set back to 1.
  mpiexecAvailable: { type: Boolean, default: true },
  // The top bar's Cores, which the form's blank Cores stands for.
  globalCores: { type: Number, default: 1 },
  // How many of the obs_data's prediction_items carry an operation -- the ones
  // "Include prediction items" can turn into features. 0 disables the box.
  predictionFeatureCount: { type: Number, default: 0 },
})
const emit = defineEmits(['run', 'cancel', 'change'])

// The settings form (SensitivitySettingsForm): the method, CA's Sobol options or the local
// method's fields, prediction items, cores and DEBUG.
const form = ref(null)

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

// Cores>1 without an MPI launcher blocks the run (the form says which, at the render the
// click comes from).
function onRun(coresInvalid, buildSettings, which = null) {
  if (coresInvalid) return
  emit('run', buildSettings(), which)
}
</script>

<template>
  <section class="calibration-panel">
    <header class="cal-header">
      <h2>Sensitivity</h2>
      <span class="cal-state" :data-state="state">{{ state }}</span>
    </header>

    <!-- Surface live settings upward so the pipeline export can capture them. -->
    <SensitivitySettingsForm
      ref="form"
      :defaults="defaults"
      :ad-available="adAvailable"
      :gradient-sources="gradientSources"
      :mpiexec-available="mpiexecAvailable"
      :global-cores="globalCores"
      :prediction-feature-count="predictionFeatureCount"
      @change="(s) => emit('change', s)"
    >
      <template #default="{ coresInvalid, buildSettings }">
        <div class="cal-actions">
          <RunSplitButton
            label="Run sensitivity"
            testid="run-sensitivity"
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
    </SensitivitySettingsForm>
    <p v-if="runningElsewhere" class="hint" data-testid="sa-running-elsewhere">
      The sensitivity analysis of <strong>{{ runningElsewhere }}</strong> is running: its
      log and results are on its tab.
    </p>
    <p v-if="!canRun" class="hint">
      Load a model, an obs_data.json and a params_for_id.json to run a sensitivity
      analysis.
    </p>
    <p v-if="error" class="cal-error">{{ error }}</p>

    <pre ref="term" class="terminal" data-testid="sa-terminal">{{ lines.join('\n') }}</pre>
  </section>
</template>

<style scoped>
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
