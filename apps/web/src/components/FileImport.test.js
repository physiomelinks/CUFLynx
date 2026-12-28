import { describe, it, expect, vi, beforeEach, afterEach, afterAll } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'

vi.mock('../lib/api', () => ({
  uploadOmex: vi.fn(),
  uploadCellML: vi.fn(),
  fetchModelFile: vi.fn(),
  uploadObsData: vi.fn(),
  uploadParamsForId: vi.fn(),
  getObsDataOptions: vi.fn(),
  fetchExampleModel: vi.fn(),
  editModelSource: vi.fn(),
  sendToPhlynx: vi.fn(),
  phlynxBestFitAvailable: vi.fn(async () => true),
  peekInbox: vi.fn(),
  acceptInbox: vi.fn(),
  rejectInbox: vi.fn(),
  openStudyManifest: vi.fn(),
  inspectWorkingDirZip: vi.fn(),
  extractWorkingDirZip: vi.fn(),
  getOneCopy: vi.fn(),
  setOneCopy: vi.fn(),
}))

import FileImport from './FileImport.vue'
import { PHLYNX_URL, phlynxOpenUrl } from '../lib/examples'
import {
  uploadCellML,
  fetchModelFile,
  uploadObsData,
  uploadParamsForId,
  fetchExampleModel,
  editModelSource,
  uploadOmex,
  sendToPhlynx,
  peekInbox,
  acceptInbox,
  rejectInbox,
  openStudyManifest,
  inspectWorkingDirZip,
  extractWorkingDirZip,
  phlynxBestFitAvailable,
} from '../lib/api'

// Real <button> stub so the Edit button's disabled state + click are observable;
// EditParamsDialog stub renders only when opened.
const ButtonStub = {
  props: ['label', 'disabled', 'icon', 'size', 'text', 'title'],
  emits: ['click'],
  // `title` is rendered, not swallowed: the Edit button's tooltip is what tells
  // the user whether it opens PhLynx or their own source file.
  template:
    '<button :disabled="disabled" :title="title" v-bind="$attrs" @click="$emit(\'click\')">{{ label }}</button>',
}
const EditParamsStub = {
  props: ['visible', 'filePrefix'],
  template: '<div v-if="visible" data-testid="edit-dialog">open</div>',
}
const EditObsStub = {
  props: ['visible', 'filePrefix'],
  template: '<div v-if="visible" data-testid="edit-obs-dialog">open</div>',
}
// Exposes the visible state + a button to emit select-example, so the load flow
// through FileImport is observable without PrimeVue's Dialog internals.
const StartDialogStub = {
  props: ['visible'],
  emits: ['select-example', 'update:visible'],
  template:
    '<div v-if="visible" data-testid="start-dialog">' +
    '<button data-testid="pick-example" ' +
    "@click=\"$emit('select-example', { name: '3compartment', label: '3-compartment circulation', filename: '3compartment.omex' })\">" +
    'pick</button></div>',
}
// Renders its slot, unlike the auto stub: the error/notice banners are read for
// their *text* now that one of them has to name the path an edit was saved to.
const MessageStub = {
  props: ['severity', 'closable'],
  template: '<div><slot /></div>',
}
// PrimeVue's Dialog needs its plugin config; the send and inbox dialogs are only
// read for their text, options and buttons, so a slot-rendering stub is enough.
const DialogStub = {
  props: ['visible', 'header', 'modal', 'closable'],
  template: '<div v-if="visible" v-bind="$attrs"><slot /><slot name="footer" /></div>',
}
const stubs = {
  Message: MessageStub,
  Dialog: DialogStub,
  InputText: true,
  Button: ButtonStub,
  FileBrowserDialog: true,
  EditParamsDialog: EditParamsStub,
  EditObsDataDialog: EditObsStub,
  StartDialog: StartDialogStub,
}

const modelBrowser = (wrapper) =>
  wrapper.findAllComponents({ name: 'FileBrowserDialog' }).find((b) => b.props('mode') === 'any')

// jsdom's File has no .text(); browsers do. Stub it for obs_data JSON reads.
function jsonFile(name, text) {
  const f = new File([text], name, { type: 'application/json' })
  f.text = () => Promise.resolve(text)
  return f
}

beforeEach(() => {
  uploadCellML.mockReset()
  uploadObsData.mockReset()
  uploadParamsForId.mockReset()
  fetchExampleModel.mockReset()
  uploadOmex.mockReset()
  sendToPhlynx.mockReset()
  peekInbox.mockReset()
  acceptInbox.mockReset()
  rejectInbox.mockReset()
  peekInbox.mockResolvedValue(null)
  openStudyManifest.mockReset()
  inspectWorkingDirZip.mockReset()
  extractWorkingDirZip.mockReset()
})

// Every mount starts the inbox poll, which FileImport clears on unmount. A
// wrapper left mounted keeps polling after the file's jsdom is torn down, and
// its next tick throws "document is not defined" outside any test.
enableAutoUnmount(afterEach)

const liveIntervals = new Set()
const realSetInterval = globalThis.setInterval
const realClearInterval = globalThis.clearInterval
globalThis.setInterval = (...args) => {
  const id = realSetInterval(...args)
  liveIntervals.add(id)
  return id
}
globalThis.clearInterval = (id) => {
  liveIntervals.delete(id)
  return realClearInterval(id)
}
afterAll(() => {
  globalThis.setInterval = realSetInterval
  globalThis.clearInterval = realClearInterval
  expect(liveIntervals.size, 'intervals still running after the last test').toBe(0)
})

