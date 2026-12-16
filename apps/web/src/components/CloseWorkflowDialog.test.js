import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import CloseWorkflowDialog from './CloseWorkflowDialog.vue'

const stubs = {
  Dialog: { props: ['visible'], template: '<div v-if="visible"><slot /><slot name="footer" /></div>' },
  Button: {
    props: ['label'],
    emits: ['click'],
    template: '<button v-bind="$attrs" @click="$emit(\'click\')">{{ label }}</button>',
  },
}
const mountIt = (running) => mount(CloseWorkflowDialog, { props: { running }, global: { stubs } })

describe('CloseWorkflowDialog', () => {
  it('names what is running and offers to cancel and close, or keep running', async () => {
    const w = mountIt('step "ga_fit"')
    expect(w.text()).toContain('The step "ga_fit" is running')
    await w.find('[data-testid="close-workflow-cancel-run"]').trigger('click')
    expect(w.emitted('cancel-and-close')).toHaveLength(1)
    await w.find('[data-testid="close-workflow-keep"]').trigger('click')
    expect(w.emitted('keep')).toHaveLength(1)
  })

  it('is hidden when nothing is asked', () => {
    expect(mountIt('').find('[data-testid="close-workflow-cancel-run"]').exists()).toBe(false)
  })
})
