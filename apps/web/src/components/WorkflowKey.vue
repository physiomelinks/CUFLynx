<script setup>
/**
 * The Workflow view's colour key, a small card in the chart's bottom-left corner
 * (WorkflowDiagram's `overlay` slot), so it covers no strip of the chart. It names only the
 * categories the chart draws (WorkflowDiagram's `key` event); how to use the chart is behind
 * its "?".
 */
import { computed } from 'vue'

const props = defineProps({
  // the categories on the chart: cal, hand, chosen, measured, ... (WorkflowDiagram classOf)
  present: { type: Array, default: () => [] },
})

const CATEGORIES = [
  ['cal', 'calibrated: an optimiser fitted it'],
  ['hand', 'set by hand'],
  ['chosen', 'parameters to calibrate, chosen by hand'],
  ['measured', 'measured: from a cited source'],
  ['derived', 'derived from data'],
  ['analysis', 'analysis'],
  ['surrogate', 'surrogate'],
  ['tocal', 'to be calibrated'],
  ['inherited', 'inherited: from the model'],
  ['unrecorded', 'origin not recorded'],
  ['failed', 'failed: its last run did not finish'],
  ['tab', '✎ updated when you run from the open tab'],
  ['next', '+ where a new step lands'],
]
const shown = computed(() => CATEGORIES.filter(([k]) => props.present.includes(k)))
</script>

<template>
  <footer v-if="shown.length" class="wf-foot" data-testid="workflow-key">
    <div class="wf-key" aria-label="Colour key">
      <span v-for="[k, words] in shown" :key="k" :class="['k', k]" :data-testid="`workflow-key-${k}`">{{ words }}</span>
    </div>
  </footer>
</template>

<style scoped>
.wf-foot {
  /* the chart's colours (WorkflowDiagram's .wf-chart-wrap) */
  --cal: #2f6fde;
  --hand: #c8372d;
  --chosen: #e8912d;
  --analysis: #6b7680;
  --surrogate: #8a4fd6;
  --inherited: #8b949c;
  --measured: #2f9e5b;
  --derived: #2a9d9f;
  padding: 0.3rem 0.55rem;
  border: 1px solid var(--p-content-border-color, #444);
  border-radius: 6px;
  background: color-mix(in srgb, var(--p-content-background, #1e1e1e) 85%, transparent);
  box-shadow: 0 2px 8px rgb(0 0 0 / 15%);
}
.wf-key {
  display: flex;
  flex-wrap: wrap;
  gap: 0.2rem 0.8rem;
  margin-top: 0;
  font-size: 0.7rem;
}
.wf-key .k::before {
  content: '';
  display: inline-block;
  width: 10px;
  height: 10px;
  margin-right: 0.35rem;
  border: 2px solid var(--analysis);
  border-radius: 2px;
  vertical-align: -1px;
}
.wf-key .cal::before { border-color: var(--cal); }
.wf-key .hand::before { border-color: var(--hand); }
.wf-key .chosen::before { border-color: var(--chosen); }
.wf-key .surrogate::before { border-color: var(--surrogate); }
.wf-key .measured::before { border-color: var(--measured); }
.wf-key .inherited::before { border: 2px dashed var(--inherited); }
.wf-key .derived::before { border-color: var(--derived); }
.wf-key .unrecorded::before { border: 2px dotted var(--hand); }
.wf-key .tocal::before { border-color: var(--inherited); }
.wf-key .tab::before,
.wf-key .next::before { display: none; }
.wf-key .tab,
.wf-key .next {
  padding: 0 0.35rem;
  border-radius: 999px;
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 30%, transparent);
}
.wf-key .failed::before { border: none; border-radius: 50%; background: #e84a5f; }
</style>
