<script setup>
/**
 * The workflow's mini map, shown inside a step: one dot per step, in the chart's columns
 * (layoutSteps; the steps after the target, stepsAfterTarget, in columns of their own), each
 * column headed "Stage 1", "Stage 2", ... or "Outputs", with its kind when its steps share
 * one. A dot is coloured by its run state as the chart boxes' dot is, and is named beside it
 * when its column has room (the step open always is). Clicking a dot moves to that step.
 * Presentation only.
 */
import { computed } from 'vue'
import { layoutSteps, stepsAfterTarget } from '../lib/workflowTarget'

const props = defineProps({
  // the workflow file's steps
  steps: { type: Array, default: () => [] },
  // {step id: 'done' | 'stale' | 'running' | 'queued' | 'failed' | 'not_run' | 'cancelled'}
  states: { type: Object, default: () => ({}) },
  // the step open, highlighted
  current: { type: String, default: null },
  // the chart's layout (describe's `layout`: positions, links), so the columns match it
  layout: { type: Object, default: null },
})
const emit = defineEmits(['open'])

// a column with more steps than this names only the step open beside its dot (the rest in
// their tooltips) and puts its dots in rows, so the strip stays compact
const NAMED_UP_TO = 5

// The key at the strip's end, in the chart dot's colours.
const LEGEND = [['running', 'running'], ['done', 'done'], ['failed', 'failed'], ['not_run', 'not run']]

function columnsOf(steps) {
  const positions = props.layout?.positions ?? {}
  const placed = layoutSteps(steps, positions, props.layout?.links ?? [])
  const cols = []
  for (const s of steps) {
    const at = placed[s.id]
    if (!at) continue
    ;(cols[at.col] ??= []).push([at.row, s])
  }
  return cols.filter(Boolean).map((c) => c.sort((a, b) => a[0] - b[0]).map(([, s]) => s))
}

const kindOf = (s) => s.kind ?? 'calibration'

// [{label, steps, named}, ...]: each column, left to right, with its heading
const columns = computed(() => {
  const after = stepsAfterTarget(props.steps, props.layout?.links ?? [])
  const main = columnsOf(props.steps.filter((s) => !after.has(s.id)))
  const outputs = columnsOf(props.steps.filter((s) => after.has(s.id)))
  const heading = (name, steps) => {
    const kinds = new Set(steps.map(kindOf))
    return kinds.size === 1 ? `${name} · ${[...kinds][0]}` : name
  }
  return [
    ...main.map((steps, i) => ({ label: heading(`Stage ${i + 1}`, steps), steps })),
    ...outputs.map((steps, i) =>
      ({ label: heading(outputs.length > 1 ? `Outputs ${i + 1}` : 'Outputs', steps), steps })),
  ].map((c) => ({ ...c, named: c.steps.length <= NAMED_UP_TO }))
})
</script>

<template>
  <div class="wf-minimap" data-testid="workflow-minimap">
    <div
      v-for="(col, i) in columns"
      :key="i"
      class="wf-mm-col"
      data-testid="workflow-minimap-col"
    >
      <div class="wf-mm-head" :title="col.label" data-testid="workflow-minimap-head">{{ col.label }}</div>
      <div :class="col.named ? 'wf-mm-list' : 'wf-mm-grid'">
        <button
          v-for="s in col.steps"
          :key="s.id"
          type="button"
          class="wf-mm-step"
          :class="{ current: s.id === current, 'wf-mm-own-row': !col.named && s.id === current }"
          :title="s.id"
          :aria-label="`Open step ${s.id}`"
          :aria-current="s.id === current ? 'step' : undefined"
          :data-testid="`workflow-minimap-${s.id}`"
          :data-state="states[s.id] ?? 'not_run'"
          @click="emit('open', s.id)"
        >
          <span class="wf-mm-dot" :data-state="states[s.id] ?? 'not_run'" />
          <span
            v-if="col.named || s.id === current"
            class="wf-mm-id"
            data-testid="workflow-minimap-id"
          >{{ s.id }}</span>
        </button>
      </div>
    </div>
    <div class="wf-mm-legend" data-testid="workflow-minimap-legend" aria-label="Dot colours">
      <span v-for="[state, word] in LEGEND" :key="state" class="wf-mm-key">
        <span class="wf-mm-dot" :data-state="state" /> {{ word }}
      </span>
    </div>
  </div>
</template>

<style scoped>
.wf-minimap {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  /* a compact strip; a tall column makes it taller rather than hiding a step */
  padding: 3px 0.75rem 4px;
  box-sizing: border-box;
  border-bottom: 1px solid var(--p-content-border-color, #444);
  overflow-x: auto;
  flex: none;
  font-size: 0.68rem;
  line-height: 1.2;
}
.wf-mm-col {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 1px;
  flex: none;
}
.wf-mm-list {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 1px;
}
/* a crowded column: its dots in rows of eight (named in their tooltips), the step open on
   a line of its own with its name, so the strip stays a few rows high */
.wf-mm-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
  max-width: calc(8 * 14px);
}
.wf-mm-grid .wf-mm-step {
  padding: 1px;
}
.wf-mm-grid .wf-mm-own-row {
  flex-basis: 100%;
}
.wf-mm-head {
  max-width: 12rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  opacity: 0.65;
  font-size: 0.62rem;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.wf-mm-step {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: 12px;
  padding: 0 2px;
  border: none;
  border-radius: 3px;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.wf-mm-step:hover {
  background: color-mix(in srgb, var(--p-primary-color, #4f8cff) 15%, transparent);
}
.wf-mm-id {
  max-width: 10rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.wf-mm-step.current .wf-mm-id {
  font-weight: 700;
}
.wf-mm-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #888;
  flex: none;
}
/* the chart's state colours, as WorkflowDiagram's .wf-dot has them */
.wf-mm-dot[data-state='done'] { background: #3fb950; }
.wf-mm-dot[data-state='stale'] { background: #d29922; }
.wf-mm-dot[data-state='running'],
.wf-mm-dot[data-state='queued'] { background: #ffc000; }
.wf-mm-dot[data-state='failed'] { background: #e84a5f; }
.wf-mm-step.current .wf-mm-dot {
  outline: 2px solid var(--p-primary-color, #4f8cff);
  outline-offset: 1px;
}
.wf-mm-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 8px;
  align-self: center;
  margin-left: auto;
  padding-left: 0.5rem;
  opacity: 0.75;
  white-space: nowrap;
}
.wf-mm-key {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
</style>
