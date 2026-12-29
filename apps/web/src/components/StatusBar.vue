<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useLate } from '../lib/late'
import Button from 'primevue/button'
import Message from 'primevue/message'
import ProgressSpinner from 'primevue/progressspinner'

// A run shorter than this needs neither a clock nor a way out.
const SLOW_RUN_MS = 3000

const props = defineProps({
  status: { type: String, default: 'idle' },
  // Date.now() when the run in progress started, for its elapsed time.
  startedAt: { type: Number, default: null },
  // Why the last Cancel did not stop the run, if it did not.
  cancelNote: { type: String, default: '' },
  message: { type: String, default: '' },
  lastRunMs: { type: Number, default: null },
  // A standing caveat about the run rather than a failure — e.g. live plots
  // falling back to a backend this process can actually run (#122). Shown
  // alongside the status, not instead of it: the run did succeed.
  notice: { type: String, default: '' },
  // What the last action loaded (a reopened working dir's summary). Not shown on an
  // error, whose message already says it.
  info: { type: String, default: '' },
  // What the app is loading when no simulation runs ("Opening enterocyte…", #585): said here
  // in place of "Ready", which is untrue while it lasts.
  activity: { type: String, default: '' },
  // Whether any plot is on screen: a cancel with none (a first run) says no more than that.
  hasPlots: { type: Boolean, default: true },
})
const emit = defineEmits(['cancel'])

const now = ref(Date.now())
let tick = null
watch(
  () => props.status === 'running' && props.startedAt != null,
  (running) => {
    clearInterval(tick)
    tick = null
    if (running) {
      now.value = Date.now()
      tick = setInterval(() => (now.value = Date.now()), 1000)
    }
  },
  { immediate: true },
)
onBeforeUnmount(() => clearInterval(tick))

const elapsedMs = computed(() =>
  props.startedAt == null ? 0 : Math.max(0, now.value - props.startedAt),
)
// A run too short for a loader leaves the last one's status in place.
const late = useLate(() => props.status === 'running')
let before = 'idle'
watch(() => props.status, (_, was) => (before = was === 'ok' || was === 'cancelled' ? was : 'idle'), { flush: 'sync' })
const shown = computed(() => (props.status === 'running' && !late.value ? before : props.status))
const slow = computed(() => props.status === 'running' && elapsedMs.value >= SLOW_RUN_MS)
</script>

<template>
  <footer class="status-bar">
    <ProgressSpinner
      v-if="shown === 'running'"
      style="width: 1rem; height: 1rem"
      stroke-width="6"
    />
    <span v-if="shown === 'running'" data-testid="status-running">
      Simulating…<span v-if="slow"> {{ Math.floor(elapsedMs / 1000) }} s</span>
    </span>
    <Button
      v-if="slow"
      label="Cancel"
      size="small"
      text
      severity="secondary"
      data-testid="status-cancel"
      @click="emit('cancel')"
    />
    <span v-if="shown === 'running' && cancelNote" class="idle" data-testid="status-cancel-note">
      {{ cancelNote }}
    </span>
    <span v-else-if="activity" class="activity" data-testid="status-activity">
      <i class="pi pi-spin pi-spinner" aria-hidden="true" /> {{ activity }}
    </span>
    <span v-else-if="shown === 'ok'" class="ok">
      Done<span v-if="lastRunMs != null"> in {{ Math.round(lastRunMs) }} ms</span>
    </span>
    <!--
      A simulation failure is several lines now (issue #138): the solver's
      reason, the settings it failed under, then what to change. `pre-line`
      keeps those breaks instead of running them into one wall of text.
    -->
    <Message
      v-else-if="shown === 'error'"
      severity="error"
      :closable="false"
      class="status-error"
      data-testid="status-error"
    >
      {{ message }}
    </Message>
    <span v-else-if="shown === 'cancelled'" class="idle" data-testid="status-cancelled">
      {{ hasPlots ? 'Cancelled. Plots on screen are from the last run that finished.' : 'Cancelled before a result.' }}
    </span>
    <span v-else-if="shown !== 'running'" class="idle">Ready</span>
    <span v-if="info && shown !== 'error'" class="idle status-info" data-testid="status-info">
      {{ info }}
    </span>
    <Message
      v-if="notice"
      severity="warn"
      :closable="false"
      class="status-notice"
      data-testid="status-notice"
    >
      {{ notice }}
    </Message>
  </footer>
</template>

<style scoped>
.status-bar {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.4rem 0.75rem;
  border-top: 1px solid var(--p-content-border-color, #333);
  font-size: 0.85rem;
}
/* A multi-line failure must stay readable: keep its breaks, let it wrap rather
   than stretch the bar, and cap the height so a long solver dump can't push the
   plots off screen. */
.status-notice {
  flex: 1;
  min-width: 0;
  font-size: 0.78rem;
}
.status-error {
  flex: 1;
  min-width: 0;
  white-space: pre-line;
  overflow-wrap: anywhere;
  max-height: 8rem;
  overflow-y: auto;
}
.ok {
  color: #70ad47;
}
.idle {
  opacity: 0.6;
}
.activity {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
}
</style>
