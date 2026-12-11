import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import PythonDerivationForm from './PythonDerivationForm.vue'

const ROW = { name: 'heart/E_ratio', value: 0.8, units: '' }
const EXISTING = {
  name: 'e_ratio',
  outputs: { ratio: 'heart/E_ratio' },
  inputs: { e: { parameter: 'heart/E_max' }, map: { data_item: 'MAP' } },
  fixed_constants: [{ name: 'frac', value: 0.02, units: '', origin: 'measured', data_reference: 'smith2001' }],
  source: 'def derive(inputs, units):\n    return {"ratio": inputs["e"] * inputs["frac"]}\n',
  comment: 'a fit',
}
const tid = (id) => `[data-testid="${id}"]`
const mountIt = (props) => mount(PythonDerivationForm, { props: { row: ROW, parameters: ['heart/E_max', 'heart/E_ratio'], ...props } })

describe('PythonDerivationForm', () => {
  it('sends the derivation it is given: inputs, fixed constants and the function', async () => {
    const save = vi.fn().mockResolvedValue('')
    const d = mountIt({ save })
    expect(d.find(tid('python-derivation-name')).element.value).toBe('E_ratio_derivation')
    expect(d.find(tid('python-derivation-symbol')).element.value).toBe('E_ratio')
    expect(d.find(tid('python-derivation-source')).element.value).toContain('"E_ratio"')
    // a parameter input lists the target's other values, never the one it sets
    const targets = d.findAll(`${tid('python-derivation-input-target-0')} option`).map((o) => o.element.value)
    expect(targets).toEqual(['', 'heart/E_max'])
    await d.find(tid('python-derivation-input-target-0')).setValue('heart/E_max')
    await d.find(tid('python-derivation-add-constant')).trigger('click')
    await d.find(tid('python-derivation-constant-name-0')).setValue('frac')
    await d.find(tid('python-derivation-constant-value-0')).setValue('0.02')
    await d.find(tid('python-derivation-constant-reason-0')).setValue('a typical ratio')
    await d.find(tid('python-derivation-form')).trigger('submit')
    await flushPromises()
    expect(save).toHaveBeenCalledWith({ output: 'heart/E_ratio', derivation: {
      name: 'E_ratio_derivation', symbol: 'E_ratio', source: expect.stringContaining('def derive'),
      inputs: { x: { parameter: 'heart/E_max' } },
      fixed_constants: [{ name: 'frac', value: 0.02, units: '', origin: 'set_by_hand',
                          reason: 'a typical ratio', data_reference: '' }],
      comment: '' } })
    expect(d.emitted('done')).toHaveLength(1)
  })

  it("is filled in from the target's own derivation, which keeps its name and can be removed", async () => {
    const save = vi.fn().mockResolvedValue('')
    const remove = vi.fn().mockResolvedValue('')
    const d = mountIt({ existing: EXISTING, save, remove })
    expect(d.find(tid('python-derivation-name')).element.value).toBe('e_ratio')
    expect(d.find(tid('python-derivation-name')).attributes('disabled')).toBeDefined()
    expect(d.find(tid('python-derivation-symbol')).element.value).toBe('ratio')
    expect(d.find(tid('python-derivation-input-target-1')).element.value).toBe('MAP')
    expect(d.find(tid('python-derivation-constant-reference-0')).element.value).toBe('smith2001')
    await d.find(tid('python-derivation-form')).trigger('submit')
    await flushPromises()
    const sent = save.mock.calls[0][0].derivation
    expect(sent.inputs).toEqual({ e: { parameter: 'heart/E_max' }, map: { data_item: 'MAP' } })
    expect(sent.fixed_constants[0]).toMatchObject({ name: 'frac', value: 0.02, origin: 'measured',
                                                    data_reference: 'smith2001' })
    expect(sent.source).toBe(EXISTING.source)
    await d.find(tid('python-derivation-remove')).trigger('click')
    await flushPromises()
    expect(remove).toHaveBeenCalledWith('e_ratio')
  })

  it('offers no Remove for a new derivation', () => {
    const d = mountIt({ save: vi.fn(), remove: vi.fn() })
    expect(d.find(tid('python-derivation-remove')).exists()).toBe(false)
  })

  it("shows why the server refused it, and stays open", async () => {
    const save = vi.fn().mockResolvedValue('derivation scale (CellML) sets heart/E_ratio')
    const d = mountIt({ save })
    await d.find(tid('python-derivation-form')).trigger('submit')
    await flushPromises()
    expect(d.find(tid('python-derivation-error')).text()).toContain('derivation scale (CellML)')
    expect(d.emitted('done')).toBeUndefined()
  })
})
