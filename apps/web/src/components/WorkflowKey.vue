<script setup>
/**
 * The Workflow view's colour key and how to use its chart, at the bottom of the window: below
 * the chart when it is short, kept in sight at the bottom when the view scrolls.
 */
</script>

<template>
  <footer class="wf-foot" data-testid="workflow-key">
    <div class="wf-key" aria-label="Colour key">
      <span class="k cal">calibrated: an optimiser fitted it</span>
      <span class="k hand">set by hand</span>
      <span class="k chosen">parameters to calibrate, chosen by hand</span>
      <span class="k measured">measured: from a cited source</span>
      <span class="k derived">derived from data</span>
      <span class="k analysis">analysis</span>
      <span class="k surrogate">surrogate</span>
      <span class="k tocal">to be calibrated</span>
      <span class="k inherited">inherited: from the model</span>
      <span class="k unrecorded">origin not recorded</span>
      <span class="k failed">failed: its last run did not finish</span>
    </div>
    <p class="wf-help">
      Drag the chart to move along it · Ctrl/⌘ + scroll or the buttons to zoom · click a step to select it ·
      double-click to open it and see its results (Details there changes its settings) · drag a step to move it ·
      drag from a step's right-hand handle onto another to draw an arrow · double-click an arrow to change what
      it passes · the bin deletes it · right-click a step to run, copy, rename or delete it, or empty space in a
      column to add a step · double-click a stage's name to rename it
    </p>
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
  position: sticky;
  bottom: 0;
  margin-top: auto;
  padding: 0.35rem 0 0.4rem;
  border-top: 1px solid var(--p-content-border-color, #444);
  background: var(--p-content-background, #1e1e1e);
  z-index: 5;
}
.wf-key {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem 1rem;
  margin-top: 0;
  font-size: 0.68rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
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
.wf-key .failed::before { border: none; border-radius: 50%; background: #e84a5f; }
.wf-help {
  margin: 0.3rem 0 0;
  font-size: 0.75rem;
  opacity: 0.7;
}
</style>
