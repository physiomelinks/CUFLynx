<script setup>
import { ref, computed, watch, onUnmounted } from 'vue'
import { getOneCopy, setOneCopy } from '../lib/api'

const props = defineProps({
  workingDir: { type: String, default: '' },
})

const on = ref(false)
const root = ref(null)
const known = ref(false)
const error = ref('')
let timer = null

const dir = computed(() => props.workingDir.trim())
// Set on a folder holding this one: changed there, not here.
const inherited = computed(() => on.value && !!root.value && root.value !== dir.value)

/**
 * Read the working dir's mode; an unknown folder or an old server hides the toggle.
 *
 * @param {string} folder - The working dir.
 * @returns {Promise<void>}
 */
async function load(folder) {
  try {
    const answer = await getOneCopy(folder)
    if (folder !== dir.value || !answer) return
    on.value = !!answer.on
    root.value = answer.root || null
    known.value = true
  } catch {
    known.value = false
  }
}

watch(
  dir,
  (folder) => {
    clearTimeout(timer)
    known.value = false
    error.value = ''
    if (folder) timer = setTimeout(() => load(folder), 400)
  },
  { immediate: true },
)
onUnmounted(() => clearTimeout(timer))

/**
 * Turn the mode on or off for the working dir.
 *
 * @param {Event} event - The checkbox's change.
 * @returns {Promise<void>}
 */
async function toggle(event) {
  const wanted = event.target.checked
  error.value = ''
  try {
    const answer = await setOneCopy(dir.value, wanted)
    on.value = !!answer.on
    root.value = answer.root || null
  } catch (e) {
    event.target.checked = on.value
    error.value = e?.response?.data?.detail || String(e)
  }
}
</script>

<template>
  <div v-if="known" class="one-copy">
    <label
      :title="
        inherited
          ? `Set in ${root}`
          : 'For a working dir tracked by git: each input keeps one copy, overwritten when it changes, and inputs already in the working dir are used where they are. Off: each new content gets a dated folder.'
      "
    >
      <input
        type="checkbox"
        :checked="on"
        :disabled="inherited"
        data-testid="working-dir-one-copy"
        @change="toggle"
      />
      Keep one copy of each input (git keeps the history)
    </label>
    <small v-if="error" class="one-copy-error" data-testid="working-dir-one-copy-error">{{ error }}</small>
  </div>
</template>

<style scoped>
.one-copy {
  display: flex;
  flex-direction: column;
  font-size: 0.8rem;
}
.one-copy label {
  display: flex;
  align-items: center;
  gap: 0.35rem;
}
.one-copy-error {
  color: var(--p-red-500, #c00);
}
</style>
