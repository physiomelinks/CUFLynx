import { describe, it, expect, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('../lib/api', () => ({ listDir: vi.fn(), makeDir: vi.fn() }))

import FileBrowserDialog from './FileBrowserDialog.vue'
import { listDir, makeDir } from '../lib/api'

// Render the PrimeVue Dialog inline (no teleport) and Button as a real button.
const ButtonStub = {
  props: ['disabled', 'label', 'icon', 'size', 'text', 'title'],
  emits: ['click'],
  template:
    '<button :disabled="disabled" v-bind="$attrs" @click="$emit(\'click\')">{{ label }}</button>',
}
const DialogStub = {
  props: ['visible'],
  template: '<div v-if="visible"><slot /><slot name="footer" /></div>',
}
const InputTextStub = {
  props: ['modelValue'],
  emits: ['update:modelValue'],
  template:
    '<input :value="modelValue" v-bind="$attrs" @input="$emit(\'update:modelValue\', $event.target.value)" />',
}
const stubs = { Dialog: DialogStub, Button: ButtonStub, Checkbox: true, InputText: InputTextStub }

beforeEach(() => {
  listDir.mockReset()
  makeDir.mockReset()
})

describe('FileBrowserDialog', () => {
  it('lists the home dir on open and navigates into folders', async () => {
    listDir
      .mockResolvedValueOnce({
        path: '/home/u',
        parent: '/home',
        entries: [{ name: 'proj', path: '/home/u/proj', is_dir: true }],
      })
      .mockResolvedValueOnce({
        path: '/home/u/proj',
        parent: '/home/u',
        entries: [{ name: 'run.py', path: '/home/u/proj/run.py', is_dir: false }],
      })
    const wrapper = mount(FileBrowserDialog, {
      props: { visible: true, mode: 'file' },
      global: { stubs },
    })
    await flushPromises()
    expect(listDir).toHaveBeenCalledWith(null, false) // file mode -> dirs_only false
    expect(wrapper.text()).toContain('proj')

    await wrapper.find('.fb-list li').trigger('click') // folder -> navigate
    await flushPromises()
    expect(listDir).toHaveBeenLastCalledWith('/home/u/proj', false)
    expect(wrapper.text()).toContain('run.py')
  })

  it("picks either a file or the open folder in 'any' mode", async () => {
    listDir.mockResolvedValue({
      path: '/study',
      parent: '/',
      entries: [{ name: 'm.cellml', path: '/study/m.cellml', is_dir: false }],
    })
    const wrapper = mount(FileBrowserDialog, {
      props: { visible: true, mode: 'any', startDir: '/study' },
      global: { stubs },
    })
    await flushPromises()
    expect(listDir).toHaveBeenCalledWith('/study', false) // files are listed
    expect(wrapper.find('[data-testid="fb-confirm"]').element.disabled).toBe(true)
    await wrapper.find('.fb-list li').trigger('click')
    await wrapper.find('[data-testid="fb-confirm"]').trigger('click')
    expect(wrapper.emitted('select')).toEqual([['/study/m.cellml']])
    // with a file selected, its folder can still be chosen
    await wrapper.find('[data-testid="fb-confirm-dir"]').trigger('click')
    expect(wrapper.emitted('select-dir')).toEqual([['/study']])
  })

  it('emits the selected file path and closes', async () => {
    listDir.mockResolvedValue({
      path: '/home/u',
      parent: '/home',
      entries: [{ name: 'run.py', path: '/home/u/run.py', is_dir: false }],
    })
    const wrapper = mount(FileBrowserDialog, {
      props: { visible: true, mode: 'file' },
      global: { stubs },
    })
    await flushPromises()
    await wrapper.find('.fb-list li').trigger('click') // select the file
    await wrapper.find('[data-testid="fb-confirm"]').trigger('click')
    expect(wrapper.emitted('select')[0]).toEqual(['/home/u/run.py'])
    expect(wrapper.emitted('update:visible').at(-1)).toEqual([false])
  })

  it('hides dotfiles/dot-dirs by default', async () => {
    listDir.mockResolvedValue({
      path: '/home/u',
      parent: '/home',
      entries: [
        { name: '.ssh', path: '/home/u/.ssh', is_dir: true },
        { name: 'proj', path: '/home/u/proj', is_dir: true },
        { name: '.bashrc', path: '/home/u/.bashrc', is_dir: false },
      ],
    })
    const wrapper = mount(FileBrowserDialog, {
      props: { visible: true, mode: 'file' },
      global: { stubs },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('proj')
    expect(wrapper.text()).not.toContain('.ssh')
    expect(wrapper.text()).not.toContain('.bashrc')
    expect(wrapper.findAll('.fb-list li')).toHaveLength(1)
  })

  it('in dir mode selects the current folder and requests dirs only', async () => {
    listDir.mockResolvedValue({ path: '/data/out', parent: '/data', entries: [] })
    const wrapper = mount(FileBrowserDialog, {
      props: { visible: true, mode: 'dir' },
      global: { stubs },
    })
    await flushPromises()
    expect(listDir).toHaveBeenCalledWith(null, true) // dir mode -> dirs_only true
    await wrapper.find('[data-testid="fb-confirm"]').trigger('click')
    expect(wrapper.emitted('select')[0]).toEqual(['/data/out'])
  })

  it('creates a new folder and steps into it', async () => {
    listDir
      .mockResolvedValueOnce({ path: '/data', parent: '/', entries: [] })
      .mockResolvedValueOnce({ path: '/data/runs', parent: '/data', entries: [] })
    makeDir.mockResolvedValue({ path: '/data/runs' })
    // attachTo: focus is only observable through document.activeElement when the
    // component is actually in the document.
    const wrapper = mount(FileBrowserDialog, {
      props: { visible: true, mode: 'dir' },
      global: { stubs },
      attachTo: document.body,
    })
    await flushPromises()

    await wrapper.find('[data-testid="fb-new-folder"]').trigger('click')
    const input = wrapper.find('[data-testid="fb-new-folder-name"]')
    expect(input.exists()).toBe(true)
    // Ready to type, without clicking the box you just asked for. The `autofocus`
    // attribute cannot do this: browsers honour it when the page is parsed, and
    // this input is inserted by v-if long afterwards.
    expect(document.activeElement).toBe(input.element)
    await input.setValue('runs')
    await wrapper.find('[data-testid="fb-new-folder-create"]').trigger('click')
    await flushPromises()

    expect(makeDir).toHaveBeenCalledWith('/data', 'runs')
    expect(listDir).toHaveBeenLastCalledWith('/data/runs', true) // stepped into it
    // selecting now returns the freshly created folder
    await wrapper.find('[data-testid="fb-confirm"]').trigger('click')
    expect(wrapper.emitted('select')[0]).toEqual(['/data/runs'])
  })

  it('opens at startPath\'s folder and pre-selects that file (#106)', async () => {
    listDir.mockResolvedValue({
      path: '/out',
      parent: '/',
      entries: [{ name: 'manual_params.npy', path: '/out/manual_params.npy', is_dir: false }],
    })
    const wrapper = mount(FileBrowserDialog, {
      props: { visible: true, mode: 'file', startPath: '/out/manual_params.npy' },
      global: { stubs },
    })
    await flushPromises()
    // Opened the file's folder, not the home dir.
    expect(listDir).toHaveBeenCalledWith('/out', false)
    // Confirm without clicking anything -> the pre-selected file is returned.
    await wrapper.find('[data-testid="fb-confirm"]').trigger('click')
    expect(wrapper.emitted('select')[0]).toEqual(['/out/manual_params.npy'])
  })

  it('falls back to startDir when no startPath, else home', async () => {
    listDir.mockResolvedValue({ path: '/out', parent: '/', entries: [] })
    mount(FileBrowserDialog, {
      props: { visible: true, mode: 'file', startDir: '/out' },
      global: { stubs },
    })
    await flushPromises()
    expect(listDir).toHaveBeenCalledWith('/out', false)
  })

  it('falls back to home when startDir cannot be listed', async () => {
    listDir
      .mockRejectedValueOnce({ response: { data: { detail: 'not a directory: /gone' } } })
      .mockResolvedValueOnce({ path: '/home/u', parent: '/home', entries: [] })
    const wrapper = mount(FileBrowserDialog, {
      props: { visible: true, mode: 'dir', startDir: '/gone' },
      global: { stubs },
    })
    await flushPromises()
    expect(listDir.mock.calls).toEqual([['/gone', true], [null, true]])
    expect(wrapper.text()).not.toContain('not a directory')
  })

  describe('the path box', () => {
    const WD = { path: '/wd', parent: '/', entries: [{ name: 'w.json', path: '/wd/w.json', is_dir: false }] }
    const open = () => mount(FileBrowserDialog, {
      props: { visible: true, mode: 'file', startDir: '/wd', pathBox: true },
      global: { stubs },
    })

    it('is shown only when asked for', async () => {
      listDir.mockResolvedValue(WD)
      const plain = mount(FileBrowserDialog, { props: { visible: true, mode: 'file' }, global: { stubs } })
      await flushPromises()
      expect(plain.find('[data-testid="fb-typed-path"]').exists()).toBe(false)
      const boxed = open()
      await flushPromises()
      expect(boxed.find('[data-testid="fb-typed-path"]').exists()).toBe(true)
    })

    it('a typed file path is selected with Enter, and the dialog closes', async () => {
      listDir.mockResolvedValueOnce(WD)
        .mockRejectedValueOnce({ response: { data: { detail: 'not a directory' } } })
      const wrapper = open()
      await flushPromises()
      const box = wrapper.find('[data-testid="fb-typed-path"]')
      await box.setValue(' /else/calibration_workflow.json ')
      await box.trigger('keyup.enter')
      await flushPromises()
      expect(wrapper.emitted('select')).toEqual([['/else/calibration_workflow.json']])
      expect(wrapper.emitted('update:visible')).toEqual([[false]])
    })

    it('a typed folder opens in the list, selecting nothing', async () => {
      listDir.mockResolvedValueOnce(WD).mockResolvedValueOnce({ path: '/other', parent: '/', entries: [] })
      const wrapper = open()
      await flushPromises()
      await wrapper.find('[data-testid="fb-typed-path"]').setValue('/other')
      await wrapper.find('[data-testid="fb-confirm"]').trigger('click')
      await flushPromises()
      expect(listDir).toHaveBeenLastCalledWith('/other', false)
      expect(wrapper.find('.fb-path').text()).toBe('/other')
      expect(wrapper.emitted('select')).toBeUndefined()
    })

    it('a file clicked in the list fills it, and Select picks it without listing it', async () => {
      listDir.mockResolvedValueOnce(WD)
      const wrapper = open()
      await flushPromises()
      await wrapper.find('li').trigger('click')
      expect(wrapper.find('[data-testid="fb-typed-path"]').element.value).toBe('/wd/w.json')
      await wrapper.find('[data-testid="fb-confirm"]').trigger('click')
      await flushPromises()
      expect(listDir).toHaveBeenCalledTimes(1)
      expect(wrapper.emitted('select')).toEqual([['/wd/w.json']])
    })
  })
})
