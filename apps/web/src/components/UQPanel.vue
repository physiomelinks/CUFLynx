<script setup>
import { ref, watch, nextTick, computed } from 'vue'
import Button from 'primevue/button'
import RunSplitButton from './RunSplitButton.vue'
import UQSettingsForm from './UQSettingsForm.vue'

const props = defineProps({
  // the workflow step open for editing whose settings this panel shows, or null (RunSplitButton)
  step: { type: String, default: null },
  writeCalibratedDefault: { type: Boolean, default: false },
  defaults: { type: Object, default: () => ({}) },
  canRun: { type: Boolean, default: false },
  lines: { type: Array, default: () => [] },
  state: { type: String, default: 'idle' },
  // The workflow step this panel's UQ is running as, while another step's tab is open.
  runningElsewhere: { type: String, default: null },
  error: { type: String, default: '' },
  // False when no MPI launcher is available: cores>1 would silently run on one
  // core, so mark the Cores field invalid and block the run until it's set to 1.
  mpiexecAvailable: { type: Boolean, default: true },
  // The top bar's Cores, which the form's blank Cores stands for.
  globalCores: { type: Number, default: 1 },
})
const emit = defineEmits(['run', 'cancel', 'change'])

// The settings form (UQSettingsForm): the method, CA's uq options, cores, a fresh
// calibration first and DEBUG.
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
      <h2>UQ</h2>
      <span class="cal-state" :data-state="state">{{ state }}</span>
    </header>

    <!-- Surface live settings upward so the pipeline export can capture them. -->
    <UQSettingsForm
      ref="form"
      :defaults="defaults"
      :mpiexec-available="mpiexecAvailable"
      :global-cores="globalCores"
      @change="(s) => emit('change', s)"
    >
      <template #default="{ coresInvalid, buildSettings }">
        <div class="cal-actions">
          <RunSplitButton
            label="Run UQ"
            testid="run-uq"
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
        <p v-if="runningElsewhere" class="hint" data-testid="uq-running-elsewhere">
          The UQ of <strong>{{ runningElsewhere }}</strong> is running: its log and posterior
          are on its tab.
        </p>
        <p v-if="!canRun" class="hint">
          Load a model, an obs_data.json and a params_for_id.json to run UQ.
        </p>
        <p v-else-if="!buildSettings().run_calibration_first" class="hint">
          Reuses the latest completed calibration's best fit — run a calibration first, or
          tick the box above.
        </p>
      </template>
    </UQSettingsForm>
    <p v-if="error" class="cal-error">{{ error }}</p>

    <pre ref="term" class="terminal" data-testid="uq-terminal">{{ lines.join('\n') }}</pre>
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
