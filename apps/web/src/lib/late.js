import { computed, onScopeDispose, ref, toValue, watch } from 'vue'

// Work done within this shows no loader: one that came and went would only flicker.
// style.css's `late-loader` waits as long.
export const LOADER_DELAY_MS = 200

/**
 * Whether to show a loader for `busy` (a ref or getter): true once it has lasted
 * LOADER_DELAY_MS, false as soon as it ends. For a loader that takes the place of something
 * else (a button's icon, a status); one that only appears takes the class `late-loader`.
 */
export function useLate(busy) {
  const late = ref(false)
  let timer = null
  watch(() => !!toValue(busy), (on) => {
    clearTimeout(timer)
    late.value = false
    if (on) timer = setTimeout(() => (late.value = true), LOADER_DELAY_MS)
  }, { immediate: true })
  onScopeDispose(() => clearTimeout(timer))
  return computed(() => late.value && !!toValue(busy))
}
