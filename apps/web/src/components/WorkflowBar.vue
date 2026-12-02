<script setup>
/**
 * The Workflow bar above the centre column, the header of the level the Workflow view is at.
 *
 * With a workflow loaded the column is always in it, so the bar is a breadcrumb, not a
 * toggle: "Workflow: name" (plain at the chart, a link back to it inside a step), then
 * "› calib-1" and its Details inside a step, and Close workflow at the right end, which
 * closes the workflow and returns to the plain study. With none loaded it is one entry,
 * "Workflows: open or start one", to the chart where one is opened or started, and from
 * there "Back to the study". Then what the next run does -- "[Editing] sglt1", or that it
 * adds a step, or starts a workflow.
 */
const props = defineProps({
  name: { type: String, default: '' },
  // Whether a workflow is loaded: then the column is always in it (`level` never null).
  loaded: { type: Boolean, default: false },
  // The level the column is at: null (the plain study), 'chart' or 'step'.
  level: { type: String, default: null },
  // The step the view is inside (its plots, progress and analysis), or null: at the chart.
  step: { type: String, default: null },
  // What the next run from the open panel is (lib/workflowTarget modeSummary):
  // {mode: 'new_workflow' | 'new_step' | 'edit', step, text}.
  summary: { type: Object, default: null },
})
// enter: with no workflow loaded, to the chart (open or start one); leave: from there back
// to the study; back: from inside a step to the chart; details: the step's details
// (WorkflowStepDetail); close: close the loaded workflow
const emit = defineEmits(['enter', 'leave', 'back', 'details', 'close'])

// the chip says what the next run does; the step it changes follows it: "[Editing] sglt1"
function chip(summary) {
  if (!summary) return ''
  if (summary.mode === 'edit') return 'Editing'
  return summary.mode === 'new_step' ? 'New step' : 'New workflow'
}
</script>

<template>
  <div class="workflow-bar" data-testid="workflow-bar">
    <button
      v-if="step"
      class="wf-toggle wf-root-link"
      type="button"
      title="Back to the workflow's chart"
      data-testid="workflow-toggle"
      @click="emit('back')"
    >
      <i class="pi pi-sitemap" /> Workflow<template v-if="name">: {{ name }}</template>
    </button>
    <span
      v-else-if="level"
      class="wf-root"
      aria-current="page"
      data-testid="workflow-toggle"
    >
      <i class="pi pi-sitemap" /> {{ loaded ? 'Workflow' : 'Workflows' }}<template v-if="loaded && name">: {{ name }}</template>
    </span>
    <button
      v-else
      class="wf-toggle"
      type="button"
      title="The workflows of this working dir: open one, or start one"
      data-testid="workflow-toggle"
      @click="emit('enter')"
    >
      <i class="pi pi-sitemap" /> Workflows: open or start one
    </button>
    <template v-if="step">
      <span class="wf-crumb-sep" aria-hidden="true">›</span>
      <strong class="wf-crumb" data-testid="workflow-crumb-step">{{ step }}</strong>
      <button
        class="wf-details"
        type="button"
        title="This step's details: its settings, inputs and result"
        data-testid="workflow-step-details"
        @click="emit('details')"
      >
        <i class="pi pi-info-circle" /> Details
      </button>
    </template>
    <button
      v-if="level && !loaded"
      class="wf-details"
      type="button"
      title="Leave the workflows for the study"
      data-testid="workflow-leave"
      @click="emit('leave')"
    >
      <i class="pi pi-arrow-left" /> Back to the study
    </button>
    <span
      v-if="props.summary"
      class="wf-mode"
      :title="props.summary.text"
      data-testid="workflow-mode"
      :data-mode="props.summary.mode"
    >{{ chip(props.summary) }}</span>
    <strong
      v-if="props.summary?.step && props.summary.mode !== 'new_workflow'"
      class="wf-step"
      data-testid="workflow-mode-step"
    >{{ props.summary.step }}</strong>
    <button
      v-if="loaded"
      class="wf-details wf-close"
      type="button"
      title="Close this workflow and go back to the study"
      data-testid="workflow-close"
      @click="emit('close')"
    >
      <i class="pi pi-times" /> Close workflow
    </button>
  </div>
</template>

<style scoped>
.workflow-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  padding: 0.3rem 0.5rem;
  border-bottom: 1px solid var(--p-content-border-color, #444);
  font-size: 0.8rem;
}
.wf-toggle {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.15rem 0.55rem;
  border: 1px solid var(--p-content-border-color, #555);
  border-radius: 4px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
/* the root crumb inside a step: a link back to the chart */
.wf-root-link {
  border-color: transparent;
  padding-left: 0;
  color: var(--p-primary-color, #4f8cff);
}
.wf-root-link:hover {
  text-decoration: underline;
}
/* the root crumb at the chart: where you are, so plain text */
.wf-root {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.15rem 0;
  font-weight: 600;
  white-space: nowrap;
}
.wf-details {
  display: inline-flex;
  align-items: center;
  gap: 0.25rem;
  padding: 0.1rem 0.45rem;
  border: 1px solid var(--p-content-border-color, #555);
  border-radius: 4px;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
  white-space: nowrap;
}
.wf-close {
  margin-left: auto;
}
.wf-crumb-sep {
  opacity: 0.6;
}
.wf-mode {
  padding: 0.1rem 0.5rem;
  border-radius: 999px;
  font-weight: 600;
  white-space: nowrap;
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 28%, transparent);
}
.wf-model {
  opacity: 0.8;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
</style>
