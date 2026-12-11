import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkflowKey from './WorkflowKey.vue'

describe('WorkflowKey', () => {
  it('names only the categories on the chart, in their order, and nothing when none', async () => {
    const key = mount(WorkflowKey, { props: { present: ['failed', 'cal', 'inherited'] } })
    expect(key.findAll('.k').map((k) => k.classes()[1])).toEqual(['cal', 'inherited', 'failed'])
    expect(key.text()).not.toContain('surrogate')
    await key.setProps({ present: [] })
    expect(key.find('[data-testid="workflow-key"]').exists()).toBe(false)
  })
})
