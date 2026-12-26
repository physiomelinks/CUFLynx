import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import Dialog from 'primevue/dialog'
import Select from 'primevue/select'
import { installDialogEscape } from './dialogEscape'

// Two real PrimeVue dialogs, the inner opened from the outer, as Add from dataset is opened
// from the obs_data editor.
const Nested = defineComponent({
  props: { innerClosable: { type: Boolean, default: true }, log: { type: Array, default: () => [] } },
  setup(props) {
    const outer = ref(true)
    const inner = ref(true)
    return () => h('div', [
      h(Dialog, { visible: outer.value, 'onUpdate:visible': (v) => { props.log.push('outer'); outer.value = v }, modal: true, header: 'Outer' },
        () => [h('input', { 'data-testid': 'outer-field' }),
          h(Dialog, { visible: inner.value, 'onUpdate:visible': (v) => { props.log.push('inner'); inner.value = v }, modal: true,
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
// As PrimeVue's onBeforeLeave marks a closing modal dialog's mask for its leave transition.
const markLeaving = (title) => [...document.querySelectorAll('.p-dialog')]
  .find((d) => d.querySelector('.p-dialog-title').textContent === title)
  .parentElement.classList.add('p-overlay-mask-leave-active')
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

  it('an Escape during the topmost dialog\'s leave transition closes the dialog behind it, once', async () => {
    uninstall = installDialogEscape()
    const log = []
    await open({ log })
    markLeaving('Inner')
    escape(document.body); await nextTick(); await nextTick()
    // the leaving dialog is neither picked nor reached by PrimeVue's own listener
    expect(log).toEqual(['outer'])
  })

  it('an Escape while every dialog is leaving closes nothing', async () => {
    uninstall = installDialogEscape()
    const log = []
    await open({ log })
    markLeaving('Inner'); markLeaving('Outer')
    escape(document.body); await nextTick(); await nextTick()
    expect(log).toEqual([])
  })

  describe('a focused Select in a dialog, as Settings\' Colour scheme', () => {
    // jsdom has no matchMedia, which the Select reads for its overlay.
    beforeAll(() => vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} })))
    afterAll(() => vi.unstubAllGlobals())
    const WithSelect = defineComponent({
      setup() {
        const shown = ref(true)
        return () => h(Dialog, { visible: shown.value, 'onUpdate:visible': (v) => { shown.value = v }, modal: true, header: 'Settings' },
          () => h(Select, { options: ['light', 'dark'], modelValue: 'light' }))
      },
    })
    async function openWithSelect() {
      wrapper = mount(WithSelect, { attachTo: document.body, global: { plugins: [PrimeVue] } })
      await nextTick(); await nextTick()
      wrapper.findComponent(Dialog).vm.bindGlobalListeners()
      return document.querySelector('.p-select [aria-expanded]')
    }

    it('without it, an Escape on the closed list reaches no dialog (PrimeVue\'s Select stops it)', async () => {
      escape(await openWithSelect()); await nextTick(); await nextTick()
      expect(headers()).toEqual(['Settings'])
    })

    it('an Escape on the closed list closes the dialog', async () => {
      uninstall = installDialogEscape()
      escape(await openWithSelect()); await nextTick(); await nextTick()
      expect(headers()).toEqual([])
    })

    it('an Escape on the open list closes only the list', async () => {
      uninstall = installDialogEscape()
      const field = await openWithSelect()
      const select = wrapper.findComponent(Select).vm
      select.show(); await nextTick()
      expect(field.getAttribute('aria-expanded')).toBe('true')
      escape(field)
      await new Promise((r) => setTimeout(r, 0)); await nextTick()   // the Select hides on a timeout
      expect(field.getAttribute('aria-expanded')).toBe('false')
      expect(headers()).toEqual(['Settings'])
    })
  })
})
