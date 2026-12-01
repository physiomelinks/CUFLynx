<script setup>
import { ref, watch } from 'vue'
import Dialog from 'primevue/dialog'
import Button from 'primevue/button'
import RadioButton from 'primevue/radiobutton'

// Which of a working dir's workflows a reload opens, when it has several: each by its
// name, step count and path relative to the working dir; the one opened there last is
// picked to start with.
const props = defineProps({
  // {choices: [{path, name, steps}], chosen, dir}, or null when not asking.
  ask: { type: Object, default: null },
})
const emit = defineEmits(['choose', 'cancel'])

const picked = ref('')
watch(
  () => props.ask,
  (ask) => { picked.value = ask?.chosen ?? ask?.choices?.[0]?.path ?? '' },
  { immediate: true },
)

function where(path) {
  const dir = (props.ask?.dir ?? '').replace(/[\\/]+$/, '')
  return dir && path.startsWith(dir) ? path.slice(dir.length + 1) : path
}
</script>

<template>
  <Dialog
    :visible="!!ask"
    modal
    header="Which workflow?"
    :style="{ width: '34rem' }"
    data-testid="workflow-choice-dialog"
    @update:visible="(v) => v || emit('cancel')"
  >
    <p class="wc-intro">This working dir has {{ ask?.choices?.length }} workflows. Open:</p>
    <label
      v-for="choice in ask?.choices ?? []"
      :key="choice.path"
      class="wc-choice"
      :data-testid="`workflow-choice-${choice.name}`"
    >
      <RadioButton v-model="picked" :value="choice.path" />
      <span>
        <strong>{{ choice.name }}</strong> ({{ choice.steps?.length ?? 0 }} steps)
        <code class="wc-path">{{ where(choice.path) }}</code>
      </span>
    </label>
    <template #footer>
      <Button label="Cancel" text data-testid="workflow-choice-cancel" @click="emit('cancel')" />
      <Button
        label="Open"
        icon="pi pi-folder-open"
        :disabled="!picked"
        data-testid="workflow-choice-open"
        @click="emit('choose', picked)"
      />
    </template>
  </Dialog>
</template>

<style scoped>
.wc-intro { margin: 0 0 0.75rem; }
.wc-choice { display: flex; gap: 0.5rem; align-items: flex-start; margin: 0.5rem 0; cursor: pointer; }
.wc-path { display: block; font-size: 0.8rem; opacity: 0.75; word-break: break-all; }
</style>
