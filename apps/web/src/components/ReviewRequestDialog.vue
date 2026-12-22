<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import Dialog from 'primevue/dialog'
import Button from 'primevue/button'
import { acceptReview, errorMessage, peekReview, refuseReview, reportReview } from '../lib/api'
import { useLate } from '../lib/late'
import { startTicker } from '../lib/ticker'

// A review page asked, through the CUFLynx server, to open a study here and its model in
// PhLynx (apps/api/review_relay.py). Nothing is opened before the user says so here: any
// program on this computer can ask, so the dialog names the page, the paths and the Python.
const props = defineProps({
  // Opens {working_dir, workflow}; resolves to {error, note}, `error` empty when it opened.
  open: { type: Function, required: true },
  // Names of what is running in the study that is open.
  running: { type: Array, default: () => [] },
})

const POLL_MS = 2000

const request = ref(null)
const busy = ref(false)
const showBusy = useLate(busy)
const error = ref('')
let polling = false
let stopTicker = null

// Also in a hidden tab, where the user is still on the review page: each poll tells the
// server that this window is open. While the dialog shows, a poll brings a later request in
// its place, or closes it when another CUFLynx window answered. A request that comes while a
// study is opening waits until it has.
async function poll() {
  if (polling) return
  polling = true
  try {
    const pending = await peekReview(request.value?.id)
    if (busy.value || pending?.id === request.value?.id) return
    error.value = ''
    request.value = pending
    if (pending) await peekReview(pending.id) // the dialog is up: say so at once
  } catch {
    // the server is not up; the user asked for nothing, so there is nothing to report
  } finally {
    polling = false
  }
}

async function answer(send) {
  busy.value = true
  error.value = ''
  try {
    await send(request.value.id)
    request.value = null
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}

const load = () => answer(async (id) => {
  const { working_dir: workingDir, workflow } = await acceptReview(id)
  request.value = null // answered: what the study's opening shows is not kept under the dialog
  if (!workingDir) return
  let result
  try {
    result = await props.open({ workingDir, workflow })
  } catch (e) {
    result = { error: errorMessage(e) }
  }
  await reportReview(id, result.error ? 'failed' : 'loaded', result.error || result.note)
})
const discard = () => answer(refuseReview)

onMounted(() => {
  stopTicker = startTicker(POLL_MS, poll)
  poll()
})
onUnmounted(() => stopTicker?.())
</script>

<template>
  <Dialog
    :visible="!!request"
    modal
    header="Open a study for review"
    :closable="false"
    :style="{ width: '36rem' }"
    data-testid="review-dialog"
  >
    <p class="rv-line">
      <strong data-testid="review-origin">{{ request?.origin }}</strong> asks to open
      <strong data-testid="review-title">{{ request?.title }}</strong>.
    </p>
    <dl class="rv-paths">
      <template v-if="request?.working_dir">
        <dt>Working dir</dt>
        <dd data-testid="review-working-dir">{{ request.working_dir }}</dd>
      </template>
      <template v-if="request?.workflow">
        <dt>Workflow</dt>
        <dd data-testid="review-workflow">{{ request.workflow }}</dd>
      </template>
      <template v-if="request?.phlynx">
        <dt>Sent to PhLynx</dt>
        <dd data-testid="review-phlynx">{{ request.phlynx }}</dd>
      </template>
    </dl>
    <p v-if="request?.working_dir" class="rv-line">Loading it replaces the study you have open.</p>
    <p v-if="request?.working_dir && running.length" class="rv-line" data-testid="review-running">
      Still running in that study: {{ running.join(', ') }}.
    </p>
    <p v-if="request?.python?.length" class="rv-line" data-testid="review-python">
      The study carries Python ({{ request.python.join(', ') }}), which runs when CUFLynx
      simulates it. Load it only if you trust the sender.
    </p>
    <p v-if="error" class="rv-error" data-testid="review-error">{{ error }}</p>
    <template #footer>
      <Button label="Discard" severity="secondary" text :disabled="busy"
              data-testid="review-refuse" @click="discard" />
      <Button label="Load" :loading="showBusy" :disabled="busy"
              data-testid="review-accept" @click="load" />
    </template>
  </Dialog>
</template>

<style scoped>
.rv-line {
  margin: 0 0 0.5rem;
  font-size: 0.9rem;
}
.rv-paths {
  margin: 0 0 0.5rem;
  font-size: 0.8rem;
}
.rv-paths dt {
  color: var(--text-muted, #666);
}
.rv-paths dd {
  margin: 0 0 0.35rem;
  overflow-wrap: anywhere;
}
.rv-error {
  margin: 0;
  color: var(--danger, #b00020);
  font-size: 0.85rem;
}
</style>