describe('FileImport', () => {
  // A study run from circulatory_autogen is opened from the manifest it writes beside
  // its results: the drop sets the working dir and reloads it, on any box.
  it.each(['cellml-drop', 'obs-drop', 'params-drop'])(
    'a dropped study manifest opens its study (%s)',
    async (box) => {
      openStudyManifest.mockResolvedValue({ dir: '/abs/study', study_name: 'RAAS6' })
      const wrapper = mount(FileImport, { props: { workingDir: '/w ' }, global: { stubs } })
      const text = '{"schema": 1, "study_dir": "/abs/study"}'
      await wrapper
        .find(`[data-testid="${box}"]`)
        .trigger('drop', { dataTransfer: { files: [jsonFile('RAAS6_cuflynx_study.json', text)] } })
      await flushPromises()
      expect(openStudyManifest).toHaveBeenCalledWith(text, undefined, '/w')
      expect(wrapper.emitted('update:workingDir')[0]).toEqual(['/abs/study'])
      expect(wrapper.emitted('load-working-dir')).toHaveLength(1)
      expect(uploadCellML).not.toHaveBeenCalled()
      expect(uploadObsData).not.toHaveBeenCalled()
    },
  )

  // A zipped working dir is extracted where the user says, becomes the working dir and
  // is reloaded, the path a dropped manifest takes; so its runs and settings load.
  const zipFile = (name = 'W.zip') => new File(['PK'], name, { type: 'application/zip' })
  const stagedZip = {
    kind: 'working_dir',
    token: 'a'.repeat(32),
    study_name: 'LV',
    default_dir: '/home/u/Downloads/LV',
  }

  it.each(['cellml-drop', 'obs-drop', 'params-drop'])(
    'a dropped working-dir zip is extracted and opened (%s)',
    async (box) => {
      inspectWorkingDirZip.mockResolvedValue(stagedZip)
      extractWorkingDirZip.mockResolvedValue({
        dir: '/home/u/Downloads/LV', study_name: 'LV', file_prefix: 'LV', warnings: [],
      })
      const wrapper = mount(FileImport, { global: { stubs } })
      const file = zipFile()
      await wrapper.find(`[data-testid="${box}"]`).trigger('drop', { dataTransfer: { files: [file] } })
      await flushPromises()
      expect(inspectWorkingDirZip).toHaveBeenCalledWith(file, undefined)
      // Asked first: nothing is extracted or opened until the user says where.
      const dialog = wrapper.find('[data-testid="zip-dialog"]')
      expect(dialog.exists()).toBe(true)
      expect(dialog.find('[data-testid="zip-study"]').text()).toBe('LV')
      expect(extractWorkingDirZip).not.toHaveBeenCalled()
      expect(wrapper.emitted('update:workingDir')).toBeFalsy()

      await wrapper.find('[data-testid="zip-extract"]').trigger('click')
      await flushPromises()
      expect(extractWorkingDirZip).toHaveBeenCalledWith(stagedZip.token, '/home/u/Downloads/LV', false)
      expect(wrapper.emitted('update:workingDir')[0]).toEqual(['/home/u/Downloads/LV'])
      expect(wrapper.emitted('load-working-dir')).toHaveLength(1)
      expect(wrapper.text()).toContain('Extracted W.zip to /home/u/Downloads/LV')
      expect(wrapper.find('[data-testid="zip-dialog"]').exists()).toBe(false)
      expect(uploadOmex).not.toHaveBeenCalled()
      expect(uploadCellML).not.toHaveBeenCalled()
    },
  )

  it("highlights the obs_data box while a new workflow step has none", async () => {
    const wrapper = mount(FileImport, { props: { needsObsData: true, modelId: 'm1' }, global: { stubs } })
    expect(wrapper.find('[data-testid="obs-drop"]').classes()).toContain('attention')
    expect(wrapper.find('[data-testid="obs-needed"]').text()).toContain('needs its obs_data')
    await wrapper.setProps({ needsObsData: false })
    expect(wrapper.find('[data-testid="obs-drop"]').classes()).not.toContain('attention')
    expect(wrapper.find('[data-testid="obs-needed"]').exists()).toBe(false)
  })

  it("keeps showing the files cleared for a loading box's study until its own arrive", async () => {
    const wrapper = mount(FileImport, {
      props: { modelId: 'm1', loadedObsFilename: 'a_obs.json', loadedFilename: 'a_params.json' },
      global: { stubs },
    })
    await wrapper.setProps({ loading: 'fit-b', loadedObsFilename: null, loadedFilename: null })
    expect(wrapper.find('[data-testid="obs-loaded"]').text()).toBe('a_obs.json')
    expect(wrapper.find('[data-testid="params-loaded"]').text()).toBe('a_params.json')
    await wrapper.setProps({ loadedObsFilename: 'b_obs.json' })
    expect(wrapper.find('[data-testid="obs-loaded"]').text()).toBe('b_obs.json')
    // loaded with no params_for_id: the row says so once the load is over
    await wrapper.setProps({ loading: '' })
    expect(wrapper.find('[data-testid="params-loaded"]').exists()).toBe(false)
  })

  it("names the workflow box whose study is loading, its files dimmed until it arrives", async () => {
    const wrapper = mount(FileImport, { props: { loading: 'fig16_sweep', modelId: 'm1' }, global: { stubs } })
    expect(wrapper.find('[data-testid="import-loading"]').text()).toContain('Loading fig16_sweep')
    expect(wrapper.find('.file-import').classes()).toContain('is-loading')
    await wrapper.setProps({ loading: '' })
    expect(wrapper.find('[data-testid="import-loading"]').exists()).toBe(false)
    expect(wrapper.find('.file-import').classes()).not.toContain('is-loading')
  })

  it('an OMEX dropped as a .zip is loaded as an OMEX', async () => {
    inspectWorkingDirZip.mockResolvedValue({ kind: 'omex' })
    uploadOmex.mockResolvedValue({ model_id: 'm1', variable_count: 3, warnings: [] })
    const wrapper = mount(FileImport, { global: { stubs } })
    const file = zipFile('study.zip')
    await wrapper.find('[data-testid="cellml-drop"]').trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    expect(uploadOmex).toHaveBeenCalledWith(file, '')
    expect(wrapper.emitted('model-loaded')).toHaveLength(1)
    expect(wrapper.find('[data-testid="zip-dialog"]').exists()).toBe(false)
    expect(extractWorkingDirZip).not.toHaveBeenCalled()
  })

  it('a zip the server refuses says why and opens nothing', async () => {
    inspectWorkingDirZip.mockRejectedValue({
      response: { status: 422, data: { detail: "This zip was not extracted: 'W/../x' climbs out" } },
    })
    const wrapper = mount(FileImport, { global: { stubs } })
    await wrapper.find('[data-testid="obs-drop"]').trigger('drop', { dataTransfer: { files: [zipFile()] } })
    await flushPromises()
    expect(wrapper.text()).toContain('This zip was not extracted')
    expect(wrapper.find('[data-testid="zip-dialog"]').exists()).toBe(false)
    expect(wrapper.emitted('update:workingDir')).toBeFalsy()
  })

  it('a folder already holding files is extracted into only after a second press', async () => {
    inspectWorkingDirZip.mockResolvedValue(stagedZip)
    extractWorkingDirZip
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: '/home/u/Downloads/LV already holds files.' } } })
      .mockResolvedValueOnce({
        dir: '/home/u/Downloads/LV', study_name: 'LV',
        warnings: ['This study wrote outputs outside its working dir: /data/emu'],
      })
    const wrapper = mount(FileImport, { global: { stubs } })
    await wrapper.find('[data-testid="cellml-drop"]').trigger('drop', { dataTransfer: { files: [zipFile()] } })
    await flushPromises()
    await wrapper.find('[data-testid="zip-extract"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="zip-overwrite"]').text()).toContain('already holds files')
    expect(wrapper.emitted('update:workingDir')).toBeFalsy()
    expect(wrapper.find('[data-testid="zip-extract"]').text()).toBe('Extract anyway')

    await wrapper.find('[data-testid="zip-extract"]').trigger('click')
    await flushPromises()
    expect(extractWorkingDirZip).toHaveBeenLastCalledWith(stagedZip.token, '/home/u/Downloads/LV', true)
    expect(wrapper.emitted('update:workingDir')[0]).toEqual(['/home/u/Downloads/LV'])
    expect(wrapper.text()).toContain('Extracted W.zip to /home/u/Downloads/LV')
  })

  it('a study manifest that cannot be opened says why', async () => {
    openStudyManifest.mockRejectedValue({ response: { data: { detail: 'not on this machine' } } })
    const wrapper = mount(FileImport, { global: { stubs } })
    await wrapper
      .find('[data-testid="obs-drop"]')
      .trigger('drop', { dataTransfer: { files: [jsonFile('x_cuflynx_study.json', '{}')] } })
    await flushPromises()
    expect(wrapper.text()).toContain('not on this machine')
    expect(wrapper.emitted('load-working-dir')).toBeFalsy()
  })

  it('test_cellml_drop_calls_upload', async () => {
    uploadCellML.mockResolvedValue({ model_id: 'abc', name: 'm' })
    const wrapper = mount(FileImport, { global: { stubs } })
    const file = new File(['<model/>'], 'model.cellml', { type: 'application/xml' })
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    expect(uploadCellML).toHaveBeenCalledOnce()
    expect(wrapper.emitted('model-loaded')[0][0]).toEqual({
      model_id: 'abc',
      name: 'm',
      filename: 'model.cellml',
    })
  })

  it('sends a whole bundle (main + sister files) when several are dropped', async () => {
    uploadCellML.mockResolvedValue({ model_id: 'abc', name: 'CardiovascularSystem' })
    const wrapper = mount(FileImport, { global: { stubs } })
    const files = [
      new File(['<model/>'], '3compartment.cellml', { type: 'application/xml' }),
      new File(['<model/>'], '3compartment_modules.cellml', { type: 'application/xml' }),
      new File(['<model/>'], '3compartment_units.cellml', { type: 'application/xml' }),
    ]
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files } })
    await flushPromises()
    // All files forwarded to the server (which flattens them).
    expect(uploadCellML).toHaveBeenCalledOnce()
    expect(uploadCellML.mock.calls[0][0]).toHaveLength(3)
    // The display name comes from the main .cellml.
    expect(wrapper.emitted('model-loaded')[0][0].filename).toBe('3compartment.cellml')
  })

  it('offers the folder and file pickers when a lone model is missing its sister files', async () => {
    const message =
      '3compartment.cellml imports 3compartment_modules.cellml, which were not picked with it.'
    uploadCellML.mockRejectedValue({
      response: {
        status: 422,
        data: { detail: { message, missing_imports: ['3compartment_modules.cellml'] } },
      },
    })
    const wrapper = mount(FileImport, { global: { stubs }, attachTo: document.body })
    const main = new File(['<model/>'], '3compartment.cellml', { type: 'application/xml' })
    await wrapper.find('[data-testid="cellml-drop"]').trigger('drop', { dataTransfer: { files: [main] } })
    await flushPromises()
    const shown = wrapper.find('[data-testid="import-error"]')
    expect(shown.text()).toBe(message)
    // long file names break inside the message rather than running past it
    expect(shown.classes()).toContain('import-error')
    const fileClick = vi.spyOn(wrapper.find('[data-testid="cellml-drop"] input').element, 'click')
    await wrapper.find('[data-testid="missing-sisters-folder"]').trigger('click')
    expect(modelBrowser(wrapper).props('visible')).toBe(true)
    await wrapper.find('[data-testid="missing-sisters-files"]').trigger('click')
    expect(fileClick).toHaveBeenCalledOnce()
  })

  it('offers no pickers for an upload error that names no missing files', async () => {
    uploadCellML.mockRejectedValue({ response: { status: 422, data: { detail: 'bad CellML' } } })
    const wrapper = mount(FileImport, { global: { stubs } })
    const file = new File(['<model/>'], 'm.cellml', { type: 'application/xml' })
    await wrapper.find('[data-testid="cellml-drop"]').trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    expect(wrapper.find('[data-testid="import-error"]').text()).toBe('bad CellML')
    expect(wrapper.find('[data-testid="missing-sisters"]').exists()).toBe(false)
  })

  it('sends a dropped folder whole, whatever its files, and loads it as an archive', async () => {
    uploadCellML.mockResolvedValue({
      model_id: 'abc',
      name: 'decay',
      model_filename: 'model.cellml',
      obs_data: null,
      params_for_id: null,
    })
    const wrapper = mount(FileImport, { global: { stubs } })
    const entry = (fullPath) => ({
      isFile: true,
      isDirectory: false,
      fullPath,
      file: (ok) => ok(new File(['x'], fullPath.split('/').pop())),
    })
    const children = [
      entry('/decay_study/model.cellml'),
      entry('/decay_study/document.sedml'),
      entry('/decay_study/units/ticks.cellml'),
    ]
    const folder = {
      isFile: false,
      isDirectory: true,
      fullPath: '/decay_study',
      createReader: () => ({ readEntries: (ok) => ok(children.splice(0)) }),
    }
    await wrapper.find('[data-testid="cellml-drop"]').trigger('drop', {
      dataTransfer: { items: [{ webkitGetAsEntry: () => folder }], files: [] },
    })
    await flushPromises()
    expect(uploadCellML).toHaveBeenCalledOnce()
    // The .sedml is not refused: a folder is the server's to read.
    expect(uploadCellML.mock.calls[0][0]).toHaveLength(3)
    expect(wrapper.find('[data-testid="import-error"]').exists()).toBe(false)
    expect(wrapper.emitted('model-loaded')[0][0].filename).toBe('model.cellml')
    expect(wrapper.find('[data-testid="import-notice"]').text()).toContain('Loaded decay_study')
  })

  it('opens the model browser at the working dir from the button beside the CellML box', async () => {
    const wrapper = mount(FileImport, { props: { workingDir: '/study' }, global: { stubs } })
    expect(modelBrowser(wrapper).props('visible')).toBe(false)
    await wrapper.find('[data-testid="cellml-folder-pick"]').trigger('click')
    expect(modelBrowser(wrapper).props()).toMatchObject({ visible: true, startDir: '/study' })
  })

  it('loads a file picked in the model browser as a dropped one', async () => {
    const file = new File(['<model/>'], 'm.cellml')
    fetchModelFile.mockResolvedValue(file)
    uploadCellML.mockResolvedValue({ model_id: 'abc', name: 'm' })
    const wrapper = mount(FileImport, { props: { workingDir: '/study' }, global: { stubs } })
    modelBrowser(wrapper).vm.$emit('select', '/study/m.cellml')
    await flushPromises()
    expect(fetchModelFile).toHaveBeenCalledWith('/study/m.cellml', false)
    expect(uploadCellML).toHaveBeenCalledWith([file], '/study')
    expect(wrapper.emitted('model-loaded')[0][0].filename).toBe('m.cellml')
  })

  it('loads a folder picked in the model browser as an archive', async () => {
    const zip = new File(['zip'], 'decay_study.zip')
    fetchModelFile.mockResolvedValue(zip)
    uploadOmex.mockResolvedValue({ model_id: 'abc', name: 'decay', model_filename: 'model.cellml' })
    const wrapper = mount(FileImport, { props: { workingDir: '/study' }, global: { stubs } })
    modelBrowser(wrapper).vm.$emit('select-dir', '/study/decay_study')
    await flushPromises()
    expect(fetchModelFile).toHaveBeenCalledWith('/study/decay_study', true)
    expect(uploadOmex).toHaveBeenCalledWith(zip, '/study')
    expect(wrapper.emitted('model-loaded')[0][0].filename).toBe('model.cellml')
    expect(wrapper.find('[data-testid="import-notice"]').text()).toContain('Loaded decay_study')
  })

  it('shows why a picked file or folder could not be read', async () => {
    fetchModelFile.mockRejectedValue({ response: { data: { detail: '/big holds more than 512 MB.' } } })
    const wrapper = mount(FileImport, { global: { stubs } })
    modelBrowser(wrapper).vm.$emit('select-dir', '/big')
    await flushPromises()
    expect(wrapper.find('[data-testid="import-error"]').text()).toContain('more than 512 MB')
  })

  it('accepts an EasyML .model and shows what the reader had to decide', async () => {
    // An EasyML file leaves the membrane equation out -- openCARP's tissue
    // solver owns V -- so something was invented on the way in. That is not a
    // log line; it is the one thing the user has to check.
    uploadCellML.mockResolvedValue({
      model_id: 'abc',
      name: 'Courtemanche',
      converted_from: 'Courtemanche.model',
      warnings: [
        'the file declares V as external, so it carries no membrane equation; ' +
          'dot(V) = -(Iion + i_stim) was added, with i_stim for a protocol to drive.',
      ],
    })
    const wrapper = mount(FileImport, { global: { stubs } })
    const file = new File(['V; .nodal();'], 'Courtemanche.model', { type: 'text/plain' })
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    expect(uploadCellML).toHaveBeenCalledOnce()
    expect(wrapper.find('[data-testid="import-error"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="import-warning"]').text()).toContain(
      'membrane equation',
    )
  })

  it('Edit source opens the .model for a model converted from EasyML', async () => {
    editModelSource.mockResolvedValue({
      path: '/studies/heart/user_funcs/user_model.model',
      opened: true,
      editor: 'xdg-open',
      reason: '',
      runs: false,
    })
    const wrapper = mount(FileImport, {
      props: {
        modelId: 'abc',
        convertedFrom: 'Courtemanche.model',
        workingDir: '/studies/heart',
      },
      global: { stubs },
    })
    const btn = wrapper.find('[data-testid="start-edit"]')
    expect(btn.attributes('title')).toContain('.model')
    await btn.trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="import-notice"]').text()).toContain(
      '/studies/heart/user_funcs/user_model.model',
    )
  })

  it('sends the JSON and Python files dropped with a CellML model', async () => {
    uploadCellML.mockResolvedValue({ model_id: 'm1', params: [] })
    const wrapper = mount(FileImport, { global: { stubs } })
    const files = ['toy.cellml', 'toy_python_derivations.json', 'f.py'].map((n) => new File(['x'], n))
    await wrapper.find('[data-testid="cellml-drop"]').trigger('drop', { dataTransfer: { files } })
    await flushPromises()
    expect(uploadCellML.mock.calls[0][0].map((f) => f.name)).toEqual(files.map((f) => f.name))
  })

  it('rejects a bundle if any file is not .cellml/.xml', async () => {
    const wrapper = mount(FileImport, { global: { stubs } })
    const files = [
      new File(['<model/>'], 'main.cellml', { type: 'application/xml' }),
      new File(['x'], 'notes.txt', { type: 'text/plain' }),
    ]
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files } })
    await flushPromises()
    expect(uploadCellML).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="import-error"]').exists()).toBe(true)
  })

  it('test_invalid_extension_shows_error', async () => {
    const wrapper = mount(FileImport, { global: { stubs } })
    const file = new File(['hello'], 'notes.txt', { type: 'text/plain' })
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    expect(uploadCellML).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="import-error"]').exists()).toBe(true)
  })

  // Drop order should not matter (issue #16): obs/params dropped before a
  // model is loaded are queued and attached once a model_id arrives.
  it('test_obs_dropped_before_model_is_queued_then_attached', async () => {
    uploadObsData.mockResolvedValue({ model_id: 'abc', experiment_count: 1 })
    const wrapper = mount(FileImport, { global: { stubs } }) // no modelId
    const obs = jsonFile('obs.json', '{"protocol_info":{}}')
    await wrapper
      .find('[data-testid="obs-drop"]')
      .trigger('drop', { dataTransfer: { files: [obs] } })
    await flushPromises()
    expect(uploadObsData).not.toHaveBeenCalled()
    expect(wrapper.emitted('obs-data-loaded')).toBeFalsy()
    expect(wrapper.find('[data-testid="import-notice"]').exists()).toBe(true)

    await wrapper.setProps({ modelId: 'abc' })
    await flushPromises()
    expect(uploadObsData).toHaveBeenCalledWith('abc', { protocol_info: {} })
    expect(wrapper.emitted('obs-data-loaded')[0][0]).toMatchObject({
      model_id: 'abc',
      experiment_count: 1,
      filename: 'obs.json', // attachObs now carries the filename for versioning
    })
  })

  // A workflow tab is a new model that brings its own inputs: a file loaded on
  // the previous model must not replace them, nor one already attached once.
  it('attaches a loaded obs_data or params_for_id to no later model', async () => {
    uploadObsData.mockResolvedValue({ model_id: 'abc', experiment_count: 1 })
    uploadParamsForId.mockResolvedValue({ params: [] })
    const wrapper = mount(FileImport, { global: { stubs } })
    const queued = jsonFile('queued.json', '{"protocol_info":{}}')
    await wrapper.find('[data-testid="obs-drop"]').trigger('drop', { dataTransfer: { files: [queued] } })
    await wrapper.setProps({ modelId: 'abc' })
    await flushPromises()
    const obs = jsonFile('old.json', '{"protocol_info":{}}')
    await wrapper.find('[data-testid="obs-drop"]').trigger('drop', { dataTransfer: { files: [obs] } })
    const csv = new File(['vessel_name,param_name\n'], 'p.csv', { type: 'text/csv' })
    await wrapper.find('[data-testid="params-drop"]').trigger('drop', { dataTransfer: { files: [csv] } })
    await flushPromises()
    expect(uploadObsData).toHaveBeenCalledTimes(2)
    expect(uploadParamsForId).toHaveBeenCalledTimes(1)

    await wrapper.setProps({ modelId: 'katp-tab' })
    await flushPromises()
    expect(uploadObsData).toHaveBeenCalledTimes(2)
    expect(uploadParamsForId).toHaveBeenCalledTimes(1)
  })

  // #800: a drop on a workflow step's tab is stored in the working dir, and the notice says where
  it.each([
    ['params-drop', () => new File(['{"params":[]}'], 'p.json', { type: 'application/json' })],
    ['obs-drop', () => jsonFile('o.json', '{"protocol_info":{}}')],
  ])('%s on a step tab says where the file was stored', async (box, file) => {
    const note = "Stored in inputs/params_for_id/x/. Step kir's tab opens it next time; …"
    const paths = { dropped: '/w/inputs/x/kir_p.json', step_file: '/wf/krapivinsky1998_p.json' }
    uploadParamsForId.mockResolvedValue({ params: [], stored_note: note, ...paths })
    uploadObsData.mockResolvedValue({ model_id: 'kir-tab', stored_note: note, ...paths })
    const wrapper = mount(FileImport, { props: { modelId: 'kir-tab' }, global: { stubs } })
    await wrapper.find(`[data-testid="${box}"]`).trigger('drop', { dataTransfer: { files: [file()] } })
    await flushPromises()
    const shown = wrapper.find('[data-testid="import-notice"]')
    expect(shown.text()).toBe(note)
    expect(shown.attributes('title')).toBe(
      "Stored: /w/inputs/x/kir_p.json\nThe workflow's own file: /wf/krapivinsky1998_p.json")
    const event = box === 'params-drop' ? 'params-loaded' : 'obs-data-loaded'
    expect(wrapper.emitted(event).at(-1)[0].dropped).toBe('/w/inputs/x/kir_p.json')

    uploadParamsForId.mockResolvedValue({ params: [] })
    uploadObsData.mockResolvedValue({ model_id: 'kir-tab' })
    await wrapper.find(`[data-testid="${box}"]`).trigger('drop', { dataTransfer: { files: [file()] } })
    await flushPromises()
    expect(wrapper.find('[data-testid="import-notice"]').exists()).toBe(false)
  })

  // #800: a saved edit changes the step's file, so the drop's notice goes
  it.each([
    ['params-drop', EditParamsStub, 'params-loaded'],
    ['obs-drop', EditObsStub, 'obs-data-loaded'],
  ])('%s: Save in the edit dialog clears the drop notice', async (box, dialog, event) => {
    const note = "Stored in inputs/x/. Step kir's tab opens it next time; …"
    uploadParamsForId.mockResolvedValue({ params: [], stored_note: note, dropped: '/w/x.json' })
    uploadObsData.mockResolvedValue({ model_id: 'kir-tab', stored_note: note, dropped: '/w/x.json' })
    const wrapper = mount(FileImport, { props: { modelId: 'kir-tab' }, global: { stubs } })
    const file = box === 'params-drop'
      ? new File(['{"params":[]}'], 'p.json', { type: 'application/json' })
      : jsonFile('o.json', '{"protocol_info":{}}')
    await wrapper.find(`[data-testid="${box}"]`).trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    expect(wrapper.find('[data-testid="import-notice"]').text()).toBe(note)
    wrapper.findComponent(dialog).vm.$emit('saved', { filename: 'kir_p.json' })
    await flushPromises()
    expect(wrapper.find('[data-testid="import-notice"]').exists()).toBe(false)
    expect(wrapper.emitted(event).at(-1)[0]).toEqual({ filename: 'kir_p.json' })
  })

  // #800: a row showing a file dropped on a step's tab is labelled, with the stored path as tooltip
  it.each([
    ['obs', { loadedObsFilename: 'kir_obs_data.json', loadedObsDropped: '/w/inputs/a/kir_obs_data.json' }],
    ['params', { loadedFilename: 'kir_params_for_id.json', loadedParamsDropped: '/w/inputs/a/kir_params_for_id.json' }],
  ])('the %s row says a dropped file is open', async (row, props) => {
    const wrapper = mount(FileImport, { props: { modelId: 'kir-tab', ...props }, global: { stubs } })
    const label = wrapper.find(`[data-testid="${row}-dropped"]`)
    expect(label.text()).toBe('dropped')
    expect(label.attributes('title')).toContain('/w/inputs/a/kir_')
    expect(wrapper.find(`[data-testid="${row}-loaded"]`).attributes('title')).toMatch(/^kir_.*\.json$/)
    await wrapper.setProps({ loadedObsDropped: null, loadedParamsDropped: null })
    expect(wrapper.find(`[data-testid="${row}-dropped"]`).exists()).toBe(false)
  })

  it('test_params_dropped_before_model_is_queued_then_attached', async () => {
    uploadParamsForId.mockResolvedValue({ params: [{ name: 'p' }] })
    const wrapper = mount(FileImport, { global: { stubs } })
    const csv = new File(['vessel_name,param_name\n'], 'p.csv', { type: 'text/csv' })
    await wrapper
      .find('[data-testid="params-drop"]')
      .trigger('drop', { dataTransfer: { files: [csv] } })
    await flushPromises()
    expect(uploadParamsForId).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="import-notice"]').exists()).toBe(true)

    await wrapper.setProps({ modelId: 'abc' })
    await flushPromises()
    expect(uploadParamsForId).toHaveBeenCalledWith(csv, 'abc')
    expect(wrapper.emitted('params-loaded')[0][0]).toMatchObject({
      params: [{ name: 'p' }],
      filename: 'p.csv',
    })
  })

  it('takes a params_for_id .json, the form circulatory_autogen reads', async () => {
    uploadParamsForId.mockResolvedValue({ params: [{ name: 'p' }] })
    const wrapper = mount(FileImport, { props: { modelId: 'abc' }, global: { stubs } })
    const doc = jsonFile('m_params_for_id.json', '{"version": 1, "params": []}')
    const zone = wrapper.find('[data-testid="params-drop"]')
    expect(zone.find('input[type="file"]').attributes('accept')).toContain('.json')
    await zone.trigger('drop', { dataTransfer: { files: [doc] } })
    await flushPromises()
    expect(wrapper.find('[data-testid="import-error"]').exists()).toBe(false)
    expect(uploadParamsForId).toHaveBeenCalledWith(doc, 'abc')
  })

  it('test_obs_drop_with_model_attaches_immediately', async () => {
    uploadObsData.mockResolvedValue({ model_id: 'abc' })
    const wrapper = mount(FileImport, { props: { modelId: 'abc' }, global: { stubs } })
    const obs = jsonFile('obs.json', '{"x":1}')
    await wrapper
      .find('[data-testid="obs-drop"]')
      .trigger('drop', { dataTransfer: { files: [obs] } })
    await flushPromises()
    expect(uploadObsData).toHaveBeenCalledWith('abc', { x: 1 })
    expect(wrapper.emitted('obs-data-loaded')).toBeTruthy()
  })

  it('test_edit_button_disabled_without_model', () => {
    const wrapper = mount(FileImport, { global: { stubs } }) // no modelId
    const edit = wrapper.find('[data-testid="params-edit"]')
    expect(edit.exists()).toBe(true)
    expect(edit.attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="edit-dialog"]').exists()).toBe(false)
  })

  it('test_edit_button_enabled_with_model_opens_dialog', async () => {
    const wrapper = mount(FileImport, { props: { modelId: 'abc' }, global: { stubs } })
    const edit = wrapper.find('[data-testid="params-edit"]')
    expect(edit.attributes('disabled')).toBeUndefined()
    await edit.trigger('click')
    expect(wrapper.find('[data-testid="edit-dialog"]').exists()).toBe(true)
  })

  it('test_obs_edit_button_disabled_without_model', () => {
    const wrapper = mount(FileImport, { global: { stubs } }) // no modelId
    const edit = wrapper.find('[data-testid="obs-edit"]')
    expect(edit.exists()).toBe(true)
    expect(edit.attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="edit-obs-dialog"]').exists()).toBe(false)
  })

  it('test_obs_edit_button_enabled_with_model_opens_dialog', async () => {
    const wrapper = mount(FileImport, { props: { modelId: 'abc' }, global: { stubs } })
    const edit = wrapper.find('[data-testid="obs-edit"]')
    expect(edit.attributes('disabled')).toBeUndefined()
    await edit.trigger('click')
    expect(wrapper.find('[data-testid="edit-obs-dialog"]').exists()).toBe(true)
  })

  // Issue #91: the box beside the CellML dropzone reads "New" until a model
  // is loaded, then "Edit".
  it('shows New with no model and Edit with a model', async () => {
    const wrapper = mount(FileImport, { global: { stubs } }) // no modelId
    const btn = wrapper.find('[data-testid="start-edit"]')
    expect(btn.exists()).toBe(true)
    expect(btn.text()).toBe('New')
    await wrapper.setProps({ modelId: 'abc' })
    expect(wrapper.find('[data-testid="start-edit"]').text()).toBe('Edit')
  })

  it('New opens the dialog, and picking the example loads the whole study', async () => {
    // The example ships as a COMBINE archive, so one click brings the model,
    // its obs_data and its params_for_id (#180).
    const file = new File(['PK'], '3compartment.omex', { type: 'application/zip' })
    fetchExampleModel.mockResolvedValue(file)
    uploadOmex.mockResolvedValue({
      model_id: 'ex',
      name: 'CardiovascularSystem',
      model_filename: '3compartment_flat.cellml',
      obs_data: { data_items: [{ name: 'x' }] },
      params_for_id: { params: [{ name: 'p' }], filename: '3compartment_params_for_id.csv' },
    })
    const wrapper = mount(FileImport, { global: { stubs } }) // no modelId

    // Dialog closed until Start is clicked.
    expect(wrapper.find('[data-testid="start-dialog"]').exists()).toBe(false)
    await wrapper.find('[data-testid="start-edit"]').trigger('click')
    expect(wrapper.find('[data-testid="start-dialog"]').exists()).toBe(true)

    // Choosing the example fetches it and feeds it through the archive flow.
    await wrapper.find('[data-testid="pick-example"]').trigger('click')
    await flushPromises()
    expect(fetchExampleModel).toHaveBeenCalledWith('3compartment', '3compartment.omex')
    expect(uploadOmex).toHaveBeenCalledOnce()
    expect(uploadOmex.mock.calls[0][0]).toBe(file)
    expect(uploadCellML).not.toHaveBeenCalled()
    expect(wrapper.emitted('model-loaded')[0][0]).toMatchObject({
      model_id: 'ex',
      filename: '3compartment_flat.cellml',
    })
    expect(wrapper.emitted('obs-data-loaded')[0][0]).toMatchObject({ model_id: 'ex' })
    expect(wrapper.emitted('params-loaded')[0][0]).toMatchObject({
      filename: '3compartment_params_for_id.csv',
    })
  })

  it('a non-archive example still loads through the plain CellML flow', async () => {
    // The archive is what examples ship as, not a requirement of the mechanism.
    const file = new File(['<model/>'], 'example.cellml', { type: 'application/xml' })
    fetchExampleModel.mockResolvedValue(file)
    uploadCellML.mockResolvedValue({ model_id: 'ex', name: 'm' })
    const wrapper = mount(FileImport, { global: { stubs } })

    await wrapper.find('[data-testid="start-edit"]').trigger('click')
    await wrapper.find('[data-testid="pick-example"]').trigger('click')
    await flushPromises()
    expect(uploadOmex).not.toHaveBeenCalled()
    expect(uploadCellML).toHaveBeenCalledOnce()
  })

  it('Edit opens the send dialog instead of the Start dialog when a model is loaded', async () => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    const wrapper = mount(FileImport, { props: { modelId: 'abc' }, global: { stubs } })
    await wrapper.find('[data-testid="start-edit"]').trigger('click')
    expect(wrapper.find('[data-testid="start-dialog"]').exists()).toBe(false)
    // The whole study travels, so the user picks which values go with it (#290);
    // opening a bare PhLynx tab was the #91 placeholder this replaces.
    expect(wrapper.find('[data-testid="phlynx-send-dialog"]').exists()).toBe(true)
    expect(openSpy).not.toHaveBeenCalled()
    openSpy.mockRestore()
  })

  // PhLynx builds CellML, so it is nonsense to open it for a model written in
  // Python or Myokit -- those users want their own file, in their own editor.
  it('Edit source opens the .py in the user editor and says where it now lives', async () => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    editModelSource.mockResolvedValue({
      path: '/studies/heart/user_funcs/user_model.py',
      opened: true,
      editor: 'xdg-open',
      reason: '',
      runs: true,
    })
    const wrapper = mount(FileImport, {
      props: { modelId: 'abc', modelFormat: 'external_python', workingDir: '/studies/heart' },
      global: { stubs },
    })
    const btn = wrapper.find('[data-testid="start-edit"]')
    // The button says what it will do: an editor opens, not a tab of source.
    expect(btn.text()).toBe('Edit source')
    expect(btn.attributes('title')).toContain('.py')
    await btn.trigger('click')
    await flushPromises()
    expect(editModelSource).toHaveBeenCalledWith('abc', '/studies/heart')
    // No browser tab: the file is open in the editor instead.
    expect(openSpy).not.toHaveBeenCalled()
    // The instructional message the user asked for: the full path, and that this
    // copy is now the model.
    const notice = wrapper.find('[data-testid="import-notice"]').text()
    expect(notice).toContain('/studies/heart/user_funcs/user_model.py')
    expect(notice).toContain('CUFLynx runs')
    expect(wrapper.find('[data-testid="import-error"]').exists()).toBe(false)
    openSpy.mockRestore()
  })

  it('Edit source opens the .mmt for a model converted from Myokit', async () => {
    // The model itself is CellML by the time it is loaded (#27); converted_from
    // is the only thing that still remembers it was written as a .mmt.
    editModelSource.mockResolvedValue({
      path: '/studies/heart/user_funcs/user_model.mmt',
      opened: true,
      editor: 'xdg-open',
      reason: '',
      // A .mmt is not what runs -- the CellML it converted into is -- so the
      // message must not claim it is.
      runs: false,
    })
    const wrapper = mount(FileImport, {
      props: { modelId: 'abc', convertedFrom: 'br-1977.mmt', workingDir: '/studies/heart' },
      global: { stubs },
    })
    const btn = wrapper.find('[data-testid="start-edit"]')
    expect(btn.text()).toBe('Edit source')
    expect(btn.attributes('title')).toContain('.mmt')
    await btn.trigger('click')
    await flushPromises()
    const notice = wrapper.find('[data-testid="import-notice"]').text()
    expect(notice).toContain('/studies/heart/user_funcs/user_model.mmt')
    expect(notice).toContain('drop the edited file back in')
  })

  // A headless or remote backend has no editor to launch. The path is still the
  // useful half of the answer, so it is a notice, not an error banner.
  it('a launch that could not happen shows the path rather than an error', async () => {
    editModelSource.mockResolvedValue({
      path: '/studies/heart/user_funcs/user_model.py',
      opened: false,
      editor: null,
      reason: 'xdg-open: no desktop session (DISPLAY/WAYLAND_DISPLAY unset)',
      runs: true,
    })
    const wrapper = mount(FileImport, {
      props: { modelId: 'abc', modelFormat: 'external_python', workingDir: '/studies/heart' },
      global: { stubs },
    })
    await wrapper.find('[data-testid="start-edit"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="import-error"]').exists()).toBe(false)
    const notice = wrapper.find('[data-testid="import-notice"]').text()
    expect(notice).toContain('No editor could be opened')
    expect(notice).toContain('/studies/heart/user_funcs/user_model.py')
  })

  // The one real refusal: without a working dir there is nowhere the
  // edit could safely live, and the backend says so.
  it('no working dir is an error banner, not a silent temp file', async () => {
    editModelSource.mockRejectedValue({
      response: { data: { detail: 'no working dir is set, so there is nowhere...' } },
    })
    const wrapper = mount(FileImport, {
      props: { modelId: 'abc', modelFormat: 'external_python' },
      global: { stubs },
    })
    await wrapper.find('[data-testid="start-edit"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="import-error"]').text()).toContain(
      'no working dir is set',
    )
  })

  it('Edit still targets PhLynx for a plain CellML model', async () => {
    const wrapper = mount(FileImport, {
      props: { modelId: 'abc', modelFormat: '', convertedFrom: null },
      global: { stubs },
    })
    const btn = wrapper.find('[data-testid="start-edit"]')
    expect(btn.text()).toBe('Edit')
    expect(btn.attributes('title')).toContain('PhLynx')
    await btn.trigger('click')
    expect(wrapper.find('[data-testid="phlynx-send-dialog"]').exists()).toBe(true)
  })

  // --- Sending the study to PhLynx (#290) ------------------------------------
  const SEND_OK = {
    base64: 'UEsDBBQ=',
    bytes: 120,
    too_large: false,
    filename: 'heart.omex',
    members: ['manifest.xml', 'model.cellml'],
    member_count: 2,
    updated: ['aortic_root/C'],
    unresolved: [],
    outside_parameters: [],
    download_url: '/api/phlynx/archive/tok1/heart.omex',
  }

  async function openSend(props = {}) {
    const wrapper = mount(FileImport, {
      props: { modelId: 'abc', ...props },
      global: { stubs },
    })
    await wrapper.find('[data-testid="start-edit"]').trigger('click')
    await flushPromises()
    return wrapper
  }

  it('sends the current slider values and offers a real link to PhLynx', async () => {
    // The link must be an anchor the user clicks, never a scripted open:
    // pywebview's macOS backend forwards only WKNavigationTypeLinkActivated, so
    // a `window.open` here is dropped and the packaged Mac app sends nothing
    // while reporting success (#340).
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    sendToPhlynx.mockResolvedValue(SEND_OK)
    const wrapper = await openSend({
      paramValues: { 'aortic_root/C': 1.5 },
      workingDir: '/studies/heart',
    })

    await wrapper.find('[data-testid="phlynx-send-confirm"]').trigger('click')
    await flushPromises()

    expect(sendToPhlynx).toHaveBeenCalledWith('abc', {
      source: 'current',
      values: { 'aortic_root/C': 1.5 },
      workingDir: '/studies/heart',
    })
    // PhLynx picks its loader from `?open=`, and its own decoder builds the
    // data URI, so the fragment is bare base64.
    const link = wrapper.find('[data-testid="phlynx-open-link"]')
    expect(link.attributes('href')).toBe(`${PHLYNX_URL}/?open=omex#UEsDBBQ=`)
    expect(link.attributes('href')).toBe(phlynxOpenUrl('UEsDBBQ='))
    expect(link.attributes('target')).toBe('_blank')
    expect(link.attributes('rel')).toContain('noopener')
    // The shortcut is attempted at the same URL...
    expect(openSpy.mock.calls[0][0]).toBe(phlynxOpenUrl('UEsDBBQ='))
    // ...and because this spy returns null -- what pywebview's macOS backend and
    // a popup blocker both do -- the dialog stays open on the links that work.
    expect(wrapper.find('[data-testid="phlynx-send-dialog"]').exists()).toBe(true)
    openSpy.mockRestore()
  })

  it('closes the dialog when the browser did open the tab', async () => {
    // The everyday path on Linux and in a browser: window.open returns a window,
    // so the send is one click and there is nothing left to show. The panel is
    // the fallback, not the flow.
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => ({}))
    sendToPhlynx.mockResolvedValue(SEND_OK)
    const wrapper = await openSend()

    await wrapper.find('[data-testid="phlynx-send-confirm"]').trigger('click')
    await flushPromises()

    expect(openSpy).toHaveBeenCalledOnce()
    expect(wrapper.find('[data-testid="phlynx-send-dialog"]').exists()).toBe(false)
    openSpy.mockRestore()
  })

  it('does not try to open a link for an archive too large to be one', async () => {
    // No point attempting a URL already known to be over the limit, and doing so
    // would open a tab at a truncated fragment.
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => ({}))
    sendToPhlynx.mockResolvedValue({ ...SEND_OK, too_large: true, bytes: 3_000_000 })
    const wrapper = await openSend()

    await wrapper.find('[data-testid="phlynx-send-confirm"]').trigger('click')
    await flushPromises()

    expect(openSpy).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="phlynx-download-link"]').exists()).toBe(true)
    openSpy.mockRestore()
  })

  it('sends no values for "as imported"', async () => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    sendToPhlynx.mockResolvedValue(SEND_OK)
    const wrapper = await openSend({ paramValues: { 'aortic_root/C': 1.5 } })
    await wrapper.find('[data-testid="phlynx-source-as_imported"]').setValue()
    await wrapper.find('[data-testid="phlynx-send-confirm"]').trigger('click')
    await flushPromises()
    expect(sendToPhlynx.mock.calls[0][1].source).toBe('as_imported')
    expect(sendToPhlynx.mock.calls[0][1].values).toEqual({})
    openSpy.mockRestore()
  })

  it('offers the best fit only when the server has one', async () => {
    const bestFit = (w) => w.find('[data-testid="phlynx-source-best_fit"]').attributes('disabled')
    const withFit = await openSend({ workingDir: '/studies/heart' })
    expect(phlynxBestFitAvailable).toHaveBeenLastCalledWith('abc', '/studies/heart')
    expect(bestFit(withFit)).toBeUndefined()
    expect(withFit.find('.send-hint').exists()).toBe(false)

    phlynxBestFitAvailable.mockResolvedValueOnce(false)
    const without = await openSend({ workingDir: '/studies/heart' })
    expect(bestFit(without)).toBeDefined()
    expect(without.find('.send-hint').text()).toContain('No calibration best fit')
  })

  it('names parameters the model could not take, and ones PhLynx will ignore', async () => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    sendToPhlynx.mockResolvedValue({
      ...SEND_OK,
      unresolved: ['ghost/param'],
      outside_parameters: ['heart/E -> heart/E_es'],
    })
    const wrapper = await openSend()
    await wrapper.find('[data-testid="phlynx-send-confirm"]').trigger('click')
    await flushPromises()
    const text = wrapper.find('[data-testid="import-notice"]').text()
    expect(text).toContain('ghost/param')
    expect(text).toContain('heart/E -> heart/E_es')
    openSpy.mockRestore()
  })

  it.each([
    [{ sent: ['t_module_array.json'], unmatched: ['main/k'] }, "target's values: main/k."],
    [{ sent: [], reason: "steps ['right'] have no current result" },
      "values were not sent: steps ['right'] have no current result."],
    [{ sent: [], reason: 'out holds no run of workflow "abc" (workflow_result.json is missing).' },
      'values were not sent: out holds no run of workflow "abc" (workflow_result.json is missing).'],
  ])('a workflow send says what of its values PhLynx will not open at', async (wf, said) => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    sendToPhlynx.mockResolvedValue({ ...SEND_OK, workflow_values: wf })
    const wrapper = await openSend()
    await wrapper.find('[data-testid="phlynx-send-confirm"]').trigger('click')
    await flushPromises()
    const notice = wrapper.find('[data-testid="import-notice"]').text()
    expect(notice).toContain(said)
    expect(notice).not.toContain('..')
    openSpy.mockRestore()
  })

  it('an archive too big for a URL is offered as a download link only', async () => {
    sendToPhlynx.mockResolvedValue({ ...SEND_OK, too_large: true, bytes: 3_000_000 })
    const wrapper = await openSend()

    await wrapper.find('[data-testid="phlynx-send-confirm"]').trigger('click')
    await flushPromises()

    // No PhLynx link: the fragment would be truncated somewhere unreported.
    expect(wrapper.find('[data-testid="phlynx-open-link"]').exists()).toBe(false)
    const dl = wrapper.find('[data-testid="phlynx-download-link"]')
    expect(dl.attributes('href')).toBe('/api/phlynx/archive/tok1/heart.omex')
    expect(dl.attributes('download')).toBe('heart.omex')
    // The filename now rides on the link rather than in the prose; what the
    // notice owes the user is why there is no PhLynx link to click.
    expect(wrapper.find('[data-testid="import-notice"]').text()).toContain('too large')
  })

  it('the download is offered even when the link would have worked', async () => {
    // The packaged macOS path hands the href to `webbrowser.open` -> osascript ->
    // LaunchServices, whose URL ceiling is separate from PHLYNX_URL_LIMIT and
    // unmeasured. The download is the way through when a long link is truncated.
    sendToPhlynx.mockResolvedValue(SEND_OK)
    const wrapper = await openSend()
    await wrapper.find('[data-testid="phlynx-send-confirm"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="phlynx-open-link"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="phlynx-download-link"]').attributes('href')).toBe(
      '/api/phlynx/archive/tok1/heart.omex',
    )
  })

  it('a refused send is reported and the dialog stays open to retry', async () => {
    sendToPhlynx.mockRejectedValue({
      response: { data: { detail: 'no calibration best fit was found' } },
    })
    const wrapper = await openSend({ workingDir: '/studies/heart' })
    await wrapper.find('[data-testid="phlynx-source-best_fit"]').setValue()
    await wrapper.find('[data-testid="phlynx-send-confirm"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="import-error"]').text()).toContain(
      'no calibration best fit',
    )
    expect(wrapper.find('[data-testid="phlynx-send-dialog"]').exists()).toBe(true)
  })

  it('with no model loaded the button still opens the Start dialog', async () => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null)
    // Even for a would-be source model: nothing is loaded, so there is nothing
    // to show and the dialog is the only sensible thing.
    const wrapper = mount(FileImport, {
      props: { modelFormat: 'external_python' },
      global: { stubs },
    })
    await wrapper.find('[data-testid="start-edit"]').trigger('click')
    expect(wrapper.find('[data-testid="start-dialog"]').exists()).toBe(true)
    expect(openSpy).not.toHaveBeenCalled()
    openSpy.mockRestore()
  })

  it('export buttons are disabled until a model is loaded', () => {
    const wrapper = mount(FileImport, { global: { stubs } }) // canExport defaults false
    expect(wrapper.find('[data-testid="export-pipeline"]').attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="export-plotting"]').attributes('disabled')).toBeDefined()
  })

  it('export buttons emit their events when exporting is enabled', async () => {
    const wrapper = mount(FileImport, { props: { canExport: true }, global: { stubs } })
    await wrapper.find('[data-testid="export-pipeline"]').trigger('click')
    await wrapper.find('[data-testid="export-plotting"]').trigger('click')
    expect(wrapper.emitted('export-pipeline')).toHaveLength(1)
    expect(wrapper.emitted('export-plotting')).toHaveLength(1)
  })
})

