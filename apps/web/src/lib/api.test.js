import { describe, it, expect, vi, beforeEach } from 'vitest'

vi.mock('axios', () => ({
  default: { get: vi.fn(), post: vi.fn() },
}))

import axios from 'axios'
import {
  getWarmupWarning,
  runWorkflow,
  checkHealth,
  uploadCellML,
  fetchModelFile,
  simulate,
  uploadParamsForId,
  startCalibration,
  startSensitivity,
  errorMessage,
  fetchExampleModel,
  costSensitivity,
  costAtParams,
  editModelSource,
  modelSourceUrl,
  peekInbox,
  liveRunStopped,
  cancelLiveRun,
  dropWaitingRuns,
  openWorkflowView,
  makeWorkflowSweep,
  runProtocol,
} from './api'
import { PAGE_ID } from './presence.js'

beforeEach(() => {
  axios.get.mockReset()
  axios.post.mockReset()
})

describe('api client', () => {
  it('test_health_endpoint_called', async () => {
    axios.get.mockResolvedValue({ data: { status: 'ok' } })
    const ok = await checkHealth()
    expect(ok).toBe(true)
    expect(axios.get).toHaveBeenCalledOnce()
  })

  it('fetches an example as a blob, so a .omex survives the trip', async () => {
    // Text would run the zip through a character codec and corrupt it (#180).
    const blob = new Blob([new Uint8Array([0x50, 0x4b, 3, 4])], { type: 'application/zip' })
    axios.get.mockResolvedValue({ data: blob })
    const file = await fetchExampleModel('3compartment', '3compartment.omex')
    expect(axios.get.mock.calls[0][1]).toMatchObject({ responseType: 'blob' })
    expect(file.name).toBe('3compartment.omex')
    expect(file.type).toBe('application/zip')
  })

  it('never fetches the example from the browser cache', async () => {
    // The bytes go straight back to the upload route, so a cached copy decides
    // which version is imported -- and an entry cached before the route grew its
    // no-cache header is still reusable without asking the server. That is a
    // stale example loading from a server serving the current one.
    const blob = new Blob([new Uint8Array([0x50, 0x4b])], { type: 'application/zip' })
    axios.get.mockResolvedValue({ data: blob })
    await fetchExampleModel('3compartment', '3compartment.omex')
    await fetchExampleModel('3compartment', '3compartment.omex')
    const [first, second] = axios.get.mock.calls.map((call) => call[1])
    expect(first.headers).toMatchObject({ 'Cache-Control': 'no-cache' })
    expect(first.params._).toBeTruthy()
    // Two loads, two URLs: neither can be answered by what the other left behind.
    expect(second.params._).toBeGreaterThanOrEqual(first.params._)
  })

  it("runs a workflow on the top bar's cores unless it names its own", async () => {
    axios.post.mockResolvedValue({ data: { job_id: 'j' } })
    await runWorkflow({ only: 'fit' })
    expect(axios.post.mock.calls.at(-1)[1]).not.toHaveProperty('num_cores')
    await runWorkflow({ only: 'fit', numCores: 3 })
    expect(axios.post.mock.calls.at(-1)[1].num_cores).toBe(3)
  })

  it('test_upload_cellml_resolves_model_id', async () => {
    axios.post.mockResolvedValue({ data: { model_id: 'abc123', name: 'm' } })
    const file = new File(['<model/>'], 'm.cellml')
    const data = await uploadCellML(file)
    expect(data.model_id).toBe('abc123')
    expect(axios.post).toHaveBeenCalledOnce()
  })

  it('names each file of a folder by its path in it', async () => {
    axios.post.mockResolvedValue({ data: { model_id: 'abc' } })
    const ticks = new File(['u'], 'ticks.cellml')
    Object.defineProperty(ticks, 'webkitRelativePath', { value: 'study/units/ticks.cellml' })
    await uploadCellML([new File(['m'], 'model.cellml'), ticks])
    const form = axios.post.mock.calls[0][1]
    expect(form.getAll('files').map((f) => f.name)).toEqual([
      'model.cellml',
      'study/units/ticks.cellml',
    ])
  })

  it("opens a workflow view with another step's inputs only when asked", async () => {
    axios.post.mockResolvedValue({ data: { model_id: 'm' } })
    await openWorkflowView('target', '/w', { inputsFrom: 'fig16_sweep' })
    expect(axios.post.mock.calls[0][1]).toEqual(
      { view: 'target', config_outputs_dir: '/w', inputs_from: 'fig16_sweep' })
    await openWorkflowView('target', '/w')
    expect(axios.post.mock.calls[1][1]).toEqual({ view: 'target', config_outputs_dir: '/w' })
  })

  it('test_simulate_called_with_params', async () => {
    axios.post.mockResolvedValue({ data: { time: [], outputs: {} } })
    const params = { 'Lotka_Volterra_module/alpha': 3 }
    await simulate('mid', params, { simTime: 5 })
    const [, body] = axios.post.mock.calls[0]
    expect(body.model_id).toBe('mid')
    expect(body.params).toEqual(params)
    expect(body.sim_time).toBe(5)
  })

  // Issue #188: the gradient must be of the cost the panel is showing, so the
  // run description travels with it — and the request is cancellable, because a
  // superseded 2M+1-simulation job otherwise holds the engine during a drag.
  it('sends the same run description the live run used, and a cancel signal', async () => {
    axios.post.mockResolvedValue({ data: { cost: 1, params: [] } })
    const controller = new AbortController()
    await costSensitivity('mid', { 'a/alpha': 1 }, {
      paramNames: ['a/alpha'],
      bounds: { 'a/alpha': [0, 2] },
      outputs: ['a/x'],
      relStep: 0.01,
      signal: controller.signal,
    })
    const [url, body, config] = axios.post.mock.calls[0]
    expect(url).toContain('/api/cost_sensitivity')
    expect(body).toMatchObject({
      model_id: 'mid',
      param_names: ['a/alpha'],
      bounds: { 'a/alpha': [0, 2] },
      outputs: ['a/x'],
      rel_step: 0.01,
    })
    // Not sent at all when unset, so the server's default run length applies —
    // the obs_data paths do not send times either.
    expect(body.sim_time).toBeUndefined()
    expect(config.signal).toBe(controller.signal)
  })

  // #333: the model's cost and the emulator's, of one parameter set. Both in
  // one request so they cannot end up describing two different points -- and the
  // point is sent twice on purpose, as physical values for the solver and as
  // theta for the emulator, because a modifier's theta is not its expansion.
  it('asks for both costs of one parameter set, in the two forms they need', async () => {
    axios.post.mockResolvedValue({ data: { cost: { cost: 2 }, emulator_cost: { cost: 1 } } })
    const out = await costAtParams('mid', { 'a/alpha': 1.5 }, {
      analysisParams: { 'a/alpha': 0.5 },
      outputs: ['a/x'],
      workingDir: '/out',
    })
    const [url, body] = axios.post.mock.calls[0]
    expect(url).toContain('/api/cost_at_params')
    expect(body).toMatchObject({
      model_id: 'mid',
      params: { 'a/alpha': 1.5 },
      analysis_params: { 'a/alpha': 0.5 },
      outputs: ['a/x'],
      working_dir: '/out',
    })
    expect(out.emulator_cost).toEqual({ cost: 1 })
  })

  it('omits theta where it is the same as the parameters themselves', async () => {
    axios.post.mockResolvedValue({ data: { cost: null, emulator_cost: null } })
    await costAtParams('mid', { 'a/alpha': 1.5 })
    expect(axios.post.mock.calls[0][1].analysis_params).toBeUndefined()
  })

  it('test_upload_params_for_id_posts_file', async () => {
    axios.post.mockResolvedValue({ data: { params: [] } })
    const file = new File(['a,b'], 'p.csv')
    await uploadParamsForId(file, 'mid')
    const [, body] = axios.post.mock.calls[0]
    expect(body).toBeInstanceOf(FormData)
  })

  it('test_start_calibration_sends_current_params', async () => {
    axios.post.mockResolvedValue({ data: { job_id: 'j1' } })
    const cur = { 'm/a': 1.5, 'm/b': 2.5 }
    await startCalibration('mid', { param_id_method: 'sp_minimize' }, cur)
    const [, body] = axios.post.mock.calls[0]
    expect(body.model_id).toBe('mid')
    expect(body.current_params).toEqual(cur)
  })

  it('test_start_calibration_omits_current_params_when_absent', async () => {
    axios.post.mockResolvedValue({ data: { job_id: 'j1' } })
    await startCalibration('mid', {})
    const [, body] = axios.post.mock.calls[0]
    expect('current_params' in body).toBe(false)
  })

  it('test_start_sensitivity_sends_current_params', async () => {
    axios.post.mockResolvedValue({ data: { job_id: 'j2' } })
    const cur = { 'm/a': 3 }
    await startSensitivity('mid', { method: 'local', nominal: 'current' }, cur)
    const [, body] = axios.post.mock.calls[0]
    expect(body.current_params).toEqual(cur)
  })

  it('asks the backend to open the model source, naming the working dir', async () => {
    // A browser cannot start a local editor, so the copy-and-open is a server
    // action and the working dir is where the editable copy has to land.
    axios.post.mockResolvedValue({
      data: { path: '/study/inputs/funcs/user_model.py', opened: true, runs: true },
    })
    const res = await editModelSource('abc 123', '/study')
    const [url, body] = axios.post.mock.calls[0]
    expect(url).toContain('/api/models/abc%20123/edit')
    expect(body).toEqual({ working_dir: '/study' })
    expect(res.path).toBe('/study/inputs/funcs/user_model.py')
  })

  it('the source URL carries the working dir so the tab shows the edited copy', () => {
    expect(modelSourceUrl('abc')).toMatch(/\/api\/models\/abc\/source$/)
    expect(modelSourceUrl('abc', '/study dir')).toContain(
      'source?working_dir=%2Fstudy%20dir',
    )
  })
})

