import { afterEach, describe, expect, it, vi } from 'vitest'
import { startTicker } from './ticker'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('startTicker', () => {
  it('ticks from a worker, whose timers a hidden tab does not slow down', () => {
    const made = []
    vi.stubGlobal('URL', { createObjectURL: () => 'blob:ticks', revokeObjectURL: vi.fn() })
    vi.stubGlobal('Worker', class {
      constructor(source) { this.source = source; made.push(this) }
      postMessage = vi.fn()
      terminate = vi.fn()
    })
    const tick = vi.fn()
    const stop = startTicker(2000, tick)
    expect(made[0].source).toBe('blob:ticks')
    expect(made[0].postMessage).toHaveBeenCalledWith(2000)
    made[0].onmessage()
    expect(tick).toHaveBeenCalledTimes(1)
    stop()
    expect(made[0].terminate).toHaveBeenCalled()
  })

  it('uses a plain timer where there are no workers', () => {
    vi.useFakeTimers()
    vi.stubGlobal('Worker', undefined)
    const tick = vi.fn()
    const stop = startTicker(10, tick)
    vi.advanceTimersByTime(35)
    stop()
    vi.advanceTimersByTime(35)
    expect(tick).toHaveBeenCalledTimes(3)
  })
})