// Issue #137: nothing visibly happened when a file was dragged over or dropped,
// and the dropzone went on claiming most of the row long after it had said all
// it had to say.
describe('FileImport drop feedback (#137)', () => {
  const mountImport = (props = {}) =>
    mount(FileImport, { props, global: { stubs } })
  const zone = (w, id) => w.find(`[data-testid="${id}"]`)

  it('highlights the zone a file is dragged over, and only that one', async () => {
    const wrapper = mountImport()
    await zone(wrapper, 'obs-drop').trigger('dragover')
    expect(zone(wrapper, 'obs-drop').classes()).toContain('drag-over')
    expect(zone(wrapper, 'cellml-drop').classes()).not.toContain('drag-over')
  })

  it('clears the highlight when the file leaves again', async () => {
    const wrapper = mountImport()
    await zone(wrapper, 'obs-drop').trigger('dragover')
    await zone(wrapper, 'obs-drop').trigger('dragleave')
    expect(zone(wrapper, 'obs-drop').classes()).not.toContain('drag-over')
  })

  // A highlight left behind after the drop would say a drag was still in flight.
  it('clears the highlight on drop', async () => {
    const wrapper = mountImport()
    await zone(wrapper, 'obs-drop').trigger('dragover')
    await zone(wrapper, 'obs-drop').trigger('drop')
    expect(zone(wrapper, 'obs-drop').classes()).not.toContain('drag-over')
  })

  describe('once something is loaded', () => {
    it('stays full size while empty', () => {
      const wrapper = mountImport()
      expect(zone(wrapper, 'cellml-drop').classes()).not.toContain('compact')
      expect(zone(wrapper, 'obs-drop').classes()).not.toContain('compact')
      expect(zone(wrapper, 'params-drop').classes()).not.toContain('compact')
    })

    it('shrinks the zone whose file is in, leaving the others alone', () => {
      const wrapper = mountImport({ loadedObsFilename: 'obs_data.json' })
      expect(zone(wrapper, 'obs-drop').classes()).toContain('compact')
      expect(zone(wrapper, 'cellml-drop').classes()).not.toContain('compact')
    })

    it('names what is loaded instead of repeating the instructions', () => {
      const wrapper = mountImport({ loadedObsFilename: 'obs_data.json' })
      expect(wrapper.find('[data-testid="obs-loaded"]').text()).toBe('obs_data.json')
      expect(zone(wrapper, 'obs-drop').text()).not.toContain('or click to browse')
    })

    it("gives the edit dialogs the study's file_prefix to name a saved copy after (#595)", () => {
      const wrapper = mountImport({ modelId: 'abc', modelName: 'CardiovascularSystem',
        filePrefix: 'SN_Argus2026_flat' })
      expect(wrapper.findComponent(EditObsStub).props('filePrefix')).toBe('SN_Argus2026_flat')
      expect(wrapper.findComponent(EditParamsStub).props('filePrefix')).toBe('SN_Argus2026_flat')
    })

    it('names the model for the CellML zone', () => {
      const wrapper = mountImport({ modelId: 'abc', modelName: '3compartment' })
      expect(wrapper.find('[data-testid="cellml-loaded"]').text()).toBe('3compartment')
    })

    it('still accepts a replacement', () => {
      const wrapper = mountImport({ loadedFilename: 'params.csv' })
      expect(zone(wrapper, 'params-drop').text()).toContain('drop another to replace')
      expect(zone(wrapper, 'params-drop').find('input[type="file"]').exists()).toBe(true)
    })
  })
})

