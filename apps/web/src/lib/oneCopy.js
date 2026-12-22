// Whether the working dir keeps one copy of each input (#676): an editor's save then
// overwrites the input's copy instead of adding a dated one, and says so.

import { ref, watch } from 'vue'
import { getOneCopy } from './api'

/**
 * Whether `workingDir` keeps one copy per input, read each time `visible` turns true.
 * False while unknown, with no working dir, or when the server cannot say.
 *
 * @param {() => string} workingDir - The working dir, as a getter.
 * @param {() => boolean} visible - Whether the dialog asking is open, as a getter.
 * @returns {import('vue').Ref<boolean>} The mode.
 */
export function useOneCopy(workingDir, visible) {
  const on = ref(false)
  watch(
    visible,
    async (open) => {
      const dir = (workingDir() || '').trim()
      if (!open || !dir) return
      try {
        on.value = !!(await getOneCopy(dir))?.on
      } catch {
        on.value = false
      }
    },
    { immediate: true },
  )
  return on
}
