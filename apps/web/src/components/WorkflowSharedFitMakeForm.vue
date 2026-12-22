<script setup>
/**
 * The form of a Fit calibrations together action box: the calibrations drawn into it (its
 * "parts" arrows). Saving makes them one shared fit step in their place (POST
 * /api/workflow/shared_fit/make), checked by CA, with no ties yet: its detail then sets them
 * and its optimiser. The workflow's Run runs it.
 */
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import { computed, ref, watch } from 'vue'
import { useLate } from '../lib/late'

const props = defineProps({
  // The action box being set up, or null.
  draft: { type: String, default: null },
  // The step ids drawn into it (its pending parts arrows).
  inputs: { type: Array, default: () => [] },
  // async ({draft}) => '' when done, else why not.
  save: { type: Function, required: true },
  busy: { type: Boolean, default: false },
})
// made: the box is now a shared fit step, by its id
const emit = defineEmits(['close', 'made'])

const why = ref('')
const saving = ref(false)
const showSaving = useLate(saving)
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
    data-testid="workflow-shared-fit-make-form"
    @update:visible="(v) => !v && emit('close')"
  >
    <template v-if="draft">
      <p class="sf-inputs" data-testid="workflow-shared-fit-make-inputs">
        <template v-if="inputs.length">Fits together: <b>{{ inputs.join(', ') }}</b>.</template>
        <template v-else>Nothing is drawn into it yet.</template>
      </p>
      <p v-if="!enough" class="sf-hint" data-testid="workflow-shared-fit-make-hint">
        Draw an arrow from each calibration (the handle on its right edge) into this box: two
        or more.
      </p>
      <p class="sf-hint">
        They leave the chart and become the parts of one shared fit, so each is fitted once,
        with the others, from its model's own values. A value two of them calibrate is one
        parameter. Steps that read one of them will read the shared fit, with the values of all
        its parts.
      </p>
      <p v-if="enough" class="sf-hint" data-testid="workflow-shared-fit-make-optimiser">
        It is fitted as {{ inputs[0] }} is. Once it is made, open it to change its optimiser and
        to tie other values together.
      </p>
      <p v-if="why" class="sf-why" data-testid="workflow-shared-fit-make-why">{{ why }}</p>
    </template>
    <template #footer>
      <Button label="Cancel" text @click="emit('close')" />
      <Button label="Make the step" icon="pi pi-check" data-testid="workflow-shared-fit-make-save"
              :disabled="!enough || saving || busy" :loading="showSaving" @click="onSave" />
    </template>
  </Dialog>
</template>

<style scoped>
.sf-inputs, .sf-hint { margin: 0 0 0.6rem; }
.sf-hint { color: var(--p-text-muted-color, #666); font-size: 0.9rem; }
.sf-why { color: #c8372d; margin: 0.6rem 0 0; }
</style>
