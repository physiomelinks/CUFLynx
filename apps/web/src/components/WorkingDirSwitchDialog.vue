<script setup>
/**
 * Asked when the working dir changes while a workflow runs: the run belongs to this
 * window's working dir, so either cancel it and switch, or open the new working dir in a
 * new window (a second CUFLynx server) and keep this one running.
 *
 * The new window opens from a real link the user clicks, never window.open: the macOS
 * webview forwards only a link activation to the browser.
 */
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import Message from 'primevue/message'
import { useLate } from '../lib/late'

const props = defineProps({
  // {from, to}: the working dir now and the one chosen; null when nothing is asked.
  ask: { type: Object, default: null },
  // the new window's URL once its server answers
  url: { type: String, default: '' },
  starting: { type: Boolean, default: false },
  error: { type: String, default: '' },
})
const emit = defineEmits(['cancel-and-switch', 'new-window', 'close'])
const showStarting = useLate(() => props.starting)
</script>

<template>
  <Dialog
    :visible="!!ask"
    modal
    header="A workflow is running"
    :style="{ width: '34rem' }"
    data-testid="working-dir-switch"
    @update:visible="(v) => !v && emit('close')"
  >
    <template v-if="ask">
      <p>
        The workflow running in <code>{{ ask.from }}</code> belongs to this window. Switch this
        window to <code>{{ ask.to }}</code>?
      </p>
      <ul class="wds-choices">
        <li><strong>Cancel and switch</strong>: stop the run (its finished steps keep their
          results) and open the new working dir here.</li>
        <li><strong>New window</strong>: open the new working dir in a new tab, on a second
          CUFLynx, and leave this run going.</li>
      </ul>
      <Message v-if="error" severity="error" :closable="false" data-testid="working-dir-switch-error">
        {{ error }}
      </Message>
      <p v-if="url" class="wds-open">
        <a :href="url" target="_blank" rel="noopener" data-testid="working-dir-switch-open"
           @click="emit('close')">Open the new window</a>
        <span class="wds-note">(it stops by itself when you close its last tab)</span>
      </p>
    </template>
    <template #footer>
      <Button
        label="Cancel and switch"
        severity="danger"
        size="small"
        :disabled="starting"
        data-testid="working-dir-switch-cancel-run"
        @click="emit('cancel-and-switch')"
      />
      <Button
        label="New window"
        size="small"
        :loading="showStarting"
        :disabled="starting || !!url"
        data-testid="working-dir-switch-new-window"
        @click="emit('new-window')"
      />
      <Button label="Keep this one" size="small" text data-testid="working-dir-switch-keep"
              @click="emit('close')" />
    </template>
  </Dialog>
</template>

<style scoped>
.wds-choices {
  margin: 0.4rem 0;
  padding-left: 1.2rem;
}
.wds-open {
  margin-top: 0.6rem;
}
.wds-note {
  margin-left: 0.4rem;
  font-size: 0.8rem;
  opacity: 0.7;
}
</style>
