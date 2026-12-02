import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import WorkingDirSwitchDialog from './WorkingDirSwitchDialog.vue'
import { workingDirFromUrl } from '../lib/workingDir'

const stubs = {
  Dialog: { props: ['visible'], template: '<div v-if="visible"><slot /><slot name="footer" /></div>' },
  Button: {
    props: ['label', 'disabled', 'loading'],
    emits: ['click'],
    template: '<button v-bind="$attrs" :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>',
  },
  Message: { template: '<div v-bind="$attrs"><slot /></div>' },
}
const ask = { from: '/a', to: '/b' }

describe('WorkingDirSwitchDialog', () => {
  it('names both working dirs and offers the two choices', async () => {
    const d = mount(WorkingDirSwitchDialog, { props: { ask }, global: { stubs } })
    expect(d.text()).toContain('/a')
    expect(d.text()).toContain('/b')
    await d.find('[data-testid="working-dir-switch-cancel-run"]').trigger('click')
    await d.find('[data-testid="working-dir-switch-new-window"]').trigger('click')
    expect(d.emitted('cancel-and-switch')).toHaveLength(1)
    expect(d.emitted('new-window')).toHaveLength(1)
    expect(d.find('[data-testid="working-dir-switch-open"]').exists()).toBe(false)
  })

  it('opens the new window from a real link the user clicks', () => {
    const url = 'http://127.0.0.1:40123/?working_dir=%2Fb'
    const d = mount(WorkingDirSwitchDialog, { props: { ask, url }, global: { stubs } })
    const link = d.find('[data-testid="working-dir-switch-open"]')
    expect(link.element.tagName).toBe('A')
    expect(link.attributes()).toMatchObject({ href: url, target: '_blank', rel: 'noopener' })
    expect(d.find('[data-testid="working-dir-switch-new-window"]').attributes('disabled')).toBeDefined()
  })

  it('shows why a window could not start', () => {
    const d = mount(WorkingDirSwitchDialog, { props: { ask, error: 'server stopped' }, global: { stubs } })
    expect(d.find('[data-testid="working-dir-switch-error"]').text()).toBe('server stopped')
  })
})

describe('a page opened on a working dir', () => {
  it('reads it from ?working_dir=', () => {
    expect(workingDirFromUrl('?working_dir=%2Fmy%20studies%2Fheart')).toBe('/my studies/heart')
    expect(workingDirFromUrl('')).toBe('')
  })
})