// Issue #138: a failed simulation showed only "AxiosError: Request failed with
// status code 500" — the server's own explanation never made it to the user.
describe('errorMessage', () => {
  const axiosError = (response) =>
    Object.assign(new Error('Request failed with status code 500'), {
      name: 'AxiosError',
      response,
    })

  it('prefers the detail the backend sent', () => {
    const detail = 'Simulation failed: CV_TOO_MUCH_ACC\nSettings in force: ...'
    expect(errorMessage(axiosError({ status: 500, data: { detail } }))).toBe(detail)
  })

  it('accepts a plain-text body too', () => {
    expect(errorMessage(axiosError({ status: 500, data: 'boom' }))).toBe('boom')
  })

  it('joins the list FastAPI sends for a validation error', () => {
    const detail = [{ loc: ['body', 'sim_time'], msg: 'must be > 0' }, { msg: 'and this' }]
    expect(errorMessage(axiosError({ status: 422, data: { detail } }))).toBe(
      'must be > 0; and this',
    )
  })

  // The reported symptom: an unhandled server error has no body at all, so
  // there is no `detail` to read and String(e) is the bare Axios text.
  it('attributes a body-less failure instead of parroting Axios', () => {
    const msg = errorMessage(axiosError({ status: 500, statusText: 'Internal Server Error' }))
    expect(msg).toContain('HTTP 500')
    expect(msg).toContain('server log')
    expect(msg).not.toContain('AxiosError')
  })

  it('ignores an empty detail rather than showing a blank error', () => {
    expect(errorMessage(axiosError({ status: 500, data: { detail: '   ' } }))).toContain(
      'HTTP 500',
    )
  })

  // No response at all: the server is down / the request never left.
  it('falls back to the error text when there was no response', () => {
    expect(errorMessage(new Error('Network Error'))).toBe('Network Error')
  })
})

