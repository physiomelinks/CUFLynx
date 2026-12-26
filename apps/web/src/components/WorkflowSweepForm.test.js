import { describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import WorkflowSweepForm from './WorkflowSweepForm.vue'

const dialog = { props: ['header'],
  template: '<div><h2 data-testid="header">{{ header }}</h2><slot /><slot name="footer" /></div>' }
const CANDIDATES = { candidates: [
  { name: 'm/alpha', min: 0.1, max: 7 }, { name: 'm/beta', min: 0.001, max: 2 },
  { name: 'm/x+m/y', min: 1, max: 2 }] }

function form(props) {
  return mount(WorkflowSweepForm, {
    props: { draft: 'new-5', load: vi.fn(async () => CANDIDATES), obsData: 'lv_obs_data.json',
      parametersOffered: ['m/alpha', 'm/gamma'], save: vi.fn(async () => ''), ...props },
    global: { plugins: [PrimeVue], stubs: { Dialog: dialog } },
  })
}

async function name(f, i, value) {
  const input = f.findAll('[data-testid="workflow-sweep-name"]')[i]
  await input.setValue(value)
  await input.trigger('change')
}

describe('WorkflowSweepForm', () => {
  it("offers the params_for_id's single names first, then the model's other constants", async () => {
    const f = form()
    await flushPromises()
    const offered = f.findAll('datalist option').map((o) => o.attributes('value'))
    expect(offered).toEqual(['m/alpha', 'm/beta', 'm/gamma'])
  })

  it("fills a params_for_id parameter's bounds in as its range, and counts the runs", async () => {
    const save = vi.fn(async () => '')
    const f = form({ save })
    await flushPromises()
    await name(f, 0, 'm/alpha')
    expect(f.find('[data-testid="workflow-sweep-mode"]').element.value).toBe('range')
    expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('5 runs')
    // a parameter the params_for_id does not bound: multiples of its own value
    await f.find('[data-testid="workflow-sweep-add"]').trigger('click')
    await name(f, 1, 'm/gamma')
    expect(f.findAll('[data-testid="workflow-sweep-factors"]')[0].element.value).toBe('0.5, 1, 2')
    expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('15 runs')
    await f.find('input[value="one_at_a_time"]').setValue()
    expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('8 runs')
    await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith({ draft: 'new-5', design: 'one_at_a_time', parameters: {
      'm/alpha': { min: 0.1, max: 7, points: 5, scale: 'linear' },
      'm/gamma': { factors: [0.5, 1, 2] } } })
    expect(f.emitted('close')).toEqual([[]])
  })

  it('spaces a range over orders of magnitude by ratio', async () => {
    const f = form()
    await flushPromises()
    await name(f, 0, 'm/beta')
    expect(f.find('.sw-scale').element.value).toBe('log')
  })

  it('says what is missing rather than saving, and shows why the server refused', async () => {
    const save = vi.fn(async () => 'its model has no parameter "m/nope"')
    const f = form({ save })
    await flushPromises()
    await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
    expect(f.find('[data-testid="workflow-sweep-error"]').text()).toContain('at least one parameter')
    await name(f, 0, 'm/nope')
    await f.find('[data-testid="workflow-sweep-factors"]').setValue('two')
    await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
    expect(f.find('[data-testid="workflow-sweep-error"]').text()).toContain('give the multiples as numbers')
    expect(save).not.toHaveBeenCalled()
    await f.find('[data-testid="workflow-sweep-factors"]').setValue('1 2')
    await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
    await flushPromises()
    expect(f.find('[data-testid="workflow-sweep-error"]').text()).toContain('no parameter "m/nope"')
    expect(f.emitted('close')).toBeUndefined()
  })

  it('without an obs_data it cannot be added, and its button asks for one to be written', async () => {
    const f = form({ obsData: '' })
    await flushPromises()
    expect(f.find('[data-testid="workflow-sweep-obs"]').text()).toContain('needs an obs_data')
    expect(f.find('[data-testid="workflow-sweep-save"]').attributes('disabled')).toBeDefined()
    const button = f.find('[data-testid="workflow-sweep-edit-obs"]')
    expect(button.text()).toContain('Write its obs_data')
    await button.trigger('click')
    expect(f.emitted('edit-obs-data')).toHaveLength(1)
  })

  it('moves the parameters of one group together: one axis in the count, sent as zip', async () => {
    const save = vi.fn(async () => '')
    const f = form({ save })
    await flushPromises()
    // one parameter: nothing to group with
    await name(f, 0, 'm/alpha')
    expect(f.find('[data-testid="workflow-sweep-group"]').exists()).toBe(false)
    for (const [i, n] of [[1, 'm/beta'], [2, 'm/gamma']]) {
      await f.find('[data-testid="workflow-sweep-add"]').trigger('click')
      await name(f, i, n)
    }
    // alpha 5 points, beta 5 points (log), gamma 3 multiples: 75 combinations
    expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('75 runs')
    const group = () => f.findAll('[data-testid="workflow-sweep-group"]')
    expect(group().map((g) => g.findAll('option').map((o) => o.text())[1])).toEqual(
      ['with group A', 'with group A', 'with group A'])
    await group()[0].setValue('A')
    // a group of one is refused, not saved
    await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
    expect(f.find('[data-testid="workflow-sweep-error"]').text()).toContain('Group A has only m/alpha')
    await group()[1].setValue('A')
    expect(f.find('[data-testid="workflow-sweep-zip-hint"]').exists()).toBe(true)
    expect(f.find('.sw-design').text()).toContain('one parameter or group at a time')
    // alpha and beta move together: 5 points, times gamma's 3
    expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('15 runs')
    await f.find('input[value="one_at_a_time"]').setValue()
    expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('8 runs')
    await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith({ draft: 'new-5', design: 'one_at_a_time', parameters: {
      'm/alpha': { min: 0.1, max: 7, points: 5, scale: 'linear' },
      'm/beta': { min: 0.001, max: 2, points: 5, scale: 'log' },
      'm/gamma': { factors: [0.5, 1, 2] } }, zip: [['m/alpha', 'm/beta']] })
  })

  it('refuses a group whose parameters take different numbers of values', async () => {
    const save = vi.fn(async () => '')
    const f = form({ save })
    await flushPromises()
    await name(f, 0, 'm/alpha')
    await f.find('[data-testid="workflow-sweep-add"]').trigger('click')
    await name(f, 1, 'm/gamma')
    for (const g of f.findAll('[data-testid="workflow-sweep-group"]')) await g.setValue('A')
    await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
    expect(f.find('[data-testid="workflow-sweep-error"]').text()).toBe(
      'Group A moves m/alpha, m/gamma together, so each needs the same number of values (now 5, 3).')
    expect(save).not.toHaveBeenCalled()
    // no run count while the group cannot run: the reason instead
    expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toContain('the same number of values')
    await f.find('[data-testid="workflow-sweep-factors"]').setValue('0.5, 0.75, 1, 1.5, 2')
    expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('5 runs')
    await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledOnce()
  })

  it('a group left with one parameter is cleared, so it does not come back with a new row', async () => {
    const f = form()
    await flushPromises()
    await name(f, 0, 'm/alpha')
    await f.find('[data-testid="workflow-sweep-add"]').trigger('click')
    await name(f, 1, 'm/beta')
    for (const g of f.findAll('[data-testid="workflow-sweep-group"]')) await g.setValue('A')
    await f.findAll('.sw-row')[1].find('button').trigger('click')
    await f.find('[data-testid="workflow-sweep-add"]').trigger('click')
    await name(f, 1, 'm/gamma')
    expect(f.findAll('[data-testid="workflow-sweep-group"]').map((g) => g.element.value)).toEqual(['', ''])
    expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('15 runs')
  })

  it('a grouped name cleared and retyped keeps both groups', async () => {
    const save = vi.fn(async () => '')
    const f = form({ save })
    await flushPromises()
    await name(f, 0, 'm/alpha')
    await f.find('[data-testid="workflow-sweep-add"]').trigger('click')
    await name(f, 1, 'm/gamma')
    for (const g of f.findAll('[data-testid="workflow-sweep-group"]')) await g.setValue('A')
    await name(f, 1, '')
    await name(f, 1, 'm/gamma')
    expect(f.findAll('[data-testid="workflow-sweep-group"]').map((g) => g.element.value)).toEqual(['A', 'A'])
    await f.find('[data-testid="workflow-sweep-factors"]').setValue('0.5, 0.75, 1, 1.5, 2')
    expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('5 runs')
    await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
    await flushPromises()
    expect(save.mock.calls[0][0]).toMatchObject({ zip: [['m/alpha', 'm/gamma']] })
  })

  it('shows the full parameter name on hover', async () => {
    const f = form()
    await flushPromises()
    await name(f, 0, 'Lotka_Volterra_module/alpha')
    expect(f.find('[data-testid="workflow-sweep-name"]').attributes('title')).toBe('Lotka_Volterra_module/alpha')
  })

  describe('editing a simulate or sweep step', () => {
    const SWEEP = { id: 'scan', kind: 'sweep', on_target: true, obs_data: 'data/scan_obs_data.json',
      sweep: { parameters: { 'm/alpha': { min: 0.5, max: 2, points: 3, scale: 'log' },
        'm/beta': { factors: [0.5, 2] }, 'm/gamma': { values: [1, 3] } },
      design: 'one_at_a_time', outputs: ['m/x', 'm/y'] } }

    it('opens on the step: its ranges, design, outputs and obs_data; Save sends its id', async () => {
      const save = vi.fn(async () => '')
      const f = form({ draft: null, step: SWEEP, save, obsData: '' })
      await flushPromises()
      expect(f.find('[data-testid="header"]').text()).toBe('Edit scan')
      expect(f.find('[data-testid="workflow-sweep-obs"]').text()).toContain('data/scan_obs_data.json')
      expect(f.find('[data-testid="workflow-sweep-outputs"]').element.value).toBe('m/x, m/y')
      const names = f.findAll('[data-testid="workflow-sweep-name"]').map((i) => i.element.value)
      expect(names).toEqual(['m/alpha', 'm/beta', 'm/gamma'])
      expect(f.findAll('[data-testid="workflow-sweep-mode"]').map((m) => m.element.value))
        .toEqual(['range', 'factors', 'values'])
      expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('7 runs')
      const button = f.find('[data-testid="workflow-sweep-save"]')
      expect(button.text()).toBe('Save')
      expect(button.attributes('disabled')).toBeUndefined()
      await f.find('[data-testid="workflow-sweep-values"]').setValue('1, 2, 4')
      await f.find('[data-testid="workflow-sweep-outputs"]').setValue('m/x')
      await button.trigger('click')
      await flushPromises()
      expect(save).toHaveBeenCalledWith({ stepId: 'scan', design: 'one_at_a_time', outputs: ['m/x'],
        parameters: { 'm/alpha': { min: 0.5, max: 2, points: 3, scale: 'log' },
          'm/beta': { factors: [0.5, 2] }, 'm/gamma': { values: [1, 2, 4] } } })
      expect(f.emitted('close')).toEqual([[]])
    })

    it("opens on the step's groups and keeps them on Save; ungrouped, it sends no zip", async () => {
      const save = vi.fn(async () => '')
      const step = { ...SWEEP, sweep: { ...SWEEP.sweep, parameters: { ...SWEEP.sweep.parameters,
        'm/beta': { factors: [0.5, 1, 2] } }, zip: [['m/alpha', 'm/beta']] } }
      const f = form({ draft: null, step, save, obsData: '' })
      await flushPromises()
      const group = () => f.findAll('[data-testid="workflow-sweep-group"]')
      expect(group().map((g) => g.element.value)).toEqual(['A', 'A', ''])
      // alpha and beta (3 each) as one axis, then gamma's 2, one at a time
      expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('5 runs')
      await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
      await flushPromises()
      expect(save.mock.calls[0][0].zip).toEqual([['m/alpha', 'm/beta']])
      await group()[1].setValue('')
      await group()[0].setValue('')
      await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
      await flushPromises()
      expect(save.mock.calls[1][0]).not.toHaveProperty('zip')
    })

    it('a simulate step opens with nothing swept, saves as one run, and can become a sweep', async () => {
      const save = vi.fn(async () => '')
      const sim = { id: 'run', kind: 'simulate', on_target: true, obs_data: 'data/run_obs_data.json',
        simulate: { outputs: ['m/x'] } }
      const f = form({ draft: null, step: sim, save })
      await flushPromises()
      expect(f.findAll('[data-testid="workflow-sweep-name"]')).toHaveLength(0)
      expect(f.find('[data-testid="workflow-sweep-runs"]').text()).toBe('1 run')
      await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
      await flushPromises()
      expect(save).toHaveBeenLastCalledWith({ stepId: 'run', design: 'grid', outputs: ['m/x'],
        parameters: {} })
      await f.find('[data-testid="workflow-sweep-add"]').trigger('click')
      await name(f, 0, 'm/alpha')
      await f.find('[data-testid="workflow-sweep-save"]').trigger('click')
      await flushPromises()
      expect(save).toHaveBeenLastCalledWith({ stepId: 'run', design: 'grid', outputs: ['m/x'],
        parameters: { 'm/alpha': { min: 0.1, max: 7, points: 5, scale: 'linear' } } })
    })
  })
})
