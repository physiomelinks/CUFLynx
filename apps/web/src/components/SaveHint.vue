<script setup>
/** Which file an editor's Save writes, in words: a workflow step's own, the working dir's one
 * copy (#676), or a new dated one. Says nothing until the server has answered. */
import { computed, onMounted, ref } from 'vue'
import { getOneCopy, getStepInputSave } from '../lib/api'

const props = defineProps({
  // The input edited: 'obs_data' or 'params_for_id'.
  role: { type: String, required: true },
  modelId: { type: String, default: null },
  workingDir: { type: String, default: '' },
})

// {step, path, mode} in a workflow step's tab, else {oneCopy}
const save = ref(null)
const fileName = computed(() => save.value?.path?.split(/[\\/]/).at(-1))

onMounted(async () => {
  const dir = props.workingDir.trim()
  const [step, oneCopy] = await Promise.all([
    (async () => props.modelId && getStepInputSave(props.modelId, props.role))().catch(() => null),
    (async () => dir && getOneCopy(dir))().catch(() => null),
  ])
  save.value = step?.step ? step : { oneCopy: !!oneCopy?.on }
})
</script>

<template>
  <span v-if="save" data-testid="save-hint">
    <template v-if="save.mode === 'overwrite'">
      Saving overwrites step {{ save.step }}'s own file, <code :title="save.path">{{ fileName }}</code>
      (no copy of the earlier one is kept), and applies it.
    </template>
    <template v-else-if="save.mode === 'new'">
      Saving gives step {{ save.step }} a file of its own, <code :title="save.path">{{ fileName }}</code>
      (existing input files are kept), and applies it.
    </template>
    <template v-else-if="save.mode === 'version'">
      Saving stores a new version of the workflow with step {{ save.step }}'s edited {{ role }}
      (the earlier version is kept) and applies it.
    </template>
    <template v-else-if="save.oneCopy">
      Saving overwrites this input's one copy in the working dir (git keeps the history)
      and applies it.
    </template>
    <template v-else>
      Saving writes a new <code>…_yymmdd.json</code> to the output directory (the
      original is kept) and applies it.
    </template>
  </span>
</template>
