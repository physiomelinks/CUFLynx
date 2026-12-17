import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import RunSplitButton from './RunSplitButton.vue'

const ButtonStub = {
  props: ['disabled', 'label'],
  emits: ['click'],
  template: '<button :disabled="disabled" v-bind="$attrs" @click="$emit(\'click\')">{{ label }}</button>',
}
const mountButton = (props = {}) => mount(RunSplitButton, {
  props: { testid: 'run-x', label: 'Run x', ...props },
  global: { stubs: { Button: ButtonStub } },
  attachTo: document.body,
})

describe('RunSplitButton', () => {
  it("is the panel's plain Run with no step open", async () => {
    const wrapper = mountButton()
    expect(wrapper.find('[data-testid="run-x"]').text()).toBe('Run x')
    expect(wrapper.find('[data-testid="run-x-more"]').exists()).toBe(false)
    await wrapper.find('[data-testid="run-x"]').trigger('click')
    expect(wrapper.emitted('run')).toEqual([[null]])
    wrapper.unmount()
  })

  it('runs only the open step from its main button', async () => {
    const wrapper = mountButton({ step: 'calibration-1' })
    expect(wrapper.find('[data-testid="run-x"]').text()).toBe('Run only calibration-1')
    await wrapper.find('[data-testid="run-x"]').trigger('click')
    expect(wrapper.emitted('run')).toEqual([[{ only: 'calibration-1', writeCalibrated: false }]])
    wrapper.unmount()
  })

  it.each([
    ['left', { staleOnly: true }],
    ['from', { fromStep: 's2' }],
    ['to', { toStep: 's2' }],
    ['only', { only: 's2' }],
  ])('menu item %s emits its run, and closes the menu', async (item, which) => {
    const wrapper = mountButton({ step: 's2', writeCalibratedDefault: true })
    expect(wrapper.find('[data-testid="run-x-menu"]').exists()).toBe(false)
    await wrapper.find('[data-testid="run-x-more"]').trigger('click')
    await wrapper.find(`[data-testid="run-x-${item}"]`).trigger('click')
    expect(wrapper.emitted('run')).toEqual([[{ ...which, writeCalibrated: true }]])
    expect(wrapper.find('[data-testid="run-x-menu"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('writes calibrated values as the workflow does, until the box is changed', async () => {
    const wrapper = mountButton({ step: 's2', writeCalibratedDefault: true })
    await wrapper.find('[data-testid="run-x-more"]').trigger('click')
    const box = wrapper.find('[data-testid="run-x-write-calibrated"]')
    expect(box.element.checked).toBe(true)
    await box.setValue(false)
    await wrapper.find('[data-testid="run-x-from"]').trigger('click')
    expect(wrapper.emitted('run')[0][0]).toEqual({ fromStep: 's2', writeCalibrated: false })
    // the choice stays for the main button too
    await wrapper.find('[data-testid="run-x"]').trigger('click')
    expect(wrapper.emitted('run')[1][0]).toEqual({ only: 's2', writeCalibrated: false })
    wrapper.unmount()
  })

  it('closes the menu on a click outside it', async () => {
    const wrapper = mountButton({ step: 's2' })
    await wrapper.find('[data-testid="run-x-more"]').trigger('click')
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('[data-testid="run-x-menu"]').exists()).toBe(false)
    wrapper.unmount()
  })
})
