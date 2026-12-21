import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkflowBringDialog from './WorkflowBringDialog.vue'

const stubs = {
  Dialog: { props: ['visible'], template: '<div v-if="visible"><slot /><slot name="footer" /></div>' },
  Button: {
    props: ['label'],
    emits: ['click'],
    template: '<button v-bind="$attrs" @click="$emit(\'click\')">{{ label }}</button>',
  },
}
const closing = { to: '/b', name: 'study', results: null, study_workflow: null }

describe('WorkflowBringDialog', () => {
  it('shows nothing when nothing is asked', () => {
    const d = mount(WorkflowBringDialog, { props: { closing: null }, global: { stubs } })
    expect(d.text()).toBe('')
  })

  it('offers to bring the workflow into the new working dir, or to close it', async () => {
    const d = mount(WorkflowBringDialog, { props: { closing }, global: { stubs } })
    expect(d.find('[data-testid="workflow-bring-bring"]').text()).toBe('Bring it into /b')
    await d.find('[data-testid="workflow-bring-bring"]').trigger('click')
    await d.find('[data-testid="workflow-bring-close"]').trigger('click')
    expect(d.emitted('bring')).toHaveLength(1)
    expect(d.emitted('close')).toHaveLength(1)
    expect(d.find('[data-testid="workflow-bring-results"]').exists()).toBe(false)
    expect(d.find('[data-testid="workflow-bring-study"]').exists()).toBe(false)
  })

  it('says where earlier results stay and names the working dir own workflow', () => {
    const d = mount(WorkflowBringDialog, {
      props: { closing: { ...closing, results: '/tmp/cuflynx_uploads/run', study_workflow: '/b/w.json' } },
      global: { stubs },
    })
    expect(d.find('[data-testid="workflow-bring-results"]').text()).toContain('/tmp/cuflynx_uploads/run')
    expect(d.find('[data-testid="workflow-bring-study"]').text()).toBe('/b/w.json')
  })
})
