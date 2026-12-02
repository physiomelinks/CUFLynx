import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkflowMiniMap from './WorkflowMiniMap.vue'

// calib-1 -> sobol-1 and mcmc-1 (both take from it); sliders-1 on its own
const STEPS = [
  { id: 'calib-1' },
  { id: 'sobol-1', kind: 'sensitivity', result_from: 'calib-1' },
  { id: 'mcmc-1', kind: 'uq', start_from: 'calib-1' },
  { id: 'sliders-1', kind: 'set', set: [] },
]

function map(props = {}) {
  return mount(WorkflowMiniMap, { props: { steps: STEPS, states: {}, ...props } })
}

const titles = (col) => col.findAll('button').map((b) => b.attributes('title'))

describe('WorkflowMiniMap', () => {
  it("draws one dot per step, in the chart's columns", () => {
    const m = map()
    const cols = m.findAll('[data-testid="workflow-minimap-col"]')
    expect(cols.map(titles)).toEqual([['calib-1', 'sliders-1'], ['sobol-1', 'mcmc-1']])
    expect(m.find('[data-testid="workflow-minimap-sobol-1"]').attributes('title')).toBe('sobol-1')
  })

  it('colours each dot by its state and highlights the current step', () => {
    const m = map({ states: { 'calib-1': 'done', 'mcmc-1': 'failed' }, current: 'mcmc-1' })
    expect(m.find('[data-testid="workflow-minimap-calib-1"]').attributes('data-state')).toBe('done')
    expect(m.find('[data-testid="workflow-minimap-sobol-1"]').attributes('data-state')).toBe('not_run')
    const current = m.findAll('.wf-mm-dot.current')
    expect(current).toHaveLength(1)
    expect(current[0].attributes('data-testid')).toBe('workflow-minimap-mcmc-1')
    expect(current[0].attributes('aria-current')).toBe('step')
  })

  it('a click on a dot asks to open that step', async () => {
    const m = map({ current: 'calib-1' })
    await m.find('[data-testid="workflow-minimap-sobol-1"]').trigger('click')
    expect(m.emitted('open')).toEqual([['sobol-1']])
  })

  it("follows the chart's layout: a step placed in a later column stays there", () => {
    const m = map({ layout: { positions: { 'sliders-1': { col: 3, row: 0 } } } })
    const cols = m.findAll('[data-testid="workflow-minimap-col"]')
    expect(titles(cols.at(-1))).toEqual(['sliders-1'])
  })
})