// Issue #27: the CellML zone accepts a Myokit .mmt, converted server-side. The
// `accept` attribute alone was not enough — the drop handler had its own
// extension guard, which rejected the file before the upload was ever attempted.
describe('FileImport accepts .mmt (#27)', () => {
  const drop = async (name) => {
    const wrapper = mount(FileImport, { global: { stubs } })
    const file = new File(['[[model]]\n'], name, { type: 'text/plain' })
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    return wrapper
  }

  beforeEach(() => {
    uploadCellML.mockReset().mockResolvedValue({ model_id: 'abc', name: 'm' })
    uploadOmex.mockReset()
  })

  it('uploads a dropped .mmt instead of rejecting it', async () => {
    const wrapper = await drop('br-1977.mmt')
    expect(uploadCellML).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('model-loaded')).toBeTruthy()
  })

  it('still uploads a .cellml', async () => {
    await drop('model.cellml')
    expect(uploadCellML).toHaveBeenCalledTimes(1)
  })

  // A .mmt is a loose file, not an archive: the omex path must let it through
  // rather than swallowing every drop now that both features share the zone.
  it('does not mistake a .mmt for an archive', async () => {
    await drop('br-1977.mmt')
    expect(uploadOmex).not.toHaveBeenCalled()
  })

  // The guard and the file picker must agree, or one path works and the other
  // does not — which is exactly how this slipped through.
  it('offers the same extensions the drop handler accepts', () => {
    const wrapper = mount(FileImport, { global: { stubs } })
    const accept = wrapper
      .find('[data-testid="cellml-drop"] input[type="file"]')
      .attributes('accept')
    for (const ext of ['.cellml', '.mmt', '.omex']) expect(accept).toContain(ext)
  })

  it('still rejects an unrelated file, naming what it wanted', async () => {
    const wrapper = await drop('notes.txt')
    expect(uploadCellML).not.toHaveBeenCalled()
    expect(wrapper.vm.error).toContain('.mmt')
  })
})

