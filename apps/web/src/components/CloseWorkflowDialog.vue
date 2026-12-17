<script setup>
/**
 * Asked when Exit workflows is pressed while the workflow runs: cancel the run and close
 * the workflow, or keep it running (and open).
 */
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'

defineProps({
  // what is running ('step "ga_fit"', 'workflow "3C_ANS"'); '' when nothing is asked
  running: { type: String, default: '' },
})
const emit = defineEmits(['cancel-and-close', 'keep'])
</script>

<template>
  <Dialog
    :visible="!!running"
    modal
    header="Are you sure?"
    :style="{ width: '30rem' }"
    data-testid="close-workflow-ask"
    @update:visible="(v) => !v && emit('keep')"
  >
    <p>
      The {{ running }} is running. Closing the workflow stops the run; the steps that have
      finished keep their results.
    </p>
    <template #footer>
      <Button label="Cancel run and close" severity="danger" size="small"
              data-testid="close-workflow-cancel-run" @click="emit('cancel-and-close')" />
      <Button label="Keep running" size="small" text data-testid="close-workflow-keep"
              @click="emit('keep')" />
    </template>
  </Dialog>
</template>
