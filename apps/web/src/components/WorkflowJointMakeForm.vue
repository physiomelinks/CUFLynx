<script setup>
/**
 * The form of a Fit calibrations together action box: the calibrations drawn into it (its
 * "refitted" arrows). Saving makes the box CA's joint step (POST /api/workflow/joint/make),
 * checked by CA, with no ties yet: its detail then sets them and its optimiser, as an existing
 * joint step's are set. The workflow's Run runs it.
 */
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import { computed, ref, watch } from 'vue'

const props = defineProps({
  // The action box being set up, or null.
  draft: { type: String, default: null },
  // The step ids drawn into it (its pending joint_from arrows).
  inputs: { type: Array, default: () => [] },
  // async ({draft}) => '' when done, else why not.
  save: { type: Function, required: true },
  busy: { type: Boolean, default: false },
})
// made: the box is now a joint step, by its id
const emit = defineEmits(['close', 'made'])

const why = ref('')
const saving = ref(false)
const enough = computed(() => props.inputs.length >= 2)

watch(() => props.draft, () => { why.value = '' }, { immediate: true })

async function onSave() {
  const draft = props.draft
  saving.value = true
  why.value = await props.save({ draft })
  saving.value = false
  if (why.value) return
  emit('close')
  emit('made', draft)
}
</script>

<template>
  <Dialog
    :visible="!!draft"
    modal
    :header="draft ? `Fit calibrations together: ${draft}` : ''"
    :style="{ width: 'min(620px, 95vw)' }"
    data-testid="workflow-joint-make-form"
    @update:visible="(v) => !v && emit('close')"
  >
    <template v-if="draft">
      <p class="jm-inputs" data-testid="workflow-joint-make-inputs">
        <template v-if="inputs.length">Refits together: <b>{{ inputs.join(', ') }}</b>.</template>
        <template v-else>Nothing is drawn into it yet.</template>
      </p>
      <p v-if="!enough" class="jm-hint" data-testid="workflow-joint-make-hint">
        Draw an arrow from each calibration to refit (the handle on its right edge) into this
        box, and pick <b>refitted</b>: two or more.
      </p>
      <p class="jm-hint">
        It starts from their best fits, and a value two of them calibrate is one parameter.
        Once it is made, open it to tie other values together and choose its optimiser.
      </p>
      <p v-if="why" class="jm-why" data-testid="workflow-joint-make-why">{{ why }}</p>
    </template>
    <template #footer>
      <Button label="Cancel" text @click="emit('close')" />
      <Button label="Make the step" icon="pi pi-check" data-testid="workflow-joint-make-save"
              :disabled="!enough || saving || busy" :loading="saving" @click="onSave" />
    </template>
  </Dialog>
</template>

<style scoped>
.jm-inputs, .jm-hint { margin: 0 0 0.6rem; }
.jm-hint { color: var(--p-text-muted-color, #666); font-size: 0.9rem; }
.jm-why { color: #c8372d; margin: 0.6rem 0 0; }
</style>