// Issue #27: a .mmt carries a [[protocol]] that the model import leaves behind,
// because in CUFLynx the protocol lives in obs_data. The server converts it and
// the UI adopts it — but only when the user has none of their own, since a
// derived protocol replacing a hand-written one would be worse than no
// conversion at all.
describe('FileImport adopts the .mmt protocol as obs_data (#27)', () => {
  const DERIVED = {
    filename: 'br-1977_obs_data.json',
    obs_data: { protocol_info: { sim_times: [[100, 2, 898]] }, data_items: [] },
    notes: ['the protocol repeats indefinitely, so it was cut to 2 beat(s).'],
    path: '/out/br-1977_obs_data.json',
    reason: null,
  }

  const dropMmt = async (payload = { model_id: 'abc', name: 'm', protocol_obs_data: DERIVED }) => {
    uploadCellML.mockResolvedValue(payload)
    const wrapper = mount(FileImport, { global: { stubs } }) // no model yet
    const file = new File(['[[model]]\n'], 'br-1977.mmt', { type: 'text/plain' })
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    await wrapper.setProps({ modelId: 'abc' }) // what the parent does on model-loaded
    await flushPromises()
    return wrapper
  }

  beforeEach(() => {
    uploadCellML.mockReset()
    uploadObsData.mockReset().mockResolvedValue({ model_id: 'abc', experiment_count: 1 })
  })

  it('creates an obs_data from the protocol when there is none', async () => {
    const wrapper = await dropMmt()
    expect(uploadObsData).toHaveBeenCalledWith('abc', DERIVED.obs_data)
    expect(wrapper.emitted('obs-data-loaded')[0][0]).toMatchObject({
      filename: 'br-1977_obs_data.json',
    })
  })

  it('says what it made, where it went, and what is still missing', async () => {
    const wrapper = await dropMmt()
    expect(wrapper.vm.notice).toContain('br-1977_obs_data.json')
    expect(wrapper.vm.notice).toContain('/out/br-1977_obs_data.json')
    expect(wrapper.vm.notice).toContain('no data_items')
    // The truncation of an endless protocol is a choice, so it has to be shown.
    expect(wrapper.vm.notice).toContain('repeats indefinitely')
  })

  it('drops that notice once the user replaces the created obs_data', async () => {
    const wrapper = await dropMmt()
    const obs = jsonFile('mine.json', '{"data_items":[{}]}')
    await wrapper
      .find('[data-testid="obs-drop"]')
      .trigger('drop', { dataTransfer: { files: [obs] } })
    await flushPromises()
    expect(wrapper.vm.notice).toBe('')
  })

  // The one that matters: a protocol the user wrote must survive.
  it('never overwrites an obs_data the user dropped', async () => {
    uploadCellML.mockResolvedValue({
      model_id: 'abc',
      name: 'm',
      protocol_obs_data: DERIVED,
    })
    const wrapper = mount(FileImport, { global: { stubs } })
    const obs = jsonFile('mine.json', '{"protocol_info":{"sim_times":[[1]]}}')
    await wrapper
      .find('[data-testid="obs-drop"]')
      .trigger('drop', { dataTransfer: { files: [obs] } })
    await flushPromises()

    const mmt = new File(['[[model]]\n'], 'br-1977.mmt', { type: 'text/plain' })
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files: [mmt] } })
    await flushPromises()
    await wrapper.setProps({ modelId: 'abc' })
    await flushPromises()

    expect(uploadObsData).toHaveBeenCalledTimes(1)
    expect(uploadObsData).toHaveBeenCalledWith('abc', { protocol_info: { sim_times: [[1]] } })
  })

  it('says why when the protocol could not be converted', async () => {
    const wrapper = await dropMmt({
      model_id: 'abc',
      name: 'm',
      protocol_obs_data: {
        filename: 'x_obs_data.json',
        obs_data: null,
        notes: [],
        reason: 'no variable in that .mmt is bound to `pace`',
      },
    })
    expect(uploadObsData).not.toHaveBeenCalled()
    expect(wrapper.vm.notice).toContain('bound to `pace`')
  })

  it('does nothing for a model that carries no protocol', async () => {
    const wrapper = await dropMmt({ model_id: 'abc', name: 'm', protocol_obs_data: null })
    expect(uploadObsData).not.toHaveBeenCalled()
    expect(wrapper.vm.notice).toBe('')
  })

  // A second model must not re-adopt the first one's protocol.
  it('does not re-apply the protocol on the next model load', async () => {
    const wrapper = await dropMmt()
    expect(uploadObsData).toHaveBeenCalledTimes(1)
    await wrapper.setProps({ modelId: 'def' })
    await flushPromises()
    expect(uploadObsData).toHaveBeenCalledTimes(1)
  })
})

