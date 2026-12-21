<script setup>
import { ref, computed } from 'vue'
import Button from 'primevue/button'
import RunSplitButton from './RunSplitButton.vue'
import IASettingsForm from './IASettingsForm.vue'
import ReductionSettingsForm from './ReductionSettingsForm.vue'
import { fmtSigFigs } from '../lib/format'

/**
 * The Identifiability tab: which parameters the data can fix.
 *
 * Two sections, both built from circulatory_autogen's descriptors and never from
 * names written here:
 *
 * - **Parameter reduction** (`ANALYSIS_OPTIONS['param_reduction']`): reads a Sobol
 *   run -- an existing one, or one run first -- and keeps the parameters to
 *   calibrate. Each option the backend marked with `methods` is shown only for
 *   those methods, since CA refuses another method's option set to anything but
 *   its default. "Calibrate these" makes the reduced params_for_id the study's.
 * - **Identifiability analysis** (`ANALYSIS_OPTIONS['identifiability_analysis']`):
 *   CA's Laplace approximation or profile likelihood about a best fit, through the
 *   UQ runner's laplace method.
 */
const props = defineProps({
  // the workflow step open for editing whose settings this panel shows, and its kind: a
  // reduction step's goes on Reduce, an identifiability step's on Run (RunSplitButton)
  step: { type: String, default: null },
  stepKind: { type: String, default: null },
  writeCalibratedDefault: { type: Boolean, default: false },
  // GET /api/identifiability/defaults: { param_reduction: {options}, ia_options }
  defaults: { type: Object, default: () => ({}) },
  sobolRuns: { type: Array, default: () => [] },
  canRun: { type: Boolean, default: false },
  // Parameter reduction job
  reductionState: { type: String, default: 'idle' },
  reductionLines: { type: Array, default: () => [] },
  reductionError: { type: String, default: '' },
  reduction: { type: Object, default: null },
  // Identifiability analysis job
  iaState: { type: String, default: 'idle' },
  iaLines: { type: Array, default: () => [] },
  iaError: { type: String, default: '' },
  iaParams: { type: Array, default: () => [] },
  iaProfiles: { type: Array, default: null },
})
const emit = defineEmits([
  'run-reduction',
  'cancel-reduction',
  'refresh-runs',
  'run-ia',
  'cancel-ia',
])

// ---- parameter reduction (ReductionSettingsForm) -------------------------------
const reductionForm = ref(null)
const reductionAvailable = computed(() => (props.defaults.param_reduction?.options ?? []).length > 0)
const reductionRunning = computed(() => props.reductionState === 'running')
const canReduce = computed(
  () => props.canRun && reductionAvailable.value && !reductionRunning.value
    && !!reductionForm.value?.ready,
)

const reductionStep = computed(() => (props.stepKind === 'reduction' ? props.step : null))
const iaStep = computed(() => (props.stepKind === 'identifiability' ? props.step : null))

function onRunReduction(which = null) {
  if (!canReduce.value) return
  emit('run-reduction', reductionForm.value.buildSettings(), which)
}

function fmt(v, digits = 3) {
  return typeof v === 'number' && Number.isFinite(v) ? fmtSigFigs(v, digits) : '—'
}

// ---- identifiability analysis (IASettingsForm) ---------------------------------
const iaForm = ref(null)
const iaRunning = computed(() => props.iaState === 'running')

function onRunIA(which = null) {
  if (!props.canRun || iaRunning.value) return
  emit('run-ia', iaForm.value.buildSettings(), which)
}

/**
 * Fill the panel from a workflow step's settings (lib/workflowTarget panelSettings), when
 * an identifiability or reduction step is clicked in the Workflow view.
 */
function applySettings(values) {
  iaForm.value?.applySettings(values)
  reductionForm.value?.applySettings(values)
}
/** The settings the step of `kind` would get from this panel now. */
function currentSettings(kind) {
  return (kind === 'reduction' ? reductionForm : iaForm).value?.buildSettings()
}
defineExpose({ applySettings, currentSettings })

function ciBound(profile, side) {
  const v = profile.ci_95?.[side]
  return v === null || v === undefined ? 'unbounded' : fmt(v)
}
</script>