describe('getWarmupWarning', () => {
  it("asks for the model's warning and answers null when there is none", async () => {
    axios.get.mockResolvedValue({ data: { warmup_warning: 'Slow plots.' } })
    expect(await getWarmupWarning('m')).toBe('Slow plots.')
    expect(axios.get.mock.calls[0][0]).toMatch(/\/api\/models\/m\/warmup_warning$/)
    axios.get.mockResolvedValue({ data: { warmup_warning: null } })
    expect(await getWarmupWarning('m')).toBe(null)
  })
})

describe('peekInbox', () => {
  it('returns what is pending', async () => {
    axios.get.mockResolvedValue({ data: { pending: { origin: 'x' }, error: null } })
    expect(await peekInbox()).toEqual({ origin: 'x' })
  })

  it('throws a deliveryFailed error for a cuflynx:// link that could not be opened', async () => {
    axios.get.mockResolvedValue({
      data: { pending: null, error: { origin: 'https://a.org', message: 'Could not open it' } },
    })
    await expect(peekInbox()).rejects.toMatchObject({
      deliveryFailed: true,
      message: 'Could not open it',
    })
  })
})

// A live run stopped on purpose answers 409 with detail {stopped, message}.
describe('stopped live runs', () => {
  const stoppedError = (reason) =>
    Object.assign(new Error('Request failed with status code 409'), {
      response: { status: 409, data: { detail: { stopped: reason, message: `The live run was ${reason}.` } } },
    })

  it('names why the run stopped', () => {
    expect(liveRunStopped(stoppedError('superseded'))).toBe('superseded')
    expect(liveRunStopped(stoppedError('cancelled'))).toBe('cancelled')
  })

  it('is null for any other failure', () => {
    expect(liveRunStopped({ response: { status: 500, data: { detail: 'boom' } } })).toBe(null)
    expect(liveRunStopped(new Error('Network Error'))).toBe(null)
  })

  it('reads the message of a structured detail', () => {
    expect(errorMessage(stoppedError('cancelled'))).toBe('The live run was cancelled.')
  })

  it('cancels through the API', async () => {
    axios.post.mockResolvedValue({ data: { cancelled: true } })
    expect(await cancelLiveRun()).toEqual({ cancelled: true })
    expect(axios.post.mock.calls[0][0]).toMatch(/\/api\/simulate\/cancel$/)
    expect(axios.post.mock.calls[0][2]).toEqual({ params: { page: PAGE_ID } })
  })

  it("drops this page's waiting runs through the API", async () => {
    axios.post.mockResolvedValue({ data: { dropped: [2] } })
    expect(await dropWaitingRuns([1, 2])).toEqual([2])
    const [address, body] = axios.post.mock.calls[0]
    expect(address).toMatch(/\/api\/simulate\/drop_waiting$/)
    expect(body).toEqual({ page: PAGE_ID, runs: [1, 2] })
  })

  // #735: the server stops a page's live run when that page leaves or reloads.
  it('names this page in every live run, the id its presence reports use', async () => {
    axios.post.mockResolvedValue({ data: {} })
    await simulate('mid', {})
    await runProtocol('mid', {})
    expect(PAGE_ID).toBeTruthy()
    expect(axios.post.mock.calls.map(([, body]) => body.page)).toEqual([PAGE_ID, PAGE_ID])
  })

  it('fetches a picked model as a File with its server path, a folder as a zip', async () => {
    axios.get.mockResolvedValue({ data: new Blob(['x']) })
    const file = await fetchModelFile('/study/m.cellml')
    expect([file.name, file.path]).toEqual(['m.cellml', '/study/m.cellml'])
    expect((await fetchModelFile('/study/decay/', true)).name).toBe('decay.zip')
  })

  it("reads a failed pick's detail out of its blob", async () => {
    const data = { text: async () => '{"detail":"no such file"}' }
    axios.get.mockRejectedValue({ response: { data } })
    await expect(fetchModelFile('/nope.cellml')).rejects.toMatchObject({
      response: { data: { detail: 'no such file' } },
    })
  })

  it("sends a sweep's groups of parameters that move together as CA's zip", async () => {
    axios.post.mockResolvedValue({ data: {} })
    await makeWorkflowSweep({ stepId: 'scan', parameters: { 'm/a': { values: [1, 2] } },
      design: 'grid', zip: [['m/a', 'm/b']] })
    expect(axios.post.mock.calls[0][0]).toMatch(/\/api\/workflow\/sweep$/)
    expect(axios.post.mock.calls[0][1]).toMatchObject({ step_id: 'scan', zip: [['m/a', 'm/b']] })
  })
})