// Issue #149: a COMBINE archive is the study, not any one of its files, so it is
// accepted on every import box rather than making the user unzip it.
describe('FileImport exposes the archive path (#300)', () => {
  // App.vue's page-wide drop calls straight into these. Asserted on a real mount
  // because the App-level tests shallow-mount and would pass against a stub even
  // if the component exposed nothing at all.
  it('exposes handleOmex and isOmexName', () => {
    const wrapper = mount(FileImport, { global: { stubs } })
    expect(typeof wrapper.vm.handleOmex).toBe('function')
    expect(wrapper.vm.isOmexName('study.omex')).toBe(true)
    expect(wrapper.vm.isOmexName('model.cellml')).toBe(false)
  })

  it('the exposed handler imports, so the page drop and the box drop are one path', async () => {
    uploadOmex.mockReset().mockResolvedValue({ model_id: 'abc', name: 'S' })
    const wrapper = mount(FileImport, { global: { stubs } })
    const file = new File(['PK'], 'study.omex', { type: 'application/zip' })
    expect(await wrapper.vm.handleOmex([file])).toBe(true)
    await flushPromises()
    expect(uploadOmex).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('model-loaded')).toBeTruthy()
  })
})

describe('FileImport omex (#149)', () => {
  const omexFile = () => new File(['PK'], 'study.omex', { type: 'application/zip' })
  const RESPONSE = {
    model_id: 'abc',
    name: 'CardiovascularSystem',
    model_filename: '3compartment_flat.cellml',
    obs_data: { filename: 'obs.json', data_items: [{}], protocol_info: null },
    params_for_id: { filename: 'params.csv', params: [{ qname: 'a/b' }] },
    module_config_path: '/out/module_config.json',
  }

  const dropOn = async (testid, file = omexFile()) => {
    const wrapper = mount(FileImport, { global: { stubs } })
    await wrapper
      .find(`[data-testid="${testid}"]`)
      .trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    return wrapper
  }

  beforeEach(() => uploadOmex.mockReset().mockResolvedValue(RESPONSE))

  it.each(['cellml-drop', 'obs-drop', 'params-drop'])(
    'accepts an archive dropped on %s',
    async (testid) => {
      const wrapper = await dropOn(testid)
      expect(uploadOmex).toHaveBeenCalledTimes(1)
      expect(wrapper.emitted('model-loaded')).toBeTruthy()
    },
  )

  it('loads all three parts from one drop', async () => {
    const wrapper = await dropOn('cellml-drop')
    expect(wrapper.emitted('model-loaded')[0][0].model_id).toBe('abc')
    expect(wrapper.emitted('obs-data-loaded')[0][0].data_items).toHaveLength(1)
    expect(wrapper.emitted('params-loaded')[0][0].params).toHaveLength(1)
  })

  it('says the PhLynx layout was kept, so the archive round-trips', async () => {
    const wrapper = await dropOn('cellml-drop')
    expect(wrapper.vm.notice).toContain('PhLynx layout kept')
  })

  // An archive with a bad obs_data still gave us a model worth having.
  it('reports a bad part without losing the rest', async () => {
    uploadOmex.mockResolvedValue({
      ...RESPONSE,
      obs_data: { filename: 'obs.json', error: 'invalid JSON' },
    })
    const wrapper = await dropOn('obs-drop')
    expect(wrapper.emitted('model-loaded')).toBeTruthy()
    expect(wrapper.emitted('obs-data-loaded')).toBeFalsy()
    // In the warning banner, not on the end of the "Loaded" line: a study whose
    // observations were rejected must not read as a study that loaded.
    expect(wrapper.vm.warnings.join(' ')).toContain('invalid JSON')
    expect(wrapper.vm.notice).not.toContain('invalid JSON')
  })

  it('leaves an ordinary file to its own dropzone', async () => {
    const json = new File(['{}'], 'obs_data.json', { type: 'application/json' })
    await dropOn('obs-drop', json)
    expect(uploadOmex).not.toHaveBeenCalled()
  })

  // The archive's own operation funcs are installed into Custom funcs on import;
  // the notice names the ones that were, and the rest arrive as warnings.
  it('names the funcs the archive added to Custom funcs', async () => {
    uploadOmex.mockResolvedValue({
      ...RESPONSE,
      user_funcs: [
        { kind: 'operation', name: 'ratio', origin: 'operation_funcs_user.py', status: 'installed' },
        { kind: 'operation', name: 'spread', origin: 'operation_funcs_user.py', status: 'conflict' },
      ],
      warnings: ["operation 'spread' from operation_funcs_user.py was not installed"],
    })
    const wrapper = await dropOn('cellml-drop')
    expect(wrapper.vm.notice).toContain('added to Custom funcs: ratio (operation)')
    expect(wrapper.vm.notice).not.toContain('spread')
    expect(wrapper.vm.warnings.join(' ')).toContain("'spread'")
  })

  it('says nothing about funcs when the archive carries none', async () => {
    const wrapper = await dropOn('cellml-drop')
    expect(wrapper.vm.notice).not.toContain('Custom funcs')
  })
})

