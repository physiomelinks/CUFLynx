import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkflowRunProgress from './WorkflowRunProgress.vue'

afterEach(() => vi.useRealTimers())

describe('WorkflowRunProgress', () => {
  it('lists each step of the run with its mark, cost and time', () => {
    vi.useFakeTimers()
    vi.setSystemTime(100_000)
    const w = mount(WorkflowRunProgress, { props: { state: 'running', steps: [
      { id: 'fit', state: 'done', kind: 'calibration', best_cost: 0.012345, duration_s: 42 },
      { id: 'sobol', state: 'running', kind: 'sensitivity', started_at: 100 - 7 },
      { id: 'uq', state: 'queued' },
    ] } })
    expect(w.find('h4').text()).toBe('Workflow: Running · 1 of 3 steps done')
    const fit = w.find('[data-testid="workflow-run-step-fit"]')
    expect(fit.find('.pi').classes()).toContain('pi-check')
    expect(fit.text()).toContain('cost 0.01235')
    expect(fit.text()).toContain('42 s')
    const sobol = w.find('[data-testid="workflow-run-step-sobol"]')
    expect(sobol.find('.pi').classes()).toContain('pi-spinner')
    expect(sobol.text()).toContain('7 s')
    expect(w.find('[data-testid="workflow-run-step-uq"] .pi').classes()).toContain('pi-clock')
  })

  it("says how the run ended, and CA's error", () => {
    const w = mount(WorkflowRunProgress, { props: { state: 'error', error: 'step uq: no data',
      steps: [{ id: 'uq', state: 'failed' }] } })
    expect(w.find('h4').text()).toContain('Failed')
    expect(w.find('[data-testid="workflow-run-step-uq"] .pi').classes()).toContain('pi-times')
    expect(w.text()).toContain('step uq: no data')
  })

  it('shows nothing before a run', () => {
    expect(mount(WorkflowRunProgress).find('[data-testid="workflow-run-progress"]').exists()).toBe(false)
  })
})
