import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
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
const heads = (m) => m.findAll('[data-testid="workflow-minimap-head"]').map((h) => h.text())

// {state: colour} of a component's `.<cls>[data-state='...'] { background: #... }` rules
function stateColours(file, cls) {
  const css = readFileSync(new URL(file, import.meta.url), 'utf8')
  const rule = new RegExp(`((?:\\.${cls}\\[data-state='\\w+'\\],?\\s*)+)\\{ background: (#\\w+); \\}`, 'g')
  const out = {}
  for (const m of css.matchAll(rule)) {
    for (const s of m[1].matchAll(/data-state='(\w+)'/g)) out[s[1]] = m[2]
  }
  return out
}

describe('WorkflowMiniMap', () => {
  it("draws one dot per step, in the chart's columns", () => {
    const m = map()
    const cols = m.findAll('[data-testid="workflow-minimap-col"]')
    expect(cols.map(titles)).toEqual([['calib-1', 'sliders-1'], ['sobol-1', 'mcmc-1']])
    expect(m.find('[data-testid="workflow-minimap-sobol-1"]').attributes('title')).toBe('sobol-1')
  })

  it('heads each column with its stage, and its kind when its steps share one', () => {
    expect(heads(map())).toEqual(['Stage 1', 'Stage 2'])
    const one = map({ steps: [{ id: 'calib-1' }, { id: 'calib-2', start_from: 'calib-1' }] })
    expect(heads(one)).toEqual(['Stage 1 · calibration', 'Stage 2 · calibration'])
  })

  it('heads the steps after the target "Outputs"', () => {
    const m = map({ steps: [{ id: 'calib-1' }, { id: 'sweep-1', kind: 'sweep' }] })
    expect(heads(m)).toEqual(['Stage 1 · calibration', 'Outputs · sweep'])
    expect(titles(m.findAll('[data-testid="workflow-minimap-col"]').at(-1))).toEqual(['sweep-1'])
  })

  it('names each step beside its dot when its column has room', () => {
    const ids = map().findAll('[data-testid="workflow-minimap-id"]').map((s) => s.text())
    expect(ids).toEqual(['calib-1', 'sliders-1', 'sobol-1', 'mcmc-1'])
  })

  it('in a crowded column names only the step open, the rest in their tooltips', () => {
    const steps = [{ id: 'calib-1' },
      ...[1, 2, 3, 4, 5, 6].map((n) => ({ id: `sobol-${n}`, kind: 'sensitivity', result_from: 'calib-1' }))]
    const m = map({ steps, current: 'sobol-4' })
    const ids = m.findAll('[data-testid="workflow-minimap-id"]').map((s) => s.text())
    expect(ids).toEqual(['calib-1', 'sobol-4'])
    expect(m.find('[data-testid="workflow-minimap-sobol-2"]').attributes('title')).toBe('sobol-2')
  })

  it('colours each dot by its state and highlights the current step', () => {
    const m = map({ states: { 'calib-1': 'done', 'mcmc-1': 'failed', 'sliders-1': 'running' },
      current: 'mcmc-1' })
    const dot = (id) => m.find(`[data-testid="workflow-minimap-${id}"] .wf-mm-dot`)
    expect(dot('calib-1').attributes('data-state')).toBe('done')
    expect(dot('sliders-1').attributes('data-state')).toBe('running')
    expect(dot('mcmc-1').attributes('data-state')).toBe('failed')
    expect(dot('sobol-1').attributes('data-state')).toBe('not_run')
    const current = m.findAll('.wf-mm-step.current')
    expect(current).toHaveLength(1)
    expect(current[0].attributes('data-testid')).toBe('workflow-minimap-mcmc-1')
    expect(current[0].attributes('aria-current')).toBe('step')
  })

  it("gives each state the colour of the chart boxes' dot", () => {
    const chart = stateColours('./WorkflowDiagram.vue', 'wf-dot')
    expect(Object.keys(chart)).toEqual(
      expect.arrayContaining(['done', 'stale', 'running', 'queued', 'failed']))
    expect(stateColours('./WorkflowMiniMap.vue', 'wf-mm-dot')).toEqual(chart)
  })

  it('ends with a key of the dot colours', () => {
    const legend = map().find('[data-testid="workflow-minimap-legend"]')
    expect(legend.text().replace(/\s+/g, ' ').trim()).toBe('running done failed not run')
    expect(legend.findAll('.wf-mm-dot').map((d) => d.attributes('data-state')))
      .toEqual(['running', 'done', 'failed', 'not_run'])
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
