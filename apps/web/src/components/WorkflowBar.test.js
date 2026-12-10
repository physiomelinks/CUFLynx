import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkflowBar from './WorkflowBar.vue'

const NEW_WORKFLOW = { mode: 'new_workflow', step: null, text: 'Settings for a new workflow' }

describe('WorkflowBar', () => {
  it('on the plain study, is one button at the right end: "Workflows", nothing else', async () => {
    const bar = mount(WorkflowBar, { props: { summary: NEW_WORKFLOW } })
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

  it('reads "[Editing] sglt1": the chip, then the step it changes, after the breadcrumb', () => {
    const bar = mount(WorkflowBar, { props: {
      name: 'enterocyte', loaded: true, level: 'chart',
      summary: { mode: 'edit', step: 'sglt1', text: 'Changing step sglt1 of enterocyte' },
    } })
    expect(bar.find('[data-testid="workflow-mode"]').text()).toBe('Editing')
    expect(bar.find('[data-testid="workflow-mode-step"]').text()).toBe('sglt1')
    // at the left the root, the chip and its step; at the right Exit workflows: no model
    // name, no step tabs
    expect(bar.element.children).toHaveLength(2)
    expect(bar.find('.wf-nav').element.children).toHaveLength(3)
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

  it('says when the next run adds a step or starts a workflow', () => {
    for (const [mode, words] of [['new_step', 'New step'], ['new_workflow', 'New workflow']]) {
      const bar = mount(WorkflowBar, { props: { level: 'chart', summary: { mode, step: null, text: '' } } })
      expect(bar.find('[data-testid="workflow-mode"]').attributes('data-mode')).toBe(mode)
      expect(bar.find('[data-testid="workflow-mode"]').text()).toBe(words)
    }
    // a new step put on the chart is named: "[New step] new-1"
    const bar = mount(WorkflowBar, { props: { level: 'chart', summary: { mode: 'new_step', step: 'new-1', text: '' } } })
    expect(bar.find('[data-testid="workflow-mode-step"]').text()).toBe('new-1')
  })
})
