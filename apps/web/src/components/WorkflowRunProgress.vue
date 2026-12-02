<script setup>
/**
 * The Progress tab's account of a workflow run: each step the run runs, in order, with a
 * mark for where it is (queued, running, done, failed, cancelled, reused), its cost once
 * done and its time (counting up while it runs). A running calibration step's curves are
 * the calibration plots below this, which follow that step.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { STATE_ICONS } from '../lib/workflowRunState'

const props = defineProps({
  // [{id, state, kind, best_cost, duration_s, started_at}], in the run's order
  steps: { type: Array, default: () => [] },
  // the run's state: running | done | error | cancelled
  state: { type: String, default: 'idle' },
  error: { type: String, default: '' },
})

const WORDS = { queued: 'queued', running: 'running', done: 'done', failed: 'failed',
  cancelled: 'cancelled', reused: 'reused (current)' }
const RUN_WORDS = { running: 'Running', done: 'Finished', error: 'Failed', cancelled: 'Cancelled' }

// a clock for the running step's time, ticking only while the run does
const now = ref(Date.now() / 1000)
let timer = null
watch(() => props.state, (state) => {
  if (timer) clearInterval(timer)
  timer = state === 'running' ? setInterval(() => { now.value = Date.now() / 1000 }, 1000) : null
}, { immediate: true })
onBeforeUnmount(() => timer && clearInterval(timer))

const done = computed(() => props.steps.filter((s) => s.state === 'done').length)

function time(step) {
  const seconds = step.state === 'running' && step.started_at
    ? now.value - step.started_at : step.duration_s
  if (!(seconds >= 0)) return ''
  return seconds < 90 ? `${Math.round(seconds)} s` : `${Math.round(seconds / 60)} min`
}
function cost(value) {
  return typeof value === 'number' ? `cost ${value.toPrecision(4)}` : ''
}
</script>

<template>
  <section v-if="steps.length" class="wrp" data-testid="workflow-run-progress">
    <h4>
      Workflow: {{ RUN_WORDS[state] ?? state }} · {{ done }} of {{ steps.length }} steps done
    </h4>
    <ol class="wrp-steps">
      <li
        v-for="s in steps"
        :key="s.id"
        :data-state="s.state"
        :data-testid="`workflow-run-step-${s.id}`"
      >
        <i :class="['pi', STATE_ICONS[s.state] ?? 'pi-circle']" aria-hidden="true" />
        <strong>{{ s.id }}</strong>
        <span class="wrp-hint">{{ s.kind ?? '' }}</span>
        <span class="wrp-state">{{ WORDS[s.state] ?? s.state }}</span>
        <span class="wrp-num">{{ cost(s.best_cost) }}</span>
        <span class="wrp-num">{{ time(s) }}</span>
      </li>
    </ol>
    <p v-if="error" class="wrp-error">{{ error }}</p>
  </section>
</template>

<style scoped>
.wrp h4 {
  margin: 0 0 0.4rem;
}
.wrp-steps {
  list-style: none;
  padding: 0;
  margin: 0 0 0.8rem;
  display: grid;
  gap: 0.2rem;
}
.wrp-steps li {
  display: grid;
  grid-template-columns: 1.2rem minmax(6rem, max-content) 7rem 8rem 7rem 4rem;
  gap: 0.5rem;
  align-items: center;
  font-size: 0.85rem;
}
.wrp-hint,
.wrp-num {
  opacity: 0.7;
}
li[data-state='done'] .pi { color: #3fb950; }
li[data-state='failed'] .pi { color: #e84a5f; }
li[data-state='running'] .pi { color: #ffc000; }
li[data-state='cancelled'] .pi { color: #d29922; }
li[data-state='running'] strong { color: #ffc000; }
.wrp-error {
  color: #e84a5f;
  font-size: 0.85rem;
}
</style>
