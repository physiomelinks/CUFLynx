import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkflowChoiceDialog from './WorkflowChoiceDialog.vue'

const stubs = {
  Dialog: {
    props: ['visible'],
    template: '<div v-if="visible" data-testid="dialog"><slot /><slot name="footer" /></div>',
  },
  Button: {
    props: ['label', 'icon', 'disabled', 'text'],
    emits: ['click'],
    template: '<button v-bind="$attrs" :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>',
  },
  RadioButton: {
    props: ['modelValue', 'value'],
    emits: ['update:modelValue'],
    template: '<input type="radio" :checked="modelValue === value" @change="$emit(\'update:modelValue\', value)" />',
  },
}

const ask = {
  dir: '/repo',
  chosen: '/repo/system_models/c/enterocyte/parameterisations/uncalibrated/e_workflow.json',
  choices: [
    { path: '/repo/workflow/study/calibration_workflow.json', name: 'study', steps: [{ id: 'a' }] },
    { path: '/repo/system_models/c/enterocyte/parameterisations/uncalibrated/e_workflow.json',
      name: 'enterocyte', steps: [{ id: 'a' }, { id: 'b' }] },
  ],
}

const mountDialog = (props) => mount(WorkflowChoiceDialog, { props, global: { stubs } })

describe('WorkflowChoiceDialog', () => {
  it('lists every workflow and opens the one last chosen unless another is picked', async () => {
    const wrapper = mountDialog({ ask })
    expect(wrapper.text()).toContain('This working dir has 2 workflows')
    expect(wrapper.text()).toContain('enterocyte (2 steps)')
    expect(wrapper.text()).toContain(
      'system_models/c/enterocyte/parameterisations/uncalibrated/e_workflow.json')
    expect(wrapper.text()).not.toContain('/repo/system_models')
    await wrapper.get('[data-testid="workflow-choice-open"]').trigger('click')
    expect(wrapper.emitted('choose')).toEqual([[ask.chosen]])

    await wrapper.get('[data-testid="workflow-choice-study"] input').trigger('change')
    await wrapper.get('[data-testid="workflow-choice-open"]').trigger('click')
    expect(wrapper.emitted('choose')[1]).toEqual([ask.choices[0].path])
  })

  it('shows nothing until asked, and cancel opens none', async () => {
    const wrapper = mountDialog({ ask: null })
    expect(wrapper.find('[data-testid="dialog"]').exists()).toBe(false)
    await wrapper.setProps({ ask })
    await wrapper.get('[data-testid="workflow-choice-cancel"]').trigger('click')
    expect(wrapper.emitted('cancel')).toHaveLength(1)
    expect(wrapper.emitted('choose')).toBeUndefined()
  })
})
