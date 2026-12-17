<script setup>
/**
 * The Workflow bar above the centre column, the header of the level the Workflow view is at.
 *
 * On the plain study it is one quiet button at the right end, "Workflows", to the chart where
 * one is opened or started: someone not using workflows need not think about them. In the
 * workflows the left is a breadcrumb -- "Workflows", or "Workflow: name" (plain at the chart,
 * a link back to it inside a step), then "› calib-1" and its Details inside a step. It does not
 * name the step the next run changes: the highlighted box on the chart already does, and inside
 * a step a second name would contradict the crumb. The way
 * out is the same button as the way in, at the right end and the same size: "Exit workflows",
 * which also closes a loaded workflow (the column is always in a loaded workflow, so only
 * this leaves it).
 *
 * Why the right end (intentional, user testing 2026-12): the way in and the way out belong in
 * one place, and at the left they mixed into the breadcrumb ("Workflow: name › calib-1
 * Details Close"). At the right they stay apart from it, and on the plain study the bar is a
 * single quiet button, so workflow mode does not ask for a new user's attention. It is one
 * button with two labels, "Workflows" and "Exit workflows", of one fixed width, so it does
 * not change shape from state to state. Keep the
 * chip and the breadcrumb out of the plain study for the same reason.
 */
defineProps({
  name: { type: String, default: '' },
  // Whether a workflow is loaded: then the column is always in it (`level` never null).
  loaded: { type: Boolean, default: false },
  // The level the column is at: null (the plain study), 'chart' or 'step'.
  level: { type: String, default: null },
  // The step the view is inside (its plots, progress and analysis), or null: at the chart.
  step: { type: String, default: null },
  // A shared fit step's parts (the models it fits together) and the one open: each is its
  // own model, with the values the shared fit gave it.
  parts: { type: Array, default: () => [] },
  part: { type: String, default: null },
  // The shared fit's best cost, for the part chips' words.
  sharedCost: { type: Number, default: null },
})
// enter: with no workflow loaded, to the chart (open or start one); leave: from there back
// to the study; back: from inside a step to the chart; details: the step's details
// (WorkflowStepDetail); close: close the loaded workflow
// part: another part of the shared fit step open
const emit = defineEmits(['enter', 'leave', 'back', 'details', 'close', 'part'])

</script>

<template>
  <div class="workflow-bar" data-testid="workflow-bar">
    <div v-if="level" class="wf-nav">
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
      <span v-else class="wf-root" aria-current="page" data-testid="workflow-toggle">
        <i class="pi pi-sitemap" /> {{ loaded ? 'Workflow' : 'Workflows' }}<template v-if="loaded && name">: {{ name }}</template>
      </span>
      <template v-if="step">
        <span class="wf-crumb-sep" aria-hidden="true">›</span>
        <strong class="wf-crumb" data-testid="workflow-crumb-step">{{ step }}</strong>
        <span v-if="parts.length" class="wf-parts" role="tablist" aria-label="The parts it fits together"
              data-testid="workflow-crumb-parts">
          <span class="wf-parts-label">parts</span>
          <button
            v-for="p in parts"
            :key="p"
            type="button"
            role="tab"
            class="wf-part"
            :class="{ on: p === part }"
            :aria-selected="p === part"
            :title="`${p}'s model, data and outputs at the shared fit`"
            :data-testid="`workflow-crumb-part-${p}`"
            @click="p !== part && emit('part', p)"
          >{{ p }}</button>
          <span v-if="sharedCost != null" class="wf-parts-label" data-testid="workflow-crumb-shared-cost"
                title="The cost the shared fit minimised: the mean over every part's observables">
            shared fit cost {{ Number(sharedCost).toPrecision(4) }}</span>
        </span>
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
    </div>
    <button
      v-if="level"
      class="wf-details wf-door"
      type="button"
      :title="loaded ? 'Close this workflow and go back to the study' : 'Leave the workflows for the study'"
      data-testid="workflow-exit"
      @click="emit(loaded ? 'close' : 'leave')"
    >
      <i class="pi pi-arrow-up-left" /> Exit workflows
    </button>
    <button
      v-else
      class="wf-details wf-door"
      type="button"
      :title="loaded ? 'The study\'s workflow, which its runs are steps of: its chart and steps'
        : 'Calibration workflows: open one, or start one'"
      data-testid="workflow-enter"
      @click="emit('enter')"
    >
      <i class="pi pi-sitemap" /> {{ loaded ? 'View workflow' : 'Workflows' }}
    </button>
  </div>
</template>

<style scoped>
.workflow-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.4rem 0.75rem;
  padding: 0.4rem 0.75rem;
  border-bottom: 1px solid var(--p-content-border-color, #444);
  font-size: 0.8rem;
}
/* where you are and what the next run does, on the left */
.wf-nav {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  min-width: 0;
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
.wf-parts { display: inline-flex; align-items: center; gap: 0.25rem; }
.wf-parts-label { color: var(--p-text-muted-color, #999); }
.wf-part {
  padding: 0.05rem 0.5rem;
  border: 1px solid var(--p-content-border-color, #555);
  border-radius: 999px;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.wf-part.on { border-color: var(--p-primary-color, #4f8cff); color: var(--p-primary-color, #4f8cff); font-weight: 600; }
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
  padding: 0.15rem 0.6rem;
  border: 1px solid var(--p-content-border-color, #555);
  border-radius: 4px;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
  white-space: nowrap;
}
/* the way in and the way out: one button at the right end, the same size in every state */
.wf-door {
  margin-left: auto;
  width: 8.5rem;
  justify-content: center;
}
.wf-crumb-sep {
  opacity: 0.6;
}
.wf-model {
  opacity: 0.8;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
</style>
