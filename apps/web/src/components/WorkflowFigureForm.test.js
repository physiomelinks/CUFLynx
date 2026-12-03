import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import WorkflowFigureForm from './WorkflowFigureForm.vue'

// what /api/workflow/figure_functions answers, trimmed to what the form reads
const OFFERED = {
  functions: [
    { function: 'figures/standard_figures.py:best_fit', standard: true, name: 'best_fit',
      parameters: ['fit'], doc: 'each data_item against the calibrated model' },
    { function: 'figures/standard_figures.py:mcmc_diagnostics', standard: true,
      name: 'mcmc_diagnostics', parameters: ['chain'], doc: '' },
    { function: 'figures/mine.py:draw', standard: false, name: 'draw',
      parameters: ['scan', 'fit'], doc: '' },
  ],
  kinds: {
    best_fit: { step_kinds: ['calibration'], description: 'the best fit' },
    mcmc_chain: { step_kinds: ['calibration'], description: 'the chain' },
    values: { step_kinds: ['calibration', 'set', 'combine'], description: 'values' },
    sweep: { step_kinds: ['sweep', 'simulate'], description: 'the sweep' },
  },
}
const STEPS = [{ id: 'fit-a' }, { id: 'fit-b', kind: 'calibration' }, { id: 'scan', kind: 'sweep' },
  { id: 'old-fig', kind: 'figure' }]

async function form(props) {
  const f = mount(WorkflowFigureForm, {
    props: { draft: 'new-1', steps: STEPS, load: vi.fn(async () => OFFERED),
      save: vi.fn(async () => ''), ...props },
    global: { plugins: [PrimeVue], stubs: { Dialog: { props: ['header'],
      template: '<div><h2 data-testid="header">{{ header }}</h2><slot /><slot name="footer" /></div>' } } },
  })
  await flushPromises()
  return f
}
const pick = (f, id, value) => f.find(`[data-testid="${id}"]`).setValue(value)

