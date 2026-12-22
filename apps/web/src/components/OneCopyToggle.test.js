import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'

vi.mock('../lib/api', () => ({ getOneCopy: vi.fn(), setOneCopy: vi.fn() }))

import OneCopyToggle from './OneCopyToggle.vue'
import { getOneCopy, setOneCopy } from '../lib/api'

enableAutoUnmount(afterEach)

/**
 * Mount the toggle for a working dir and let its read settle.
 *
 * @param {string} workingDir - The working dir.
 * @returns {Promise<import('@vue/test-utils').VueWrapper>} The mounted toggle.
 */
async function mounted(workingDir) {
  const wrapper = mount(OneCopyToggle, { props: { workingDir } })
  await vi.advanceTimersByTimeAsync(400)
  await flushPromises()
  return wrapper
}

describe('OneCopyToggle', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
  })
  afterEach(() => vi.useRealTimers())

  it('shows the working dir mode and turns it on', async () => {
    getOneCopy.mockResolvedValue({ on: false, root: null })
    setOneCopy.mockResolvedValue({ on: true, root: '/repo' })
    const wrapper = await mounted('/repo')
    const box = wrapper.get('[data-testid="working-dir-one-copy"]')
    expect(getOneCopy).toHaveBeenCalledWith('/repo')
    expect(box.element.checked).toBe(false)
    box.element.checked = true
    await box.trigger('change')
    await flushPromises()
    expect(setOneCopy).toHaveBeenCalledWith('/repo', true)
    expect(box.element.checked).toBe(true)
  })

  it('cannot be changed in a folder inside the working dir that set it', async () => {
    getOneCopy.mockResolvedValue({ on: true, root: '/repo' })
    const wrapper = await mounted('/repo/output')
    const box = wrapper.get('[data-testid="working-dir-one-copy"]')
    expect(box.element.checked).toBe(true)
    expect(box.element.disabled).toBe(true)
  })

  it('says why the server refused and keeps the box as it was', async () => {
    getOneCopy.mockResolvedValue({ on: false, root: null })
    setOneCopy.mockRejectedValue({ response: { data: { detail: 'needs circulatory_autogen#896' } } })
    const wrapper = await mounted('/repo')
    const box = wrapper.get('[data-testid="working-dir-one-copy"]')
    box.element.checked = true
    await box.trigger('change')
    await flushPromises()
    expect(box.element.checked).toBe(false)
    expect(wrapper.get('[data-testid="working-dir-one-copy-error"]').text()).toContain('#896')
  })

  it('is hidden with no working dir, or when the server cannot say', async () => {
    expect((await mounted('')).find('[data-testid="working-dir-one-copy"]').exists()).toBe(false)
    getOneCopy.mockRejectedValue(new Error('404'))
    expect((await mounted('/x')).find('[data-testid="working-dir-one-copy"]').exists()).toBe(false)
  })
})
