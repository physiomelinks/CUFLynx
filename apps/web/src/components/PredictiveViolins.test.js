import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import PredictiveViolins from './PredictiveViolins.vue'

const condition = (over = {}) => ({
  item: 'max V', condition: 'Experiment 0', name: 'control', measured: 20, std: 2, n: 100,
  min: 10, q25: 14, median: 15, q75: 16, max: 18,
  density: { y: [10, 14, 18], width: [0.1, 1, 0.1] }, ...over,
})
const OUTPUTS = [
  { label: 'max V', conditions: [condition(), condition({ condition: 'Experiment 1', name: '' })] },
  { label: 'min V', conditions: [condition({ item: 'min V' })] },
]
const show = (props) => mount(PredictiveViolins, { props: { outputs: OUTPUTS, ...props } })
const at = (w, sel, name = 'y1') => Number(w.find(sel).attributes(name))
// [y, half width] of each point of one side of a violin
const outline = (w, sel) => {
  const points = w.find(sel).attributes('d').slice(1, -1).split('L').map((p) => p.split(',').map(Number))
  const middle = (points[0][0] + points.at(-1)[0]) / 2
  return points.slice(0, points.length / 2).map(([x, y]) => [y, middle - x])
}

describe('PredictiveViolins', () => {
  it('draws a violin per condition, named, with the values in a table', () => {
    const w = show()
    const violins = w.findAll('[data-testid="violin"]')
    expect(violins).toHaveLength(2)
    expect(violins[0].findAll('.violin-name').map((t) => t.text())).toEqual(['Experiment 0', 'control'])
    expect(violins[0].find('title').text()).toContain('Measured: 20 ± 2')
    expect(w.find('[data-testid="violin-table"] tbody').text()).toContain('14 to 16')
    expect(w.find('[data-testid="violin-table"] tbody').text()).toContain('18.65 to 21.35')
  })

  it('puts the draws and the measurement on one axis', () => {
    const w = show()
    // The model's box runs from 14 to 16, its median is 15 and the measured mean 20.
    const perUnit = at(w, '.violin-model .violin-box', 'height') / 2
    expect(at(w, '.violin-model .violin-middle') - at(w, '.violin-data .violin-middle'))
      .toBeCloseTo(5 * perUnit, 5)
  })

  it('draws the measurement as the Gaussian of its mean and SD, and says it is assumed', () => {
    const w = show()
    const perUnit = at(w, '.violin-model .violin-box', 'height') / 2
    const mean = at(w, '.violin-data .violin-middle')
    const curve = outline(w, '.violin-data .violin-shape')
    const widest = Math.max(...curve.map(([, width]) => width))
    // 3 SD (of 2) either side, and exp(-1/2) of the widest at 1 SD
    expect(curve[0][0] - mean).toBeCloseTo(6 * perUnit, 0)
    expect(mean - curve.at(-1)[0]).toBeCloseTo(6 * perUnit, 0)
    const [, atSd] = curve.find(([y]) => Math.abs(y - (mean + 2 * perUnit)) < 0.1)
    expect(atSd / widest).toBeCloseTo(0.607, 2)
    // half of a Gaussian is within 0.6745 SD of its mean
    expect(at(w, '.violin-data .violin-box', 'height')).toBeCloseTo(2 * 0.6745 * 2 * perUnit, 5)
    expect(w.findAll('.violin-data .violin-line')).toHaveLength(0)
    const legend = w.find('[data-testid="violin-legend-data"]').text().replace(/\s+/g, ' ')
    expect(legend).toContain('assumed Gaussian')
    expect(legend).toContain('not the measured samples')
  })

  it('shows the output chosen, and keeps it when the results are replaced', async () => {
    const w = show()
    await w.find('[data-testid="violin-output"]').setValue(1)
    expect(w.findAll('[data-testid="violin"]')).toHaveLength(1)
    await w.setProps({ outputs: [OUTPUTS[1], OUTPUTS[0]] })
    expect(w.findAll('[data-testid="violin"]')).toHaveLength(1)
    await w.setProps({ outputs: [OUTPUTS[0]] })
    expect(w.findAll('[data-testid="violin"]')).toHaveLength(2)
  })

  it('names the unit only when every condition has the same one', async () => {
    const w = show({ items: { 'max V': { unit: 'mV' } } })
    expect(w.find('[data-testid="violin-unit"]').text()).toBe('mV')
    const mixed = [{ label: 'V', conditions: [condition(), condition({ item: 'other' })] }]
    await w.setProps({ outputs: mixed, items: { 'max V': { unit: 'mV' }, other: { unit: 'V' } } })
    expect(w.find('[data-testid="violin-unit"]').exists()).toBe(false)
  })

  it('draws a condition with equal draws and no SD', () => {
    const flat = condition({ min: 5, q25: 5, median: 5, q75: 5, max: 5, measured: 5, std: 0, density: null })
    const w = show({ outputs: [{ label: 'x', conditions: [flat] }] })
    expect(w.find('.violin-shape').exists()).toBe(false)
    expect(w.find('.violin-data .violin-box').exists()).toBe(false)
    expect(w.findAll('.violin-data circle')).toHaveLength(1)
    expect(w.html()).not.toContain('NaN')
  })

  it('draws no Gaussian for data given as a distribution', () => {
    const w = show({ items: { 'max V': { prob_dist_params: { counts: [3, 4] } } } })
    expect(w.findAll('.violin-data .violin-shape')).toHaveLength(0)
    expect(w.findAll('.violin-data circle')).toHaveLength(2)
    expect(w.find('[data-testid="violin-legend-dot"]').exists()).toBe(true)
    expect(w.text()).not.toContain('18.65 to 21.35')
    expect(show().find('[data-testid="violin-legend-dot"]').exists()).toBe(false)
  })

  it('adds the item measured where two conditions have the same name', () => {
    const items = ['spike_frequency_of_soma_early', 'spike_frequency_of_soma_late', 'other']
    const w = show({ outputs: [{ label: 'x', conditions: items.map((item, i) => (
      condition({ item, condition: `Experiment ${i === 2 ? 1 : 0}` }))) }] })
    const rows = w.findAll('[data-testid="violin-table"] tbody tr').map((r) => r.find('td').text())
    expect(rows).toEqual([`Experiment 0: control: ${items[0]}`, `Experiment 0: control: ${items[1]}`,
      'Experiment 1: control'])
    const violins = w.findAll('[data-testid="violin"]')
    expect(violins.map((v) => v.find('title').text().split('\n')[0])).toEqual(rows)
    const axis = violins.map((v) => v.findAll('.violin-name').map((t) => t.text()))
    expect(axis[0]).toHaveLength(3)
    expect(axis[0][2]).not.toBe(axis[1][2])
    expect(axis[2]).toEqual(['Experiment 1', 'control'])
  })

  it('keeps sub-experiments apart in the axis names', () => {
    const w = show({ outputs: [{ label: 'x', conditions: [condition({ condition: 'Experiment 0, sub-experiment 1' })] }] })
    expect(w.findAll('.violin-name').map((t) => t.text())).toEqual(['Experiment 0', 'sub-experiment 1', 'control'])
  })
})