describe('WorkflowFigureForm', () => {
  it('groups the standard figures apart from the scripts beside the workflow', async () => {
    const f = await form()
    const groups = f.findAll('[data-testid="workflow-figure-function"] optgroup')
    expect(groups.map((g) => g.attributes('label'))).toEqual(
      ['Standard figures (libcuflynx)', 'Scripts beside the workflow'])
    expect(groups[1].text()).toContain('figures/mine.py:draw')
  })

  it('reads an input named like a kind (or like its one-input function) from the latest step giving it', async () => {
    const f = await form()
    await pick(f, 'workflow-figure-function', 'figures/standard_figures.py:best_fit')
    expect(f.find('[data-testid="workflow-figure-doc"]').text()).toContain('calibrated model')
    expect(f.find('[data-testid="workflow-figure-step-fit"]').element.value).toBe('fit-b')
    expect(f.find('[data-testid="workflow-figure-kind-fit"]').element.value).toBe('best_fit')
    // a figure step is never offered as one to read
    expect(f.find('[data-testid="workflow-figure-step-fit"]').text()).not.toContain('old-fig')
  })

  it('offers only the kinds the chosen step gives, and waits until every input has both', async () => {
    const save = vi.fn(async () => '')
    const f = await form({ save })
    await pick(f, 'workflow-figure-function', 'figures/mine.py:draw')
    const button = () => f.find('[data-testid="workflow-figure-save"]')
    expect(button().attributes('disabled')).toBeDefined()
    // a sweep gives one kind, so it is chosen
    await pick(f, 'workflow-figure-step-scan', 'scan')
    expect(f.find('[data-testid="workflow-figure-kind-scan"]').element.value).toBe('sweep')
    // a calibration gives several: none is guessed for a parameter not named like one
    await pick(f, 'workflow-figure-step-fit', 'fit-a')
    const kinds = f.findAll('[data-testid="workflow-figure-kind-fit"] option').map((o) => o.element.value)
    expect(kinds).toEqual(['', 'best_fit', 'mcmc_chain', 'values'])
    expect(button().attributes('disabled')).toBeDefined()
    await pick(f, 'workflow-figure-kind-fit', 'values')
    await pick(f, 'workflow-figure-description', 'scan and fit')
    await button().trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledWith({ draft: 'new-1', function: 'figures/mine.py:draw',
      inputs: { scan: { step: 'scan', kind: 'sweep' }, fit: { step: 'fit-a', kind: 'values' } },
      description: 'scan and fit' })
    expect(f.emitted('close')).toHaveLength(1)
  })

  it("shows CA's reason when it refuses, and stays open", async () => {
    const f = await form({ save: async () => 'the parameters of "draw" are [...]' })
    await pick(f, 'workflow-figure-function', 'figures/standard_figures.py:best_fit')
    await f.find('[data-testid="workflow-figure-save"]').trigger('click')
    await flushPromises()
    expect(f.find('[data-testid="workflow-figure-why"]').text()).toContain('parameters of')
    expect(f.emitted('close')).toBeUndefined()
  })

  describe('Create your own', () => {
    const TEMPLATE = 'def draw(scan, out_dir):\n    ...\n'
    const PATH = '/w/workflow/study/figures/new_1.py'
    function own(props = {}) {
      return form({
        openScript: vi.fn(async () => ({ script: 'figures/new_1.py', path: PATH, text: TEMPLATE, exists: false })),
        writeScript: vi.fn(async () => ({ script: 'figures/new_1.py', path: PATH,
          functions: [{ function: 'figures/new_1.py:draw', name: 'draw', parameters: ['scan'] }] })),
        plot: vi.fn(async () => ({ path: PATH, files: ['draw.png', 'scores.csv'] })),
        ...props,
      })
    }

    it('opens a template for the inputs named, says where it is saved, and plots it below', async () => {
      const f = await own()
      await pick(f, 'workflow-figure-function', '__new__')
      expect(f.find('[data-testid="workflow-figure-script-name"]').element.value).toBe('new_1')
      // the latest readable step gives one kind, so the input is read from it and named by it
      expect(f.find('[data-testid="workflow-figure-own-step-0"]').element.value).toBe('scan')
      expect(f.find('[data-testid="workflow-figure-own-name-0"]').element.value).toBe('sweep')
      await pick(f, 'workflow-figure-own-name-0', 'scan')
      await f.find('[data-testid="workflow-figure-open"]').trigger('click')
      await flushPromises()
      const props = f.props()
      expect(props.openScript).toHaveBeenCalledWith({ name: 'new_1',
        inputs: { scan: { kind: 'sweep', step: 'scan' } }, description: '' })
      expect(f.find('[data-testid="workflow-figure-path"]').text()).toContain(PATH)
      const editor = f.find('[data-testid="workflow-figure-script"]')
      expect(editor.element.value).toBe(TEMPLATE)
      await editor.setValue('def draw(scan, out_dir):\n    return ["draw.png"]\n')
      await f.find('[data-testid="workflow-figure-plot"]').trigger('click')
      await flushPromises()
      expect(props.plot).toHaveBeenCalledWith({ name: 'new_1', function: 'draw',
        text: 'def draw(scan, out_dir):\n    return ["draw.png"]\n',
        inputs: { scan: { kind: 'sweep', step: 'scan' } } })
      const shown = f.find('[data-testid="workflow-figure-plots"]')
      expect(shown.find('img').attributes('src')).toMatch(/^\/api\/workflow\/figure_preview\?name=draw\.png&v=/)
      expect(shown.find('a').text()).toBe('scores.csv')
      expect(f.find('[data-testid="workflow-figure-path"]').text()).toMatch(/^Saved in/)
    })

    it("shows the script's error from Plot and keeps the editor", async () => {
      const f = await own({ plot: vi.fn(async () => {
        throw { response: { data: { detail: 'ValueError: no such column' } } }
      }) })
      await pick(f, 'workflow-figure-function', '__new__')
      await f.find('[data-testid="workflow-figure-open"]').trigger('click')
      await flushPromises()
      await f.find('[data-testid="workflow-figure-plot"]').trigger('click')
      await flushPromises()
      expect(f.find('[data-testid="workflow-figure-why"]').text()).toContain('no such column')
      expect(f.find('[data-testid="workflow-figure-script"]').exists()).toBe(true)
      expect(f.find('[data-testid="workflow-figure-plots"]').exists()).toBe(false)
    })

    it('saves the script, then makes the step draw it with the inputs named', async () => {
      const save = vi.fn(async () => '')
      const f = await own({ save })
      await pick(f, 'workflow-figure-function', '__new__')
      const button = () => f.find('[data-testid="workflow-figure-save"]')
      // a second input with no kind yet, then a name taken twice: not ready
      await f.find('[data-testid="workflow-figure-own-add"]').trigger('click')
      await pick(f, 'workflow-figure-own-step-1', 'fit-a')
      expect(f.find('[data-testid="workflow-figure-open"]').attributes('disabled')).toBeDefined()
      await pick(f, 'workflow-figure-own-kind-1', 'values')
      expect(f.find('[data-testid="workflow-figure-own-name-1"]').element.value).toBe('values')
      await pick(f, 'workflow-figure-own-name-1', 'sweep')
      expect(f.find('[data-testid="workflow-figure-open"]').attributes('disabled')).toBeDefined()
      await pick(f, 'workflow-figure-own-name-1', 'fit')
      await f.find('[data-testid="workflow-figure-open"]').trigger('click')
      await flushPromises()
      await button().trigger('click')
      await flushPromises()
      expect(f.props().writeScript).toHaveBeenCalledWith({ name: 'new_1', text: TEMPLATE })
      expect(save).toHaveBeenCalledWith({ draft: 'new-1', function: 'figures/new_1.py:draw',
        inputs: { sweep: { kind: 'sweep', step: 'scan' }, fit: { kind: 'values', step: 'fit-a' } },
        description: '' })
      expect(f.emitted('close')).toHaveLength(1)
    })
  })

  describe('editing a figure step', () => {
    const STEP = { id: 'fig16', kind: 'figure', function: 'figures/mine.py:draw',
      inputs: { scan: { sweep: 'scan' }, fit: { values: 'fit-a' } }, description: 'scan and fit' }

    it('opens on the step: its function, each input and its description; Save sends its id', async () => {
      const save = vi.fn(async () => '')
      const f = await form({ draft: null, step: STEP, save })
      expect(f.find('[data-testid="header"]').text()).toBe('Edit fig16')
      expect(f.find('[data-testid="workflow-figure-function"]').element.value).toBe('figures/mine.py:draw')
      expect(f.find('[data-testid="workflow-figure-step-scan"]').element.value).toBe('scan')
      expect(f.find('[data-testid="workflow-figure-kind-scan"]').element.value).toBe('sweep')
      expect(f.find('[data-testid="workflow-figure-step-fit"]').element.value).toBe('fit-a')
      expect(f.find('[data-testid="workflow-figure-kind-fit"]').element.value).toBe('values')
      expect(f.find('[data-testid="workflow-figure-description"]').element.value).toBe('scan and fit')
      const button = f.find('[data-testid="workflow-figure-save"]')
      expect(button.text()).toBe('Save')
      await pick(f, 'workflow-figure-kind-fit', 'best_fit')
      await button.trigger('click')
      await flushPromises()
      expect(save).toHaveBeenCalledWith({ stepId: 'fig16', function: 'figures/mine.py:draw',
        inputs: { scan: { step: 'scan', kind: 'sweep' }, fit: { step: 'fit-a', kind: 'best_fit' } },
        description: 'scan and fit' })
      expect(f.emitted('close')).toHaveLength(1)
    })

    it("still shows a step whose function is no longer listed, with the step's inputs", async () => {
      const f = await form({ draft: null, step: { ...STEP, function: 'figures/gone.py:plot' } })
      expect(f.find('[data-testid="workflow-figure-function"]').element.value).toBe('figures/gone.py:plot')
      expect(f.find('[data-testid="workflow-figure-step-fit"]').element.value).toBe('fit-a')
    })
  })

  it('says why when the figures cannot be listed', async () => {
    const f = await form({ load: async () => { throw new Error('no workflow is open') } })
    expect(f.find('[data-testid="workflow-figure-load-error"]').text()).toContain('no workflow')
  })
})
