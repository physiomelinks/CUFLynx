import { describe, it, expect, vi } from 'vitest'
import { mount } from '@vue/test-utils'

vi.mock('vue-chartjs', () => ({ Bar: { name: 'Bar', props: ['data', 'options', 'plugins'], render: () => null } }))

import MetricPanel from './MetricPanel.vue'

const BARS = [
  { label: 'f(V) · rest', unit: 'per_s', observed: 4, std: 0.4, model: 3.5 },
  { label: 'g(V)', unit: 's', observed: 2, std: null, model: null },
]

describe('MetricPanel (#8)', () => {
  it('draws one bar chart per item: the target with its std beside the model', () => {
    const wrapper = mount(MetricPanel, { props: { title: 'Observables without a trace', bars: BARS } })
    expect(wrapper.findAll('[data-testid="metric-label"]').map((w) => w.text())).toEqual(['f(V) · rest', 'g(V)'])
    const [first] = wrapper.findAllComponents({ name: 'Bar' })
    expect(first.props('data').labels).toEqual(['data', 'model'])
    expect(first.props('data').datasets[0].data).toEqual([4, 3.5])
    expect(first.props('options').plugins.errorBars.std).toBe(0.4)
    expect(first.props('options').scales.y.title.text).toBe('per_s')
    // the whisker is inside the axis
    expect(first.props('options').scales.y.suggestedMax).toBeCloseTo(4.4)
  })

  it('writes both numbers under each chart, so a model value of 0 (no bar) still shows', () => {
    const bars = [{ ...BARS[0], model: 0 }, BARS[1], { label: 'h(V)', unit: 's', observed: null, std: null, model: 1 }]
    const values = mount(MetricPanel, { props: { bars } })
      .findAll('[data-testid="metric-values"]')
      .map((w) => w.text().replace(/\s+/g, ' '))
    expect(values).toEqual([
      'data 4 ± 0.4 · model 0 per_s',
      'data 2 · model no value yet s',
      'no target · model 1 s',
    ])
  })

  it('says when an item has no model value yet', () => {
    const wrapper = mount(MetricPanel, { props: { bars: BARS } })
    expect(wrapper.findAll('[data-testid="metric-no-model"]')).toHaveLength(1)
  })
})
