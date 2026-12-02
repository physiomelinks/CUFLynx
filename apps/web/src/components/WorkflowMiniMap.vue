<script setup>
/**
 * The workflow's mini map, shown inside a step: one dot per step, in the chart's columns
 * (layoutSteps), coloured by its run state, the step open highlighted. Clicking a dot moves
 * to that step. Presentation only.
 */
import { computed } from 'vue'
import { layoutSteps } from '../lib/workflowTarget'

const props = defineProps({
  // the workflow file's steps
  steps: { type: Array, default: () => [] },
  // {step id: 'done' | 'stale' | 'running' | 'queued' | 'failed' | 'not_run'}
  states: { type: Object, default: () => ({}) },
  // the step open, highlighted
  current: { type: String, default: null },
  // the chart's layout (describe's `layout`: positions, links), so the columns match it
  layout: { type: Object, default: null },
})
const emit = defineEmits(['open'])

// [[step, ...], ...]: each column's steps, top to bottom
const columns = computed(() => {
  const placed = layoutSteps(props.steps, props.layout?.positions ?? {}, props.layout?.links ?? [])
  const cols = []
  for (const s of props.steps) {
    const at = placed[s.id]
    if (!at) continue
    ;(cols[at.col] ??= []).push([at.row, s])
  }
  return cols.filter(Boolean).map((c) => c.sort((a, b) => a[0] - b[0]).map(([, s]) => s))
})
</script>

<template>
  <div class="wf-minimap" data-testid="workflow-minimap">
    <div v-for="(col, i) in columns" :key="i" class="wf-mm-col" data-testid="workflow-minimap-col">
      <button
        v-for="s in col"
        :key="s.id"
        type="button"
        class="wf-mm-dot"
        :class="{ current: s.id === current }"
        :data-state="states[s.id] ?? 'not_run'"
        :title="s.id"
        :aria-label="`Open step ${s.id}`"
        :aria-current="s.id === current ? 'step' : undefined"
        :data-testid="`workflow-minimap-${s.id}`"
        @click="emit('open', s.id)"
      />
    </div>
  </div>
</template>

<style scoped>
.wf-minimap {
  display: flex;
  align-items: center;
  gap: 10px;
  /* a thin strip; a tall column makes it taller rather than hiding a step */
  min-height: 28px;
  padding: 3px 0.75rem;
  box-sizing: border-box;
  border-bottom: 1px solid var(--p-content-border-color, #444);
  overflow-x: auto;
  flex: none;
}
.wf-mm-col {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 2px;
}
.wf-mm-dot {
  width: 8px;
  height: 8px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: #888;
  cursor: pointer;
}
/* the chart's state colours (WorkflowDiagram's .wf-dot) */
.wf-mm-dot[data-state='done'] { background: #3fb950; }
.wf-mm-dot[data-state='stale'] { background: #d29922; }
.wf-mm-dot[data-state='running'],
.wf-mm-dot[data-state='queued'] { background: #ffc000; }
.wf-mm-dot[data-state='failed'] { background: #e84a5f; }
.wf-mm-dot.current {
  outline: 2px solid var(--p-primary-color, #4f8cff);
  outline-offset: 1px;
}
</style>
