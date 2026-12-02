<script setup>
/**
 * The Workflow bar above the plots, the header of the level the Workflow view is at: the
 * workflow's name (click to open the Workflow view's chart, or to leave it) and, inside a
 * step, the breadcrumb "← Workflow › calib-1" (back to the chart) and its Details; then what
 * the next run does -- "[Editing] sglt1", or that it adds a step, or starts a
 * workflow. Kept to that, so where the next run goes can be read at a glance; the steps
 * themselves are in the Workflow view's chart.
 */
const props = defineProps({
  name: { type: String, default: '' },
  // Whether the Workflow view is dropped down.
  open: { type: Boolean, default: false },
  // The step the view is inside (its plots, progress and analysis), or null: at the chart.
  step: { type: String, default: null },
  // What the next run from the open panel is (lib/workflowTarget modeSummary):
  // {mode: 'new_workflow' | 'new_step' | 'edit', step, text}.
  summary: { type: Object, default: null },
})
// toggle: open or leave the chart; back: from inside a step to the chart; details: the
// step's details (WorkflowStepDetail)
const emit = defineEmits(['toggle', 'back', 'details'])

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
      class="wf-toggle open"
      type="button"
      title="Back to the workflow's chart"
      data-testid="workflow-toggle"
      @click="emit('back')"
    >
      <i class="pi pi-arrow-left" /> Workflow<template v-if="name">: {{ name }}</template>
    </button>
    <button
      v-else
      class="wf-toggle"
      :class="{ open }"
      type="button"
      :title="open ? 'Leave the Workflow view' : 'Show the Workflow view: its steps, to change, reorder or delete'"
      data-testid="workflow-toggle"
      @click="emit('toggle')"
    >
      <i class="pi pi-sitemap" /> Workflow<template v-if="name">: {{ name }}</template>
      <i :class="open ? 'pi pi-chevron-up' : 'pi pi-chevron-down'" />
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
}
.wf-crumb-sep {
  opacity: 0.6;
}
.wf-toggle.open {
  border-color: var(--p-primary-color, #4f8cff);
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
