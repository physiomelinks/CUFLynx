import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import PrimeVue from 'primevue/config'
import ReviewRequestDialog from './ReviewRequestDialog.vue'
import { acceptReview, peekReview, refuseReview, reportReview } from '../lib/api'

let tick
vi.mock('../lib/ticker', () => ({ startTicker: (_ms, fn) => { tick = fn; return () => {} } }))
vi.mock('../lib/api', () => ({
  peekReview: vi.fn(), acceptReview: vi.fn(), refuseReview: vi.fn(), reportReview: vi.fn(),
  errorMessage: (e) => e.message,
}))

const REQUEST = {
  id: 'r1', title: 'AXON CAP fit', origin: 'https://finbarargus.github.io',
  working_dir: '/s', workflow: '/s/workflow/calibration_workflow.json', phlynx: '/m.omex',
  python: ['inputs/funcs/operation_funcs_user.py'],
}
let wrapper
const at = (id) => document.querySelector(`[data-testid="${id}"]`)
const show = async (props = {}) => {
  const open = vi.fn().mockResolvedValue({ error: '', note: 'Loaded calibration' })
  wrapper = mount(ReviewRequestDialog, {
    props: { open, ...props }, global: { plugins: [PrimeVue] }, attachTo: document.body,
  })
  await flushPromises()
  return props.open ?? open
}

beforeEach(() => {
  vi.resetAllMocks()
  peekReview.mockResolvedValue(REQUEST)
  acceptReview.mockResolvedValue(REQUEST)
})
afterEach(() => wrapper.unmount())

describe('ReviewRequestDialog', () => {
  it('names the page, the paths, the Python and what is running, and opens nothing itself', async () => {
    const open = await show({ running: ['Calibration'] })
    const text = at('review-dialog').textContent
    for (const said of [REQUEST.origin, REQUEST.title, REQUEST.working_dir, REQUEST.workflow,
      REQUEST.phlynx, REQUEST.python[0], 'Calibration']) expect(text).toContain(said)
    expect(peekReview).toHaveBeenLastCalledWith('r1') // the server learns it is being asked
    expect(open).not.toHaveBeenCalled()
    expect(acceptReview).not.toHaveBeenCalled()
  })

  it('opens the study on Load and reports that it did', async () => {
    const open = await show()
    at('review-accept').click()
    await flushPromises()
    expect(open).toHaveBeenCalledWith({ workingDir: '/s', workflow: REQUEST.workflow })
    expect(reportReview).toHaveBeenCalledWith('r1', 'loaded', 'Loaded calibration')
  })

  it.each([
    ['said', () => Promise.resolve({ error: 'no model' })],
    ['thrown', () => Promise.reject(new Error('no model'))],
  ])('reports a study that did not open (%s)', async (_how, open) => {
    await show({ open })
    at('review-accept').click()
    await flushPromises()
    expect(reportReview).toHaveBeenCalledWith('r1', 'failed', 'no model')
  })

  it('opens nothing here for a review of a PhLynx model alone', async () => {
    acceptReview.mockResolvedValue({ ...REQUEST, working_dir: null, workflow: null })
    const open = await show()
    at('review-accept').click()
    await flushPromises()
    expect(open).not.toHaveBeenCalled()
    expect(reportReview).not.toHaveBeenCalled()
  })

  it('refuses on Discard', async () => {
    const open = await show()
    at('review-refuse').click()
    await flushPromises()
    expect(refuseReview).toHaveBeenCalledWith('r1')
    expect(open).not.toHaveBeenCalled()
  })

  it('polls in a hidden tab, shows a later request and closes when answered elsewhere', async () => {
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    await show()
    peekReview.mockResolvedValue({ ...REQUEST, id: 'r2', title: 'A later one' })
    tick()
    await flushPromises()
    expect(at('review-title').textContent).toBe('A later one')
    peekReview.mockResolvedValue(null)
    tick()
    await flushPromises()
    expect(wrapper.findComponent({ name: 'Dialog' }).props('visible')).toBe(false)
    hidden.mockRestore()
  })
})
