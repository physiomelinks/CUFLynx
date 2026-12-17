import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkflowBar from './WorkflowBar.vue'

describe('WorkflowBar', () => {
  it('on the plain study, is one button at the right end: "Workflows", nothing else', async () => {
    const bar = mount(WorkflowBar)
    const entry = bar.find('[data-testid="workflow-enter"]')
    expect(entry.text()).toBe('Workflows')
    expect(entry.find('i.pi-sitemap').exists()).toBe(true)
    expect(entry.classes()).toContain('wf-door')
    // no breadcrumb, no "New workflow" chip, no way out
    expect(bar.element.children).toHaveLength(1)
    expect(bar.find('[data-testid="workflow-toggle"]').exists()).toBe(false)
    expect(bar.find('[data-testid="workflow-mode"]').exists()).toBe(false)
    expect(bar.find('[data-testid="workflow-exit"]').exists()).toBe(false)
    await entry.trigger('click')
    expect(bar.emitted('enter')).toHaveLength(1)
  })

  it('with a workflow loaded behind the study (a panel Run made it), the way in reads "View workflow"', async () => {
    const bar = mount(WorkflowBar, { props: { loaded: true } })
    const entry = bar.find('[data-testid="workflow-enter"]')
    expect(entry.text()).toBe('View workflow')
    expect(entry.attributes('title')).toContain("study's workflow")
    await entry.trigger('click')
    expect(bar.emitted('enter')).toHaveLength(1)
  })

  it('at the chart with none loaded, "Exit workflows" is where the way in was and leaves', async () => {
    const bar = mount(WorkflowBar, { props: { level: 'chart' } })
    const root = bar.find('[data-testid="workflow-toggle"]')
    expect(root.element.tagName).toBe('SPAN')
    expect(root.text()).toBe('Workflows')
    const exit = bar.find('[data-testid="workflow-exit"]')
    expect(exit.text()).toBe('Exit workflows')
    expect(exit.classes()).toContain('wf-door')
    expect(bar.element.lastElementChild).toBe(exit.element)
    expect(bar.find('[data-testid="workflow-enter"]').exists()).toBe(false)
    await exit.trigger('click')
    expect(bar.emitted('leave')).toHaveLength(1)
    expect(bar.emitted('close')).toBeUndefined()
  })

  it('at the chart of a loaded workflow, the root is plain text that cannot close it', async () => {
    const bar = mount(WorkflowBar, { props: { name: 'study', loaded: true, level: 'chart' } })
    const root = bar.find('[data-testid="workflow-toggle"]')
    expect(root.element.tagName).toBe('SPAN')
    expect(root.text()).toBe('Workflow: study')
    expect(bar.find('.pi-chevron-up').exists()).toBe(false)
    await root.trigger('click')
    expect(Object.keys(bar.emitted())).not.toEqual(
      expect.arrayContaining(['close', 'leave', 'enter', 'back']))
    expect(bar.find('[data-testid="workflow-crumb-step"]').exists()).toBe(false)
    expect(bar.find('[data-testid="workflow-step-details"]').exists()).toBe(false)
    expect(bar.find('[data-testid="workflow-enter"]').exists()).toBe(false)
  })

  it("inside a shared fit step, names its parts, marks the open one and opens another", async () => {
    const bar = mount(WorkflowBar, { props: { name: 'study', loaded: true, level: 'step',
      step: 'shared', parts: ['sglt1', 'nka'], part: 'nka', sharedCost: 3.874982 } })
    const chips = bar.find('[data-testid="workflow-crumb-parts"]')
    expect(chips.text()).toContain('parts')
    expect(bar.find('[data-testid="workflow-crumb-part-nka"]').attributes('aria-selected')).toBe('true')
    expect(bar.find('[data-testid="workflow-crumb-shared-cost"]').text()).toBe('shared fit cost 3.875')
    await bar.find('[data-testid="workflow-crumb-part-nka"]').trigger('click')
    expect(bar.emitted('part')).toBeUndefined()
    await bar.find('[data-testid="workflow-crumb-part-sglt1"]').trigger('click')
    expect(bar.emitted('part')).toEqual([['sglt1']])
    // another step has no chips
    const plain = mount(WorkflowBar, { props: { loaded: true, level: 'step', step: 'nka' } })
    expect(plain.find('[data-testid="workflow-crumb-parts"]').exists()).toBe(false)
  })

  it('with a workflow loaded, "Exit workflows" at the right end closes it', async () => {
    const bar = mount(WorkflowBar, { props: { name: 'study', loaded: true, level: 'chart' } })
    const exit = bar.find('[data-testid="workflow-exit"]')
    expect(exit.text()).toBe('Exit workflows')
    expect(exit.classes()).toContain('wf-door')
    expect(bar.element.lastElementChild).toBe(exit.element)
    await exit.trigger('click')
    expect(bar.emitted('close')).toHaveLength(1)
    expect(bar.emitted('leave')).toBeUndefined()
  })

  it('names no step to edit: the highlighted box on the chart does that', () => {
    const bar = mount(WorkflowBar, { props: { name: 'enterocyte', loaded: true, level: 'chart' } })
    expect(bar.find('[data-testid="workflow-mode"]').exists()).toBe(false)
    expect(bar.find('[data-testid="workflow-mode-step"]').exists()).toBe(false)
    // at the left only the root; at the right Exit workflows
    expect(bar.element.children).toHaveLength(2)
    expect(bar.find('.wf-nav').element.children).toHaveLength(1)
    expect(bar.find('[data-testid="workflow-toggle"]').text()).toBe('Workflow: enterocyte')
  })

  it('inside a step: "Workflow: study › calib-1", the root back to the chart, and its Details', async () => {
    const bar = mount(WorkflowBar, { props: { name: 'study', loaded: true, level: 'step', step: 'calib-1' } })
    const root = bar.find('[data-testid="workflow-toggle"]')
    expect(root.element.tagName).toBe('BUTTON')
    expect(root.text()).toBe('Workflow: study')
    expect(bar.find('[data-testid="workflow-crumb-step"]').text()).toBe('calib-1')
    await root.trigger('click')
    expect(bar.emitted('back')).toHaveLength(1)
    expect(bar.emitted('close')).toBeUndefined()
    await bar.find('[data-testid="workflow-step-details"]').trigger('click')
    expect(bar.emitted('details')).toHaveLength(1)
    expect(bar.element.lastElementChild).toBe(bar.find('[data-testid="workflow-exit"]').element)
  })
})