// External python models: the user drops a .py holding the solver class itself.
// It goes up the same route as a CellML model, and the server answers with
// `model_format: "external_python"`, which the app needs in order to lock the
// backend to it — so the response must reach the parent intact.
describe('FileImport accepts an external python model (.py)', () => {
  const drop = async (name, content = 'SIM_HELPER = MyModel\n') => {
    const wrapper = mount(FileImport, { global: { stubs } })
    const file = new File([content], name, { type: 'text/x-python' })
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    return wrapper
  }

  beforeEach(() => {
    uploadCellML.mockReset().mockResolvedValue({
      model_id: 'py1',
      name: 'heat_fenics',
      model_format: 'external_python',
    })
    uploadOmex.mockReset()
  })

  it('uploads a dropped .py instead of rejecting it', async () => {
    const wrapper = await drop('heat_fenics.py')
    expect(uploadCellML).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="import-error"]').exists()).toBe(false)
    expect(wrapper.emitted('model-loaded')[0][0].filename).toBe('heat_fenics.py')
  })

  // The whole format lock hangs off this field; dropping it would leave the app
  // trying to run a Python class through Myokit.
  it('passes model_format through to the parent', async () => {
    const wrapper = await drop('heat_fenics.py')
    expect(wrapper.emitted('model-loaded')[0][0].model_format).toBe('external_python')
  })

  it('does not mistake a .py for an archive', async () => {
    await drop('heat_fenics.py')
    expect(uploadOmex).not.toHaveBeenCalled()
  })

  // Accepting .py must not turn the zone into "any file at all".
  it('still rejects an unrelated file, naming what it wanted', async () => {
    const wrapper = await drop('notes.txt', 'hello')
    expect(uploadCellML).not.toHaveBeenCalled()
    expect(wrapper.vm.error).toContain('.py')
    expect(wrapper.vm.error).toContain('.mmt')
  })

  // The picker and the drop guard have to agree, or browsing for a .py greys it
  // out while dragging the same file works.
  it('offers .py in the file picker too', () => {
    const wrapper = mount(FileImport, { global: { stubs } })
    const accept = wrapper
      .find('[data-testid="cellml-drop"] input[type="file"]')
      .attributes('accept')
    for (const ext of ['.cellml', '.mmt', '.py', '.omex']) expect(accept).toContain(ext)
  })
})

// --- reading what is already in the working dir (#255) -----------------

describe('FileImport — working dir field', () => {
  it('is labelled "Working dir" and edits the working-dir model', async () => {
    const wrapper = mount(FileImport, {
      props: { workingDir: '/studies/heart' }, global: { stubs },
    })
    const label = wrapper.find('label.working-dir')
    expect(label.exists()).toBe(true)
    expect(label.text()).toContain('Working dir')
    expect(wrapper.text()).not.toMatch(/outputs director/i)
    const field = wrapper.findComponent('[data-testid="config-working-dir"]')
    field.vm.$emit('update:modelValue', '/studies/lung')
    expect(wrapper.emitted('update:workingDir')[0]).toEqual(['/studies/lung'])
  })

  it('browsing for a working dir starts in the one already set', () => {
    const wrapper = mount(FileImport, {
      props: { workingDir: '/studies/heart' }, global: { stubs },
    })
    const browser = wrapper.findAllComponents({ name: 'FileBrowserDialog' })
      .find((c) => c.props('title') === 'Select a working dir')
    expect(browser.props('startDir')).toBe('/studies/heart')
  })
})

describe('FileImport — load outputs', () => {
  it('offers a button to read the directory, disabled until one is set', async () => {
    const wrapper = mount(FileImport, {
      props: { workingDir: '' }, global: { stubs },
    })
    const button = wrapper.find('[data-testid="working-dir-load"]')

    expect(button.exists()).toBe(true)
    expect(button.attributes('disabled')).toBeDefined()
  })

  it('asks to load once a directory is set', async () => {
    const wrapper = mount(FileImport, {
      props: { workingDir: '/tmp/outputs' }, global: { stubs },
    })
    const button = wrapper.find('[data-testid="working-dir-load"]')
    expect(button.attributes('disabled')).toBeUndefined()

    await button.trigger('click')
    // A press, not a watcher: reading a directory is real work, and results
    // found there may not match what is loaded.
    expect(wrapper.emitted('load-working-dir')).toBeTruthy()
  })
})

