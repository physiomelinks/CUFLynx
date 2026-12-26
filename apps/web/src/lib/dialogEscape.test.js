import { afterEach, describe, expect, it } from 'vitest'
import { defineComponent, h, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import Dialog from 'primevue/dialog'
import { installDialogEscape } from './dialogEscape'

// Two real PrimeVue dialogs, the inner opened from the outer, as Add from dataset is opened
// from the obs_data editor.
const Nested = defineComponent({
  props: { innerClosable: { type: Boolean, default: true } },
  setup(props) {
    const outer = ref(true)
    const inner = ref(true)
    return () => h('div', [
      h(Dialog, { visible: outer.value, 'onUpdate:visible': (v) => (outer.value = v), modal: true, header: 'Outer' },
        () => [h('input', { 'data-testid': 'outer-field' }),
          h(Dialog, { visible: inner.value, 'onUpdate:visible': (v) => (inner.value = v), modal: true,
            header: 'Inner', closable: props.innerClosable }, () => h('input', { 'data-testid': 'inner-field' }))]),
    ])
  },
})

let uninstall = () => {}
let wrapper = null
afterEach(() => { uninstall(); wrapper?.unmount(); document.body.innerHTML = '' })

async function open(props = {}) {
  wrapper = mount(Nested, { props, attachTo: document.body, global: { plugins: [PrimeVue] } })
  await nextTick(); await nextTick()
  // PrimeVue binds its Escape listener as a dialog enters; jsdom runs no transitions.
  for (const d of wrapper.findAllComponents(Dialog)) d.vm.bindGlobalListeners()
  return wrapper
}
const headers = () => [...document.querySelectorAll('.p-dialog-title')].map((t) => t.textContent)
const escape = (target) => target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', bubbles: true }))

describe('installDialogEscape', () => {
  it('without it, PrimeVue closes both dialogs on one Escape', async () => {
    await open()
    expect(headers()).toEqual(['Outer', 'Inner'])
    escape(document.body); await nextTick(); await nextTick()
    expect(headers()).toEqual([])
  })

  it('one Escape closes only the topmost dialog, the next one the dialog behind it', async () => {
    uninstall = installDialogEscape()
    await open()
    escape(document.body); await nextTick(); await nextTick()
    expect(headers()).toEqual(['Outer'])
    escape(document.querySelector('[data-testid=outer-field]')); await nextTick(); await nextTick()
    expect(headers()).toEqual([])
  })

  it('an Escape from a field inside the topmost dialog closes only that dialog', async () => {
    uninstall = installDialogEscape()
    await open()
    escape(document.querySelector('[data-testid=inner-field]')); await nextTick(); await nextTick()
    expect(headers()).toEqual(['Outer'])
  })

  it('a topmost dialog with no close button stays open, and so does the one behind', async () => {
    uninstall = installDialogEscape()
    await open({ innerClosable: false })
    escape(document.body); await nextTick(); await nextTick()
    expect(headers()).toEqual(['Outer', 'Inner'])
  })
})
