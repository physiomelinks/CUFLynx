import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import { LOADER_DELAY_MS, useLate } from './late'

describe('useLate', () => {
  let scope
  beforeEach(() => { vi.useFakeTimers(); scope = effectScope() })
  afterEach(() => { scope.stop(); vi.useRealTimers() })

  it('shows nothing for work done within the delay', async () => {
    const busy = ref(false)
    const late = scope.run(() => useLate(busy))
    busy.value = true
    await nextTick()
    vi.advanceTimersByTime(LOADER_DELAY_MS - 1)
    expect(late.value).toBe(false)
    busy.value = false
    await nextTick()
    vi.advanceTimersByTime(1000)
    expect(late.value).toBe(false)
  })

  it('shows once the work outlasts the delay, and goes as it ends', async () => {
    const busy = ref('calib-1')
    const late = scope.run(() => useLate(busy))
    vi.advanceTimersByTime(LOADER_DELAY_MS)
    expect(late.value).toBe(true)
    busy.value = ''
    expect(late.value).toBe(false)
  })
})