<template>
  <section class="calibration-panel">
    <header class="cal-header">
      <h2>Identifiability</h2>
      <span class="cal-state" :data-state="reductionState">{{ reductionState }}</span>
    </header>

    <!-- ---------------- Parameter reduction ---------------- -->
    <h3 class="section-title">Parameter reduction</h3>
    <p v-if="!reductionAvailable" class="hint" data-testid="pr-unavailable">
      This circulatory_autogen has no parameter reduction.
    </p>
    <div v-else class="cal-form" data-testid="pr-settings">
      <ReductionSettingsForm
        ref="reductionForm"
        :defaults="defaults"
        :sobol-runs="sobolRuns"
        @refresh-runs="emit('refresh-runs')"
      />
      <div class="cal-actions">
        <RunSplitButton label="Reduce" testid="pr-run" :disabled="!canReduce" :step="reductionStep"
                        :write-calibrated-default="writeCalibratedDefault" @run="onRunReduction" />
        <Button v-if="reductionRunning" label="Cancel" icon="pi pi-times" severity="danger"
                size="small" text @click="emit('cancel-reduction')" />
      </div>
      <p v-if="!canRun" class="hint">
        Load a model, an obs_data.json and a params_for_id.json first.
      </p>
      <p v-if="reductionError" class="cal-error" data-testid="pr-error">{{ reductionError }}</p>
      <pre v-if="reductionLines.length" class="terminal" data-testid="pr-terminal">{{
        reductionLines.join('\n') }}</pre>
    </div>

    <p v-if="reduction" class="hint" data-testid="pr-results-moved">
      The reduction's results are in the Analysis tab (Parameter reduction).
    </p>

    <!-- ---------------- Identifiability analysis ---------------- -->
    <h3 class="section-title">Identifiability analysis</h3>
    <div class="cal-form" data-testid="ia-settings">
      <IASettingsForm ref="iaForm" :defaults="defaults" />
      <div class="cal-actions">
        <RunSplitButton label="Run" testid="ia-run" :disabled="!canRun || iaRunning" :step="iaStep"
                        :write-calibrated-default="writeCalibratedDefault" @run="onRunIA" />
        <Button v-if="iaRunning" label="Cancel" icon="pi pi-times" severity="danger"
                size="small" text @click="emit('cancel-ia')" />
        <span class="cal-state" :data-state="iaState">{{ iaState }}</span>
      </div>
      <p v-if="iaError" class="cal-error" data-testid="ia-error">{{ iaError }}</p>
      <pre v-if="iaLines.length" class="terminal" data-testid="ia-terminal">{{
        iaLines.join('\n') }}</pre>
    </div>

    <div v-if="iaProfiles" class="results" data-testid="ia-profiles">
      <h4>Profile likelihood: 95% intervals</h4>
      <table class="tbl">
        <thead><tr><th>Parameter</th><th>Best</th><th>Lower</th><th>Upper</th></tr></thead>
        <tbody>
          <tr v-for="p in iaProfiles" :key="p.param_name">
            <td>{{ p.param_name }}</td>
            <td>{{ fmt(p.best_val) }}</td>
            <td>{{ ciBound(p, 'lower') }}</td>
            <td>{{ ciBound(p, 'upper') }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else-if="iaParams.length" class="results" data-testid="ia-laplace">
      <h4 title="Gaussian approximation about the best fit">Laplace: posterior</h4>
      <table class="tbl">
        <thead>
          <tr><th>Parameter</th><th>Mean</th><th>Std</th><th>Std / |mean|</th></tr>
        </thead>
        <tbody>
          <tr v-for="p in iaParams" :key="p.qname">
            <td>{{ p.qname }}</td>
            <td>{{ fmt(p.mean) }}</td>
            <td>{{ fmt(p.std) }}</td>
            <td>{{ p.mean && p.std != null ? fmt(p.std / Math.abs(p.mean)) : '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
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
.section-title {
  margin: 0.4rem 0 0;
  font-size: 0.9rem;
}
.results h4 {
  margin: 0.4rem 0 0.2rem;
  font-size: 0.8rem;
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
.cal-form {
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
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
.tbl {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.75rem;
}
.tbl th,
.tbl td {
  text-align: left;
  padding: 0.1rem 0.3rem;
  border-bottom: 1px solid rgba(128, 128, 128, 0.25);
}
.heatmap {
  max-width: 100%;
  margin-top: 0.4rem;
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
/* a long qname wraps, so every column fits the panel */
.tbl {
  width: 100%;
}
.tbl td:first-child {
  overflow-wrap: anywhere;
}
</style>
