import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkflowBar from './WorkflowBar.vue'

describe('WorkflowBar', () => {
  it('with no workflow loaded, is one entry to the workflows: no dropdown', async () => {
    const bar = mount(WorkflowBar)
    const entry = bar.find('[data-testid="workflow-toggle"]')
    expect(entry.element.tagName).toBe('BUTTON')
    expect(entry.text()).toBe('Workflows: open or start one')
    expect(entry.find('i.pi-sitemap').exists()).toBe(true)
    expect(bar.find('.pi-chevron-down').exists()).toBe(false)
    expect(bar.find('[data-testid="workflow-close"]').exists()).toBe(false)
    await entry.trigger('click')
    expect(bar.emitted('enter')).toHaveLength(1)
  })

  it('at the chart with none loaded, offers "Back to the study"', async () => {
    const bar = mount(WorkflowBar, { props: { level: 'chart' } })
    expect(bar.find('[data-testid="workflow-toggle"]').element.tagName).toBe('SPAN')
    await bar.find('[data-testid="workflow-leave"]').trigger('click')
    expect(bar.emitted('leave')).toHaveLength(1)
    expect(bar.find('[data-testid="workflow-close"]').exists()).toBe(false)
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
    expect(bar.find('[data-testid="workflow-leave"]').exists()).toBe(false)
  })

  it('Close workflow, at the right end, asks to close it', async () => {
    const bar = mount(WorkflowBar, { props: { name: 'study', loaded: true, level: 'chart' } })
    const close = bar.find('[data-testid="workflow-close"]')
    expect(close.text()).toBe('Close workflow')
    expect(close.find('i.pi-times').exists()).toBe(true)
    expect(bar.element.lastElementChild).toBe(close.element)
    await close.trigger('click')
    expect(bar.emitted('close')).toHaveLength(1)
  })

  it('reads "[Editing] sglt1": the chip, then the step it changes', () => {
    const bar = mount(WorkflowBar, { props: {
      name: 'enterocyte', loaded: true, level: 'chart',
      summary: { mode: 'edit', step: 'sglt1', text: 'Changing step sglt1 of enterocyte' },
    } })
    expect(bar.find('[data-testid="workflow-mode"]').text()).toBe('Editing')
    expect(bar.find('[data-testid="workflow-mode-step"]').text()).toBe('sglt1')
    // the root, the chip, its step and Close workflow: no model name, no step tabs
    expect(bar.element.children).toHaveLength(4)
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
    expect(bar.find('[data-testid="workflow-close"]').exists()).toBe(true)
  })

  it('says when the next run adds a step or starts a workflow', () => {
    for (const [mode, words] of [['new_step', 'New step'], ['new_workflow', 'New workflow']]) {
      const bar = mount(WorkflowBar, { props: { summary: { mode, step: null, text: '' } } })
      expect(bar.find('[data-testid="workflow-mode"]').attributes('data-mode')).toBe(mode)
      expect(bar.find('[data-testid="workflow-mode"]').text()).toBe(words)
    }
    // a new step put on the chart is named: "[New step] new-1"
    const bar = mount(WorkflowBar, { props: { summary: { mode: 'new_step', step: 'new-1', text: '' } } })
    expect(bar.find('[data-testid="workflow-mode-step"]').text()).toBe('new-1')
  })
})
