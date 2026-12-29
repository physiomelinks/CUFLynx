import { expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import StepSettingsList from './StepSettingsList.vue'

it('shows the open step expanded and the others folded, and follows the open step', async () => {
  const list = mount(StepSettingsList, { props: {
    steps: [{ id: 'a' }, { id: 'b', kind: 'set' }],
    settings: { a: [{ block: 'solver_info', key: 'rtol', value: 1e-8, from: 'step' },
                    { block: 'optimiser_options', key: 'seed', value: 3, from: 'workflow' }], b: [] },
    openStep: 'a',
  } })
  const open = () => ['a', 'b'].map((id) => list.find(`[data-testid="step-settings-${id}"]`).element.open)
  expect(open()).toEqual([true, false])
  const rows = list.findAll('tr').map((r) => r.findAll('td').map((c) => c.text()))
  expect(rows).toEqual([['rtol', '1e-8', 'its own'], ['optimiser_options: seed', '3', "the workflow's"]])
  expect(list.text()).toContain('it runs no model')
  await list.setProps({ openStep: 'b' })
  expect(open()).toEqual([false, true])
})
