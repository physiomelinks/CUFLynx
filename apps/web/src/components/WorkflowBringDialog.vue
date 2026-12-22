<script setup>
/**
 * Asked when a new working dir would close a workflow the user opened (dropped in, or
 * opened in another working dir): bring it into the new working dir, where its runs then
 * go, or close it. Earlier results are not copied; where they stay is shown.
 */
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'

defineProps({
  // the server's would_close: {to, name, results, study_workflow}; null when nothing is asked
  closing: { type: Object, default: null },
})
const emit = defineEmits(['bring', 'close'])
</script>

<template>
  <Dialog
    :visible="!!closing"
    modal
    :closable="false"
    header="Bring the open workflow into the new working dir?"
    :style="{ width: '36rem' }"
    data-testid="workflow-bring"
  >
    <template v-if="closing">
      <p>
        The workflow <strong>{{ closing.name }}</strong> was not opened in
        <code>{{ closing.to }}</code>.
      </p>
      <ul class="wbd-choices">
        <li><strong>Bring it into {{ closing.to }}</strong>: copy the workflow, with the files
          beside it, into this working dir's <code>inputs/workflows/</code> and reopen it there;
          its runs then go to this working dir. Step files named by full path are still read
          from where they are.</li>
        <li><strong>Close it</strong><template v-if="closing.study_workflow">, and open this
          working dir's own workflow:
          <code class="wbd-path" data-testid="workflow-bring-study">{{ closing.study_workflow }}</code>
          </template><template v-else>.</template></li>
      </ul>
      <p v-if="closing.results" data-testid="workflow-bring-results">
        Its earlier results are not copied; they stay in
        <code class="wbd-path">{{ closing.results }}</code>
      </p>
    </template>
    <template #footer>
      <Button
        label="Close it"
        size="small"
        text
        data-testid="workflow-bring-close"
        @click="emit('close')"
      />
      <Button
        :label="`Bring it into ${closing?.to ?? ''}`"
        size="small"
        autofocus
        data-testid="workflow-bring-bring"
        @click="emit('bring')"
      />
    </template>
  </Dialog>
</template>

<style scoped>
.wbd-choices {
  margin: 0.4rem 0;
  padding-left: 1.2rem;
}
.wbd-path {
  display: block;
  margin-top: 0.2rem;
  word-break: break-all;
}
</style>