// --- A study delivered by PhLynx over localhost (#287) ----------------------
//
// The dialog is the security control, not a courtesy: CORS stops a page reading
// our responses, not sending requests, so anything running in the user's browser
// can put a study in the inbox. These tests pin that it is shown, that it names
// where the study came from, and that nothing loads until the user says so.
describe('FileImport — the PhLynx inbox', () => {
  const PENDING = {
    origin: 'https://www.phlynx.com',
    filename: 'heart.omex',
    bytes: 10350,
    members: ['manifest.xml', 'model.cellml', 'heart_obs_data.json'],
  }

  const LOADED = {
    model_id: 'm1',
    name: 'heart',
    model_filename: 'model.cellml',
    obs_data: { filename: 'heart_obs_data.json', data_items: [{}] },
    params_for_id: { filename: 'heart_params_for_id.json', params: [{ qname: 'a/b' }] },
  }

  async function mounted() {
    const wrapper = mount(FileImport, { global: { stubs } })
    await flushPromises()
    return wrapper
  }

  it('shows nothing when the inbox is empty', async () => {
    const wrapper = await mounted()
    expect(wrapper.find('[data-testid="inbox-dialog"]').exists()).toBe(false)
  })

  it('names the origin, the file and what is inside it', async () => {
    peekInbox.mockResolvedValue(PENDING)
    const wrapper = await mounted()
    expect(wrapper.find('[data-testid="inbox-dialog"]').exists()).toBe(true)
    // The origin is the whole basis on which a user can judge a payload they
    // never asked for, so it is shown rather than summarised away.
    expect(wrapper.find('[data-testid="inbox-origin"]').text()).toBe(
      'https://www.phlynx.com',
    )
    const members = wrapper.find('[data-testid="inbox-members"]').text()
    expect(members).toContain('model.cellml')
    expect(members).toContain('heart_obs_data.json')
  })

  // Accepting a study that carries funcs installs Python that CA later runs, so
  // the dialog says so before the user agrees rather than after.
  it('warns when the delivery carries Python funcs', async () => {
    peekInbox.mockResolvedValue({
      ...PENDING,
      members: [...PENDING.members, 'operation_funcs_user.py'],
      user_funcs: ['operation_funcs_user.py'],
    })
    const wrapper = await mounted()
    const note = wrapper.find('[data-testid="inbox-user-funcs"]')
    expect(note.exists()).toBe(true)
    expect(note.text()).toContain('operation_funcs_user.py')
    expect(note.text()).toContain('trust')
  })

  it('has no funcs warning for a study without them', async () => {
    peekInbox.mockResolvedValue({ ...PENDING, user_funcs: [] })
    const wrapper = await mounted()
    expect(wrapper.find('[data-testid="inbox-user-funcs"]').exists()).toBe(false)
  })

  it('loads nothing until the user accepts', async () => {
    peekInbox.mockResolvedValue(PENDING)
    const wrapper = await mounted()
    expect(acceptInbox).not.toHaveBeenCalled()
    expect(wrapper.emitted('model-loaded')).toBeFalsy()
  })

  it('accepting loads the study through the same flow a dropped archive takes', async () => {
    peekInbox.mockResolvedValue(PENDING)
    acceptInbox.mockResolvedValue(LOADED)
    const wrapper = await mounted()

    await wrapper.find('[data-testid="inbox-accept"]').trigger('click')
    await flushPromises()

    expect(acceptInbox).toHaveBeenCalledOnce()
    expect(wrapper.emitted('model-loaded')[0][0]).toMatchObject({ model_id: 'm1' })
    expect(wrapper.emitted('obs-data-loaded')[0][0]).toMatchObject({ model_id: 'm1' })
    expect(wrapper.emitted('params-loaded')[0][0].params).toHaveLength(1)
    expect(wrapper.find('[data-testid="inbox-dialog"]').exists()).toBe(false)
  })

  it('discarding imports nothing', async () => {
    peekInbox.mockResolvedValue(PENDING)
    rejectInbox.mockResolvedValue({ discarded: true })
    const wrapper = await mounted()

    await wrapper.find('[data-testid="inbox-reject"]').trigger('click')
    await flushPromises()

    expect(rejectInbox).toHaveBeenCalledOnce()
    expect(acceptInbox).not.toHaveBeenCalled()
    expect(wrapper.emitted('model-loaded')).toBeFalsy()
    expect(wrapper.find('[data-testid="inbox-dialog"]').exists()).toBe(false)
  })

  it('a failed accept is reported and the dialog is not left half-open', async () => {
    peekInbox.mockResolvedValue(PENDING)
    acceptInbox.mockRejectedValue({ response: { data: { detail: 'archive is unreadable' } } })
    const wrapper = await mounted()

    await wrapper.find('[data-testid="inbox-accept"]').trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="import-error"]').text()).toContain(
      'archive is unreadable',
    )
  })

  // `cuflynx://open?study=` stages a study manifest already on this machine.
  const STUDY = {
    kind: 'study',
    origin: 'A cuflynx:// link',
    filename: 'cuflynx_study.json',
    path: '/home/me/sa_ox1/cuflynx_study.json',
    bytes: 1200,
    members: ['model: /home/me/SN.cellml', 'emulator: /home/me/emulators/bundle', 'sensitivity: 1 recorded'],
  }

  it('a study link names the manifest path and what it declares', async () => {
    peekInbox.mockResolvedValue(STUDY)
    const wrapper = await mounted()
    expect(wrapper.find('[data-testid="inbox-study"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="inbox-path"]').text()).toBe(STUDY.path)
    expect(wrapper.find('[data-testid="inbox-members"]').text()).toContain('sensitivity: 1 recorded')
    expect(acceptInbox).not.toHaveBeenCalled()
  })

  it('loading a study link opens its directory as a dropped manifest does', async () => {
    peekInbox.mockResolvedValue(STUDY)
    acceptInbox.mockResolvedValue({
      kind: 'study',
      dir: '/home/me/sa_ox1',
      study_name: 'SN_full_ox1',
      file_prefix: 'SN_full',
      path: STUDY.path,
      delivered_from: STUDY.origin,
    })
    const wrapper = await mounted()

    await wrapper.find('[data-testid="inbox-accept"]').trigger('click')
    await flushPromises()

    expect(acceptInbox).toHaveBeenCalledOnce()
    expect(wrapper.emitted('update:workingDir')[0]).toEqual(['/home/me/sa_ox1'])
    expect(wrapper.emitted('load-working-dir')).toHaveLength(1)
    expect(wrapper.emitted('model-loaded')).toBeFalsy()
    expect(wrapper.find('[data-testid="import-notice"]').text()).toContain(
      'Opening SN_full_ox1 from /home/me/sa_ox1',
    )
    expect(wrapper.find('[data-testid="inbox-dialog"]').exists()).toBe(false)
  })

  it('a server that is not answering does not produce an error banner', async () => {
    // A delivery the user never asked for must not turn into a banner about a
    // feature they may not know exists.
    peekInbox.mockRejectedValue(new Error('Network Error'))
    const wrapper = await mounted()
    expect(wrapper.find('[data-testid="import-error"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="inbox-dialog"]').exists()).toBe(false)
  })

  it('a cuflynx:// link that could not be opened is shown', async () => {
    const failed = new Error(
      'Could not open the study from https://example.org/x.omex: the server answered 404 Not Found',
    )
    failed.deliveryFailed = true
    peekInbox.mockRejectedValue(failed)
    const wrapper = await mounted()
    expect(wrapper.find('[data-testid="import-error"]').text()).toContain('404 Not Found')
    expect(wrapper.find('[data-testid="inbox-dialog"]').exists()).toBe(false)
  })

  it("says the starting values are the module library's calibrated values", async () => {
    peekInbox.mockResolvedValue({ ...PENDING, origin: 'https://physiomelinks.github.io' })
    acceptInbox.mockResolvedValue({
      ...LOADED,
      calibration: {
        source: 'module library',
        filename: 'hare_calibration.json',
        cost: 0.27193979766414555,
        method: 'CMA-ES',
        date: '2026-10-01',
        applied: ['alpha', 'beta'],
        unresolved: [],
      },
    })
    const wrapper = await mounted()
    await wrapper.find('[data-testid="inbox-accept"]').trigger('click')
    await flushPromises()
    const notice = wrapper.find('[data-testid="import-notice"]').text()
    expect(notice).toContain("module library's calibrated values")
    expect(notice).toContain('cost 0.2719')
    expect(notice).toContain('2 parameters')
    expect(notice).toContain('hare_calibration.json')
  })

  it('says nothing about calibration when the archive carried none', async () => {
    peekInbox.mockResolvedValue(PENDING)
    acceptInbox.mockResolvedValue({ ...LOADED, calibration: null })
    const wrapper = await mounted()
    await wrapper.find('[data-testid="inbox-accept"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="import-notice"]').text()).not.toContain('calibrated')
  })
})

// Nothing loads quietly. An import that came up short of a whole study says so
// in its own banner: a part that was rejected, a member that was passed over, a
// check that could not run. The bug behind this: a pre-#466 obs_data in an
// archive was read, rejected, and reported as a clause on a blue "Loaded
// 3compartment.omex" -- so the study looked loaded and the observations tab was
// simply empty.
describe('FileImport says what an import could not do', () => {
  const omexFile = () => new File(['PK'], 'study.omex', { type: 'application/zip' })
  const LOADED = {
    model_id: 'abc',
    name: 'CardiovascularSystem',
    model_filename: 'm.cellml',
    obs_data: { filename: 'obs.json', data_items: [{}], protocol_info: null },
    params_for_id: { filename: 'params.csv', params: [{ qname: 'a/b' }] },
    warnings: [],
  }

  const dropArchive = async (response) => {
    uploadOmex.mockReset().mockResolvedValue(response)
    const wrapper = mount(FileImport, { global: { stubs } })
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files: [omexFile()] } })
    await flushPromises()
    return wrapper
  }

  const banner = (wrapper) => wrapper.find('[data-testid="import-warning"]')

  it('shows a rejected obs_data at warning severity, not as an info notice', async () => {
    const wrapper = await dropArchive({
      ...LOADED,
      obs_data: {
        filename: '3compartment_obs_data.json',
        error: "circulatory_autogen rejected this obs_data: Duplicate 'data_item_name'",
      },
    })
    expect(banner(wrapper).exists()).toBe(true)
    expect(banner(wrapper).text()).toContain('3compartment_obs_data.json')
    expect(banner(wrapper).text()).toContain("Duplicate 'data_item_name'")
    // The model did load, and the notice says only that.
    expect(wrapper.find('[data-testid="import-notice"]').text()).toContain('Loaded study.omex')
  })

  it('shows the backend warning for a member that was passed over', async () => {
    const wrapper = await dropArchive({
      ...LOADED,
      obs_data: null,
      warnings: [
        'No obs_data was loaded. Passed over: measurements.json (it is not valid JSON).',
      ],
    })
    expect(banner(wrapper).text()).toContain('measurements.json')
    expect(banner(wrapper).text()).toContain('not valid JSON')
  })

  it('lists every warning rather than only the first', async () => {
    const wrapper = await dropArchive({
      ...LOADED,
      warnings: ['the first thing', 'the second thing'],
    })
    const lines = banner(wrapper).findAll('.import-warning-line')
    expect(lines).toHaveLength(2)
    expect(lines[1].text()).toBe('the second thing')
  })

  it('shows no banner when the whole study loaded', async () => {
    const wrapper = await dropArchive(LOADED)
    expect(banner(wrapper).exists()).toBe(false)
    expect(wrapper.find('[data-testid="import-notice"]').exists()).toBe(true)
  })

  it('clears the banner when the next import has nothing to report', async () => {
    const wrapper = await dropArchive({ ...LOADED, warnings: ['something was wrong'] })
    expect(banner(wrapper).exists()).toBe(true)
    uploadOmex.mockResolvedValue(LOADED)
    await wrapper
      .find('[data-testid="cellml-drop"]')
      .trigger('drop', { dataTransfer: { files: [omexFile()] } })
    await flushPromises()
    expect(banner(wrapper).exists()).toBe(false)
  })

  // A loose obs_data goes up its own route, and carries the same warnings: a
  // document CA could not be asked about loads either way, and the banner is
  // the only thing that distinguishes it from a checked one.
  it('surfaces a warning from a directly uploaded obs_data', async () => {
    uploadObsData.mockReset().mockResolvedValue({
      model_id: 'abc',
      warnings: ['circulatory_autogen could not be consulted, so this obs_data was accepted...'],
    })
    const wrapper = mount(FileImport, { props: { modelId: 'abc' }, global: { stubs } })
    const obs = jsonFile('obs.json', '{"protocol_info":{}}')
    await wrapper
      .find('[data-testid="obs-drop"]')
      .trigger('drop', { dataTransfer: { files: [obs] } })
    await flushPromises()
    expect(banner(wrapper).text()).toContain('could not be consulted')
    // It still loaded -- the warning is about what was not checked, not a refusal.
    expect(wrapper.emitted('obs-data-loaded')).toBeTruthy()
  })
})
