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
const ys = (w, sel) => w.findAll(sel).map((e) => Number(e.attributes('y1')))

describe('PredictiveViolins', () => {
  it('draws a violin per condition, named, with the values in a table', () => {
    const w = show()
    const violins = w.findAll('[data-testid="violin"]')
    expect(violins).toHaveLength(2)
    expect(violins[0].findAll('.violin-name').map((t) => t.text())).toEqual(['Experiment 0', 'control'])
    expect(violins[0].find('title').text()).toContain('Measured: 20 ± 2')
    expect(w.find('[data-testid="violin-table"] tbody').text()).toContain('14 to 16')
  })

  it('puts the draws and the measurement on one axis', () => {
    const w = show()
    // The SD line runs from 22 to 18, so a unit of data is a quarter of it.
    const sd = w.find('.violin-data line')
    const perUnit = (Number(sd.attributes('y2')) - Number(sd.attributes('y1'))) / 4
    const measured = Number(w.find('circle').attributes('cy'))
    const [median] = ys(w, '.violin-median')
    expect(median - measured).toBeCloseTo(5 * perUnit, 5)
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
    const w = show({ units: { 'max V': 'mV' } })
    expect(w.find('[data-testid="violin-unit"]').text()).toBe('mV')
    const mixed = [{ label: 'V', conditions: [condition(), condition({ item: 'other' })] }]
    await w.setProps({ outputs: mixed, units: { 'max V': 'mV', other: 'V' } })
    expect(w.find('[data-testid="violin-unit"]').exists()).toBe(false)
  })

  it('draws a condition with equal draws and no SD', () => {
    const flat = condition({ min: 5, q25: 5, median: 5, q75: 5, max: 5, measured: 5, std: 0, density: null })
    const w = show({ outputs: [{ label: 'x', conditions: [flat] }] })
    expect(w.find('.violin-shape').exists()).toBe(false)
    expect(w.findAll('.violin-data line')).toHaveLength(0)
    expect(w.html()).not.toContain('NaN')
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
