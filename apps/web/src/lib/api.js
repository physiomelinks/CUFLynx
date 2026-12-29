import axios from 'axios'
import { relativePath } from './droppedFiles.js'
import { PAGE_ID } from './presence.js'

// Default to same-origin: in production the FastAPI server serves this built app
// and the API under /api; in dev the Vite proxy forwards /api to :8000. Override
// with VITE_API_URL only for a split/remote backend.
const baseURL = import.meta.env?.VITE_API_URL ?? ''

function url(path) {
  return `${baseURL}${path}`
}

/**
 * The most informative text available for a failed request (issue #138).
 *
 * The backend puts the real reason in `detail`, but an unhandled server error
 * has no JSON body at all — and `String(e)` then yields "AxiosError: Request
 * failed with status code 500", which is what the issue was about. Fall through
 * the body shapes FastAPI can produce before giving up on Axios's own text, and
 * keep the status alongside it so a bare failure is at least attributable.
 */
export function errorMessage(e) {
  const res = e?.response
  const data = res?.data
  const detail = typeof data === 'string' ? data : data?.detail
  if (typeof detail === 'string' && detail.trim()) return detail
  // A refusal that carries more than its message (a workflow step's unset
  // parameters, a stopped live run's 409).
  if (typeof detail?.message === 'string' && detail.message.trim()) return detail.message
  // 422s from FastAPI validation arrive as a list of {loc, msg} objects.
  if (Array.isArray(detail) && detail.length) {
    return detail.map((d) => d?.msg || JSON.stringify(d)).join('; ')
  }
  if (res?.status) {
    return `Request failed (HTTP ${res.status}${res.statusText ? ` ${res.statusText}` : ''}). The server did not say why — check the server log.`
  }
  return String(e?.message || e)
}

export async function checkHealth() {
  const { data } = await axios.get(url('/api/health'))
  return data.status === 'ok'
}

export async function listDir(path = null, dirsOnly = false) {
  const { data } = await axios.get(url('/api/fs/list'), {
    params: { ...(path ? { path } : {}), dirs_only: dirsOnly },
  })
  return data
}

/**
 * A model file picked in the in-app browser, as a File, or a folder as a zip File. It
 * carries its server path, which a study manifest and a working-dir zip open by.
 */
export async function fetchModelFile(path, isDir = false) {
  let data
  try {
    ;({ data } = await axios.get(url('/api/fs/model'), { params: { path }, responseType: 'blob' }))
  } catch (e) {
    // An error's JSON arrives as a blob too: read it, so its detail can be shown.
    const text = await e?.response?.data?.text?.()
    if (text) {
      try {
        e.response.data = JSON.parse(text)
      } catch {
        // not JSON: the axios error says enough
      }
    }
    throw e
  }
  const name = path.split(/[/\\]/).filter(Boolean).pop() || 'folder'
  const file = new File([data], isDir ? `${name}.zip` : name)
  file.path = path
  return file
}

export async function makeDir(parent, name) {
  const { data } = await axios.post(url('/api/fs/mkdir'), { parent, name })
  return data
}

/**
 * Runtime config. `workingDir` is optional and only affects
 * `param_modifier_operations`: a modifier the user wrote themselves lives under
 * the working dir, so without it their own modifiers are missing from the
 * params editor's list.
 */
export async function getConfig(workingDir = '') {
  const { data } = await axios.get(url('/api/config'), {
    params: workingDir ? { working_dir: workingDir } : {},
  })
  return data
}

/**
 * Update runtime config. Accepts a string (CA dir, back-compat) or an options
 * object: { caDir, generatedModelFormat, solver, solverInfo, pythonPath }.
 * Omitted fields are left unchanged server-side.
 *
 * The server persists these to a user config file, so they survive a restart —
 * which is what lets the packaged desktop app remember where circulatory_autogen
 * and the analysis interpreter are.
 */
export async function setConfig(opts = {}) {
  const body = {}
  if (typeof opts === 'string') {
    body.ca_dir = opts
  } else {
    if (opts.caDir != null) body.ca_dir = opts.caDir
    if (opts.generatedModelFormat != null)
      body.generated_model_format = opts.generatedModelFormat
    if (opts.solver != null) body.solver = opts.solver
    if (opts.solverInfo != null) body.solver_info = opts.solverInfo
    if (opts.pythonPath != null) body.python_path = opts.pythonPath
    // Global random seed: a number sets it, '' clears it; omit to leave unchanged.
    if (opts.seed !== undefined) body.seed = opts.seed
    // Cores runs use unless a panel overrides them (top bar).
    if (opts.numCores != null) body.num_cores = opts.numCores
    // Where "Edit" sends a study: a URL sets it, '' restores production PhLynx.
    if (opts.phlynxUrl != null) body.phlynx_url = opts.phlynxUrl
    // Module libraries a calibration workflow's library modules are found in; [] clears.
    if (opts.moduleLibraryDirs != null) body.module_library_dirs = opts.moduleLibraryDirs
  }
  const { data } = await axios.post(url('/api/config'), body)
  return data
}

// Accepts a single File or an array of Files (a non-flattened model + its sister
// files). Multiple files go under the `files` field, which the server flattens
// to one CellML 2.0 model; a single file uses `file` (back-compatible).
export async function uploadCellML(fileOrFiles, workingDir = '') {
  const files = Array.isArray(fileOrFiles) ? fileOrFiles : [fileOrFiles]
  const form = new FormData()
  if (files.length === 1) {
    form.append('file', files[0])
  } else {
    // Named by its path in a dropped folder, so a module's `units/` href still resolves.
    for (const f of files) form.append('files', f, relativePath(f))
  }
  // A dropped Myokit model is converted to CellML server-side (#27); the output
  // dir is where the converted file is kept for the user.
  const { data } = await axios.post(url('/api/models/upload'), form, {
    params: workingDir ? { working_dir: workingDir } : {},
  })
  return data
}

/**
 * Direct URL to the file the user wrote, for a model that has one: the `.py` of
 * an external python model, or the `.mmt` a CellML model was converted from
 * (#27). Served inline as text, so it is opened in a tab rather than fetched.
 *
 * Not what the Edit button does any more — that opens the file in the user's own
 * editor, which only a local backend can do. This is the read-only half, and the
 * one a remote or headless deployment can still offer.
 *
 * `workingDir` makes it serve the study's copy when there is one, so the tab and
 * the editor never show different versions of the same model.
 *
 * 404s for a plain CellML model, which is edited in PhLynx instead.
 */
export function modelSourceUrl(modelId, workingDir = '') {
  const base = url(`/api/models/${encodeURIComponent(modelId)}/source`)
  return workingDir ? `${base}?working_dir=${encodeURIComponent(workingDir)}` : base
}

/**
 * Put the model's source under the working dir and open it in the user's
 * editor, on the machine the backend runs on.
 *
 * Returns `{path, filename, opened, editor, reason, runs}`. `opened: false` is a
 * normal answer, not an error — a headless backend has no editor to launch, and
 * the caller should still tell the user where `path` is. `runs` says whether
 * that copy is the file CUFLynx simulates (true for a `.py`; a `.mmt` is the
 * source of a CellML that runs in its place).
 *
 * 422s when no working dir is set: there is nowhere the edit could safely
 * live, and a temp directory is exactly what this replaced.
 */
export async function editModelSource(modelId, workingDir = '') {
  const { data } = await axios.post(url(`/api/models/${encodeURIComponent(modelId)}/edit`), {
    working_dir: workingDir || '',
  })
  return data
}

// Fetch a bundled example as a File, so it can be fed straight through the
// normal upload flow (same path as a dropped file).
//
// As a blob, not text: an example ships as a .omex, and decoding a zip through
// the text codec mangles every byte of it.
export async function fetchExampleModel(name, filename) {
  // Fetched here and posted straight back to the upload route, so the browser
  // cache -- not the server -- decides which version of the example is imported.
  // The route sends `Cache-Control: no-cache`, but an entry cached *before* it
  // did is still reusable without revalidation: a user who once loaded a stale
  // example goes on loading it, from a server that is serving the current one.
  // A URL that never repeats cannot match any of those entries.
  const { data } = await axios.get(url(`/api/examples/${name}`), {
    params: { _: Date.now() },
    responseType: 'blob',
    headers: { 'Cache-Control': 'no-cache' },
  })
  return new File([data], filename, { type: data?.type || 'application/octet-stream' })
}

export async function getVariables(modelId) {
  const { data } = await axios.get(url(`/api/models/${modelId}/variables`))
  return data
}

/** `{ options: { modelUnit: [{ unit, factor }] } }`: units a plot can convert to (#136). */
export async function getUnitOptions(modelId) {
  const { data } = await axios.get(url(`/api/models/${modelId}/unit_options`))
  return data
}

/** Why the model's plots will be slow (a long warm-up at the step cap, #735), or null. */
export async function getWarmupWarning(modelId) {
  const { data } = await axios.get(url(`/api/models/${modelId}/warmup_warning`))
  return data.warmup_warning ?? null
}

// Live runs name their page, so the server stops one whose page has gone (#735).
export async function simulate(modelId, params, options = {}) {
  const body = { model_id: modelId, params, page: PAGE_ID }
  if (options.simTime != null) body.sim_time = options.simTime
  if (options.preTime != null) body.pre_time = options.preTime
  if (options.outputs != null) body.outputs = options.outputs
  // Locates the user's custom operation funcs so a data_item's series_output
  // overlay can be computed (issue #111).
  if (options.workingDir) body.working_dir = options.workingDir
  // "Everything you can" rather than a specific list: unresolvable names are
  // skipped instead of failing the run (#150).
  if (options.bestEffortOutputs) body.best_effort_outputs = true
  const { data } = await axios.post(url('/api/simulate'), body)
  return data
}

/**
 * Why a live run answered without a result: 'superseded' (a newer live run took
 * the worker) or 'cancelled', or null for any other failure.
 */
export function liveRunStopped(e) {
  if (e?.response?.status !== 409) return null
  return e.response.data?.detail?.stopped ?? null
}

/**
 * Stop this page's live run in flight. Resolves to {cancelled, reason?}: a run in
 * the simulation worker or an in-process Myokit run can be stopped.
 */
export async function cancelLiveRun() {
  const { data } = await axios.post(url('/api/simulate/cancel'), null, { params: { page: PAGE_ID } })
  return data
}

export async function runProtocol(modelId, params, options = {}) {
  const body = { model_id: modelId, params, page: PAGE_ID }
  if (options.protocolInfo != null) body.protocol_info = options.protocolInfo
  if (options.outputs != null) body.outputs = options.outputs
  if (options.workingDir) body.working_dir = options.workingDir
  const { data } = await axios.post(url('/api/protocol/run'), body)
  return data
}

// How sensitive the displayed cost is to each parameter (#188): d ln(cost)/d ln(p),
// by central differences about the current slider values. Opt-in, because it
// costs 2M+1 simulations for M parameters — hence `paramNames`, which narrows it
// to the sliders actually on screen, and `bounds`, which only matters where a
// parameter sits at exactly 0 and has no scale of its own.
//
// The run description (outputs / protocolInfo / times) is the same one the live
// run used, so the base cost is the number the panel is showing.
export async function costSensitivity(modelId, params, options = {}) {
  const body = { model_id: modelId, params }
  if (options.paramNames != null) body.param_names = options.paramNames
  if (options.bounds != null) body.bounds = options.bounds
  // Modifier sliders, differenced in θ server-side (#208). Sent only when
  // non-empty so older backends never see an unknown key.
  if (options.modifiers?.length) body.modifiers = options.modifiers
  if (options.relStep != null) body.rel_step = options.relStep
  if (options.simTime != null) body.sim_time = options.simTime
  if (options.preTime != null) body.pre_time = options.preTime
  if (options.outputs != null) body.outputs = options.outputs
  if (options.protocolInfo != null) body.protocol_info = options.protocolInfo
  if (options.workingDir) body.working_dir = options.workingDir
  const { data } = await axios.post(url('/api/cost_sensitivity'), body, {
    signal: options.signal,
  })
  return data
}

/**
 * One parameter set, scored by the model and by the emulator (#333).
 *
 * `{ cost, emulator_cost }`, both in the shape a run's `cost` comes back in, and
 * both from the one CA-backed scorer — so the difference between them is the
 * surrogate's error and nothing else. Both are asked for in a single request so
 * they cannot end up describing two different points.
 *
 * `analysisParams` is the same point written as θ (one value per params_for_id
 * row, at a modifier's anchor rather than its expansion): the emulator was
 * trained on θ and must be given θ. Omit it where the two coincide.
 *
 * `emulator_cost` is null whenever the emulator cannot answer — no bundle, a
 * stale one, no autoemulate in the configured interpreter. That is a silence,
 * not an error.
 */
export async function costAtParams(modelId, params, options = {}) {
  const body = { model_id: modelId, params }
  if (options.analysisParams != null) body.analysis_params = options.analysisParams
  if (options.simTime != null) body.sim_time = options.simTime
  if (options.preTime != null) body.pre_time = options.preTime
  if (options.outputs != null) body.outputs = options.outputs
  if (options.protocolInfo != null) body.protocol_info = options.protocolInfo
  if (options.workingDir) body.working_dir = options.workingDir
  // Which emulator to score with, when the study holds several. Without it the
  // backend falls back to its default, and the emulator cost shown beside the
  // model's would belong to a bundle the user did not choose.
  if (options.emulatorDir) body.emulator_dir = options.emulatorDir
  const { data } = await axios.post(url('/api/cost_at_params'), body, {
    signal: options.signal,
  })
  return data
}

// Load a whole COMBINE archive (.omex): model + obs_data + params_for_id (#149).
// One request, because an archive is the study rather than any one of its files.
export async function uploadOmex(file, workingDir = '') {
  const form = new FormData()
  form.append('file', file)
  const { data } = await axios.post(url('/api/omex/upload'), form, {
    params: workingDir ? { working_dir: workingDir } : {},
  })
  return data
}

// Adopt a libcuflynx user_inputs.yaml's solver settings (solver, solver_info,
// dt). Returns the config payload plus `solver_settings` and `warnings`.
export async function uploadUserInputs(file, workingDir = '') {
  const form = new FormData()
  form.append('file', file)
  const { data } = await axios.post(url('/api/user_inputs/upload'), form, {
    params: workingDir ? { working_dir: workingDir } : {},
  })
  return data
}

// PhLynx hands a study to a running CUFLynx by posting it to the inbox (#287).
// It is *staged*, not imported: CORS stops a page reading our responses, not
// sending requests, so the confirmation in the UI is the security control and
// these three calls are what drives it.
//
// `peekInbox` throws an error with `deliveryFailed: true` when a cuflynx:// link
// could not be opened (the server reports that once, on the next poll).
export async function peekInbox() {
  const { data } = await axios.get(url('/api/inbox'))
  if (data.error) {
    const err = new Error(data.error.message || 'A cuflynx:// link could not be opened')
    err.deliveryFailed = true
    throw err
  }
  return data.pending
}

export async function acceptInbox(workingDir = '') {
  const { data } = await axios.post(url('/api/inbox/accept'), null, {
    params: workingDir ? { working_dir: workingDir } : {},
  })
  return data
}

export async function rejectInbox() {
  const { data } = await axios.post(url('/api/inbox/reject'))
  return data
}

// `save` (#215) asks the server to also write the dated copy where the study
// lives — { workingDir, filename } — instead of the browser downloading it.
// Omitted for a plain upload, which already has a file on disk.
// Build the study as a COMBINE archive for PhLynx (#290). The server assembles
// and base64s it, so the writer lives in one place and the frontend keeps
// assuming nothing about a local backend. What it does with the result is render
// `base64` into an anchor's href and `download_url` into a second one — it never
// *scripts* a navigation. pywebview's macOS backend forwards a new window only
// for `WKNavigationTypeLinkActivated`, so a scripted `window.open` was silently
// dropped and the packaged Mac app sent nothing (#340).
// `source` is 'current' | 'best_fit' | 'as_imported'.
export async function sendToPhlynx(modelId, { source = 'current', values = {}, workingDir = '' } = {}) {
  const { data } = await axios.post(url('/api/phlynx/send'), {
    model_id: modelId,
    source,
    values,
    working_dir: workingDir,
  })
  return data
}

// Whether `source: 'best_fit'` above has a calibration's best fit to send.
export async function phlynxBestFitAvailable(modelId, workingDir = '') {
  const { data } = await axios.get(url('/api/phlynx/best-fit'), {
    params: { model_id: modelId, working_dir: workingDir },
  })
  return data.available
}

// How an editor's Save asks the server to write the file: under `filename` in `workingDir`, or,
// with `forStep` in a workflow step's tab, to the file the step names (the reply's `filename`).
function saveParamsOf(save) {
  if (!save?.filename) return {}
  return {
    filename: save.filename,
    working_dir: save.workingDir || '',
    ...(save.forStep ? { for_step: true } : {}),
  }
}

export async function uploadObsData(modelId, obsData, save = null) {
  const { data } = await axios.post(
    url('/api/obs_data/upload'),
    { model_id: modelId, obs_data: obsData },
    { params: saveParamsOf(save) },
  )
  return data
}

/** The study's obs_data as its file holds it, every key (null when it has none). */
export async function getObsDataDocument(modelId) {
  const { data } = await axios.get(url('/api/obs_data/document'), { params: { model_id: modelId } })
  return data.document
}

/**
 * A workflow step's unset parameters, from a refusal ({step_id, names}), or null: the
 * parameters nothing gives a value, which a protocol in the step's obs_data sets.
 */
export function unsetParameters(e) {
  return e?.response?.data?.detail?.unset_parameters ?? null
}

// Operation (obs_funcs) + cost_type (cost_func) option lists, sourced from
// circulatory_autogen — used to populate the obs_data editor dropdowns. Pass
// refresh=true to re-introspect CA (e.g. after adding a custom operation), and
// workingDir so the user's custom funcs (stored there) appear in the lists.
export async function getObsDataOptions(refresh = false, workingDir = '') {
  const params = {}
  if (refresh) params.refresh = true
  if (workingDir) params.working_dir = workingDir
  const { data } = await axios.get(url('/api/obs_data/options'), { params })
  return data
}

// User-authored observable operation & cost funcs (issues #58 / #104). CUFLynx
// saves them to a file in the user's output directory and points CA at it (CA
// #303). `kind` is 'operation' or 'cost' -> /api/{operation,cost}_funcs;
// `workingDir` is where the funcs live (working_dir).
const FUNC_ENDPOINT = { operation: 'operation_funcs', cost: 'cost_funcs' }

export async function getUserFuncs(kind = 'operation', workingDir = '') {
  const { data } = await axios.get(url(`/api/${FUNC_ENDPOINT[kind]}`), {
    params: workingDir ? { working_dir: workingDir } : {},
  })
  return data
}

export async function saveUserFunc(kind, name, source, workingDir = '') {
  const { data } = await axios.post(url(`/api/${FUNC_ENDPOINT[kind]}`), {
    name,
    source,
    working_dir: workingDir || '',
  })
  return data
}

export async function deleteUserFunc(kind, name, workingDir = '') {
  const { data } = await axios.delete(
    url(`/api/${FUNC_ENDPOINT[kind]}/${encodeURIComponent(name)}`),
    { params: workingDir ? { working_dir: workingDir } : {} },
  )
  return data
}

// Back-compat wrappers (operation-only) for existing callers.
export const getUserOperations = () => getUserFuncs('operation')
export const saveUserOperation = (name, source) => saveUserFunc('operation', name, source)
export const deleteUserOperation = (name) => deleteUserFunc('operation', name)

export async function uploadParamsForId(file, modelId, save = null) {
  const form = new FormData()
  form.append('file', file)
  if (modelId) form.append('model_id', modelId)
  const { data } = await axios.post(url('/api/params_for_id/upload'), form, {
    params: saveParamsOf(save),
  })
  return data
}

// Save the current slider values to a named file (issue #106). Format follows the
// filename extension: `.csv` -> CSV, else numpy `.npy` (default). `order` is the
// qname order for the npy array. Returns { path }.
export async function saveParams(values, order, filename, workingDir = '', result = null) {
  const { data } = await axios.post(url('/api/params/save'), {
    values,
    order,
    filename,
    working_dir: workingDir || '',
    // The traces these values produced, stored under the same prefix so the run
    // can be shown again later without re-running it (#126).
    ...(result ? { result } : {}),
  })
  return data
}

// Saved runs in an output directory (metadata only — no series). Issue #126.
export async function listSavedRuns(workingDir = '') {
  const { data } = await axios.get(url('/api/runs'), {
    params: workingDir ? { dir: workingDir } : {},
  })
  return data
}

// One saved run, with its series, to overlay on the plots.
export async function loadSavedRun(path) {
  const { data } = await axios.get(url('/api/runs/load'), { params: { path } })
  return data
}

// Load slider values from a .npy or .csv file. For npy, `order` (the current
// qnames) names the bare array. Returns { values: { qname: value } }.
export async function loadParams(path, order = []) {
  const { data } = await axios.post(url('/api/params/load'), { path, order })
  return data
}

export async function getCalibrationDefaults() {
  const { data } = await axios.get(url('/api/calibration/defaults'))
  return data
}

export async function getCalibrationPythons(refresh = false) {
  const { data } = await axios.get(
    url(`/api/calibration/pythons${refresh ? '?refresh=true' : ''}`),
  )
  return data
}

export async function startCalibration(modelId, settings, currentParams = null) {
  const { data } = await axios.post(url('/api/calibration/run'), {
    model_id: modelId,
    settings,
    ...(currentParams ? { current_params: currentParams } : {}),
  })
  return data
}

export async function getCalibrationStatus(jobId, offset = 0) {
  const { data } = await axios.get(
    url(`/api/calibration/${jobId}/status?offset=${offset}`),
  )
  return data
}

export async function getCalibrationProgress(jobId) {
  const { data } = await axios.get(url(`/api/calibration/${jobId}/progress`))
  return data
}

export async function cancelCalibration(jobId) {
  const { data } = await axios.post(url(`/api/calibration/${jobId}/cancel`))
  return data
}

// Direct URL to download the calibrated CellML saved when a run finishes (#114).
export function calibratedModelUrl(jobId) {
  return url(`/api/calibration/${encodeURIComponent(jobId)}/calibrated_model`)
}

/** Direct URL to a provenance file of the open workflow run (`provenance.svg`,
 * `provenance_graph.json`); `version` makes a rewritten file a new URL. */
export function workflowProvenanceUrl(name, version = '') {
  const v = version !== '' ? `?v=${encodeURIComponent(version)}` : ''
  return url(`/api/workflow/provenance/${encodeURIComponent(name)}${v}`)
}

export async function getSensitivityDefaults() {
  const { data } = await axios.get(url('/api/sensitivity/defaults'))
  return data
}

// --- Add from dataset: build obs_data from raw recordings -------------------

export async function getObsExtractFormats() {
  const { data } = await axios.get(url('/api/obs_extract/formats'))
  return data
}

// POST rather than GET: it carries an exclude list and per-dataset reader
// settings, which do not belong in a query string, and a scan must not be
// served from the browser cache after the directory has changed.
export async function scanDatasets(payload) {
  const { data } = await axios.post(url('/api/obs_extract/scan'), payload)
  return data
}

export async function loadObsExtractConfig(path) {
  const { data } = await axios.get(url('/api/obs_extract/config'), {
    params: { path },
  })
  return data
}

export async function saveObsExtractConfig(config, { workingDir = '', filename } = {}) {
  const { data } = await axios.post(url('/api/obs_extract/config'), {
    config,
    working_dir: workingDir,
    ...(filename ? { filename } : {}),
  })
  return data
}

// One recording drawn as the config would extract it: { png (base64), window,
// ranges, sweeps, notes }. The whole config is sent so the picture reflects
// unsaved edits (modifiers, ranges, time window, sweep limit).
export async function previewObsExtract(config, caseName) {
  const { data } = await axios.post(url('/api/obs_extract/preview'), {
    config,
    case_name: caseName,
  })
  return data
}

export async function startObsExtract(config, { workingDir = '', modelId = '' } = {}) {
  const { data } = await axios.post(url('/api/obs_extract/run'), {
    config,
    working_dir: workingDir,
    model_id: modelId,
  })
  return data
}

export async function getObsExtractStatus(jobId, offset = 0) {
  const { data } = await axios.get(
    url(`/api/obs_extract/${jobId}/status?offset=${offset}`),
  )
  return data
}

export async function cancelObsExtract(jobId) {
  const { data } = await axios.post(url(`/api/obs_extract/${jobId}/cancel`))
  return data
}

export async function startSensitivity(modelId, settings, currentParams = null) {
  const { data } = await axios.post(url('/api/sensitivity/run'), {
    model_id: modelId,
    settings,
    ...(currentParams ? { current_params: currentParams } : {}),
  })
  return data
}

export async function getSensitivityStatus(jobId, offset = 0) {
  const { data } = await axios.get(
    url(`/api/sensitivity/${jobId}/status?offset=${offset}`),
  )
  return data
}

/**
 * A Sobol run's design with each sample's status, and its indices' convergence once
 * written (CA #702): `{ design, convergence }`, each null until CA writes it. `slot` is
 * 'param_reduction' for a reduction's "Sobol first" run.
 */
export async function getSobolProgress(jobId, slot = 'sensitivity') {
  const { data } = await axios.get(url(`/api/${slot}/${jobId}/sobol-progress`))
  return data
}

export async function cancelSensitivity(jobId) {
  const { data } = await axios.post(url(`/api/sensitivity/${jobId}/cancel`))
  return data
}

// --- Identifiability tab: parameter reduction + identifiability analysis ------

/** CA's param_reduction and identifiability_analysis descriptors. */
export async function getIdentifiabilityDefaults() {
  const { data } = await axios.get(url('/api/identifiability/defaults'))
  return data
}

/** Sobol runs a reduction can read: `{ runs: [{ dir, num_samples, has_samples, ... }] }`. */
export async function listSobolRuns(configOutputsDir = '') {
  const { data } = await axios.get(url('/api/param_reduction/sobol_runs'), {
    params: configOutputsDir ? { config_outputs_dir: configOutputsDir } : {},
  })
  return data
}

export async function startParamReduction(modelId, settings, currentParams = null) {
  const { data } = await axios.post(url('/api/param_reduction/run'), {
    model_id: modelId,
    settings,
    ...(currentParams ? { current_params: currentParams } : {}),
  })
  return data
}

export async function getParamReductionStatus(jobId, offset = 0) {
  const { data } = await axios.get(
    url(`/api/param_reduction/${jobId}/status?offset=${offset}`),
  )
  return data
}

export async function cancelParamReduction(jobId) {
  const { data } = await axios.post(url(`/api/param_reduction/${jobId}/cancel`))
  return data
}

/** The pca reduction's mode heatmap, served by the API (never a blob: URL). */
export function paramReductionHeatmapUrl(reportDir) {
  return url(`/api/param_reduction/heatmap?report_dir=${encodeURIComponent(reportDir)}`)
}

/** Make the reduction's reduced_params_for_id.json the study's params_for_id. */
export async function adoptReducedParams(modelId, reportDir) {
  const { data } = await axios.post(url('/api/param_reduction/adopt'), {
    model_id: modelId,
    report_dir: reportDir,
  })
  return data
}

// --- Reduced-order models (the Surrogate tab's ROM section) --------------------
//
// A ROM is set up by a rom setup file (libcuflynx's rom_setup.schema.json) and built by libcuflynx's
// `cuflynx-rom setup`; the backend launches it and reads back what it wrote. ROMs are not in the public
// libcuflynx release yet, so `available: false` with a reason is the normal answer there.

/** `{ available, reason, interpreter }`; `refresh` asks again instead of the cached answer. */
export async function getRomAvailability(refresh = false) {
  const { data } = await axios.get(url(`/api/rom/availability${refresh ? '?refresh=true' : ''}`))
  return data
}

/** A setup's `{ ok, problems: [{where, message}], description, default_root, has_results }`. */
export async function checkRomSetup(setup) {
  const { data } = await axios.post(url('/api/rom/check'), { setup })
  return data
}

/** Start `fit` (default) or `runs`; `{ job_id, root }`. */
export async function startRomRun(setup, { action = 'fit', root = '', methods = null, seed = null } = {}) {
  const { data } = await axios.post(url('/api/rom/run'), { setup, action, root, methods, seed })
  return data
}

export async function getRomStatus(jobId, offset = 0) {
  const { data } = await axios.get(url(`/api/rom/${jobId}/status?offset=${offset}`))
  return data
}

export async function cancelRomRun(jobId) {
  const { data } = await axios.post(url(`/api/rom/${jobId}/cancel`))
  return data
}

/** A finished fit's `{ root, results, rows }` (rows: one per method). */
export async function getRomResults(root) {
  const { data } = await axios.get(url(`/api/rom/results?root=${encodeURIComponent(root)}`))
  return data
}

// --- Emulator (surrogate model, CA #333) -------------------------------------

/** The emulator settings form, from circulatory_autogen's `emulation` schema. */
export async function getEmulatorDefaults() {
  const { data } = await axios.get(url('/api/emulator/defaults'))
  return data
}

/**
 * The trained emulator for this study, if any: `{ emulator_dir, metadata,
 * choices, chosen }`. `metadata` is null when nothing has been trained yet, which
 * is the normal starting state rather than an error.
 *
 * `choices` is every bundle the study could be read with -- a study that fits one
 * design with several emulator families has more than one, and which of them is
 * meant is then a decision rather than something to derive. `emulatorDir` makes
 * that decision; it is ignored unless it names one of the choices.
 */
export async function getEmulatorInfo(modelId, configWorkingDir = '', emulatorDir = '') {
  const { data } = await axios.get(
    url(
      `/api/emulator/info?model_id=${encodeURIComponent(modelId)}` +
        `&working_dir=${encodeURIComponent(configWorkingDir || '')}` +
        `&emulator_dir=${encodeURIComponent(emulatorDir || '')}`,
    ),
  )
  return data
}

export async function startEmulatorTraining(modelId, settings) {
  const { data } = await axios.post(url('/api/emulator/train'), {
    model_id: modelId,
    settings,
  })
  return data
}

export async function getEmulatorStatus(jobId, offset = 0) {
  const { data } = await axios.get(
    url(`/api/emulator/${jobId}/status?offset=${offset}`),
  )
  return data
}

export async function cancelEmulatorTraining(jobId) {
  const { data } = await axios.post(url(`/api/emulator/${jobId}/cancel`))
  return data
}

/**
 * The emulator's predicted features at the given parameter values.
 * `{ labels, values, in_box, cost }` — drawn beside the model's own features so
 * the two can be compared against the ground truth while a slider moves.
 *
 * `cost` is what those predicted features cost against the loaded obs_data,
 * scored by the same code that scores the solver's (#333). It rides on this
 * request because this request is already made whenever the parameters settle,
 * so the emulator's cost and the model's describe one parameter set rather than
 * two. Null when there is no obs_data or CA cannot score it.
 */
export async function predictEmulator(modelId, params, settings = {}) {
  const { data } = await axios.post(url('/api/emulator/predict'), {
    model_id: modelId,
    params,
    settings,
  })
  return data
}

export async function getUQDefaults() {
  const { data } = await axios.get(url('/api/uq/defaults'))
  return data
}

export async function startUQ(modelId, settings) {
  const { data } = await axios.post(url('/api/uq/run'), {
    model_id: modelId,
    settings,
  })
  return data
}

export async function getUQStatus(jobId, offset = 0) {
  const { data } = await axios.get(url(`/api/uq/${jobId}/status?offset=${offset}`))
  return data
}

/**
 * Posterior draws pushed back through the model, against the measurements.
 *
 * Fetched once when a run finishes rather than polled: it is a whole sweep of the model, so it
 * does not exist until the run is over and does not change afterwards. Everything comes back in
 * units of each measurement's own standard deviation -- scaled on the server, so two clients
 * cannot draw two different figures from one run.
 */
/**
 * Everything a finished run left in a working dir (#255).
 *
 * The panels are filled by job polls, so without this a run made outside the app -- by
 * cuflynx-param-id, by a generated run_pipeline.py, or by this app yesterday -- is invisible
 * even though every file is there. Returns `found` and `missing` alongside the data, so the
 * caller can say what it loaded rather than leaving empty panels to be interpreted.
 */
/**
 * Open the model, obs_data and params_for_id a finished run was made from (#255).
 *
 * Answers in the same shape as an archive upload, because the server loads them
 * through the same importer -- so the caller applies it exactly as it applies a
 * dropped .omex, rather than growing a second way to install a study.
 */
export async function openStudyFromOutputs(dir, runDir = null, filePrefix = null) {
  const { data } = await axios.post(url('/api/working-dir/study'), {
    dir,
    run_dir: runDir,
    file_prefix: filePrefix,
  })
  return data
}

/**
 * Which working dir a dropped `<study>_cuflynx_study.json` opens. `text` is
 * the file's contents; `path` is its location when the shell knows it (a browser
 * drop does not, and the manifest's own `study_dir` answers instead, or with none the
 * current `workingDir` when it holds the manifest).
 */
export async function openStudyManifest(text, path, workingDir) {
  const body = { content: text }
  if (path) body.path = path
  if (workingDir) body.working_dir = workingDir
  const { data } = await axios.post(url('/api/working-dir/manifest'), body)
  return data
}

// What a dropped .zip is: `{kind: 'omex'}`, or a zipped working dir staged on the
// server, `{kind: 'working_dir', token, study_name, default_dir}`. `path` is where the
// zip is, when the desktop shell exposes it: the proposed folder is then beside it.
export async function inspectWorkingDirZip(file, path) {
  const form = new FormData()
  form.append('file', file)
  const { data } = await axios.post(url('/api/working-dir/zip'), form, {
    params: path ? { zip_path: path } : {},
  })
  return data
}

// Extract a staged working-dir zip into `dest`. Answers like openStudyManifest, plus
// `warnings`. A 409 means `dest` already holds files: ask, then pass `overwrite`.
export async function extractWorkingDirZip(token, dest, overwrite = false) {
  const { data } = await axios.post(url('/api/working-dir/zip/extract'), {
    token,
    dest,
    overwrite,
  })
  return data
}

/**
 * The runs a working dir holds, for preparing it for export (#399).
 *
 * @param {string} dir - The working dir.
 * @returns {Promise<{dir: string, runs: Object[], keep: string[], zip_path: string, busy: string[]}>}
 *   Each run's id, kind, label, time, size, holding workflow and lock; the runs ticked by default.
 */
export async function getExportPlan(dir) {
  const { data } = await axios.get(url('/api/working-dir/export-plan'), { params: { dir } })
  return data
}

/**
 * Whether a working dir keeps one copy of each input, for git to keep the history (#676).
 *
 * @param {string} dir - The working dir.
 * @returns {Promise<{on: boolean, root: string|null}>} The mode, and the working dir that set it
 *   (`dir` or a folder holding it).
 */
export async function getOneCopy(dir) {
  const { data } = await axios.get(url('/api/working-dir/one-copy'), { params: { dir } })
  return data
}

/**
 * Make a working dir keep one copy of each input, overwritten when it changes, or dated copies.
 *
 * @param {string} dir - The working dir.
 * @param {boolean} on - Keep one copy (true) or dated copies (false).
 * @returns {Promise<{on: boolean, root: string|null}>} The mode as it now is.
 */
export async function setOneCopy(dir, on) {
  const { data } = await axios.post(url('/api/working-dir/one-copy'), { dir, on })
  return data
}

/**
 * Delete the runs not kept, with the input versions only they used, then zip the working dir.
 *
 * @param {string} dir - The working dir.
 * @param {string[]} keep - The ids of the runs to keep.
 * @param {{dryRun?: boolean, zipPath?: string, leaveOut?: string}} [options] - Only say what would go;
 *   where the zip goes; what it leaves out: 'nothing', 'traces' (sweep and simulate steps) or 'results'.
 * @returns {Promise<{deleted: {runs: string[], inputs: string[], bytes: number}, zip?: string}>}
 */
export async function prepareExport(dir, keep, { dryRun = false, zipPath = null, leaveOut = 'traces' } = {}) {
  const { data } = await axios.post(url('/api/working-dir/prepare-export'), {
    dir,
    keep,
    dry_run: dryRun,
    zip_path: zipPath || null,
    leave_out: leaveOut,
  })
  return data
}

/**
 * Show a file in the platform's file manager.
 *
 * @param {string} path - The file.
 * @returns {Promise<{opened: boolean, reason: string}>}
 */
export async function revealFile(path) {
  const { data } = await axios.post(url('/api/reveal'), { path })
  return data
}

// `workflow`: which of the folder's workflows to open, when it has several.
export async function loadWorkingDir(dir, filePrefix, runDir, workflow) {
  const params = new URLSearchParams({ dir })
  if (filePrefix) params.set('file_prefix', filePrefix)
  if (runDir) params.set('run_dir', runDir)
  if (workflow) params.set('workflow', workflow)
  const { data } = await axios.get(url(`/api/working-dir/load?${params.toString()}`))
  return data
}

export async function getUQPosteriorPredictive(jobId) {
  const { data } = await axios.get(url(`/api/uq/${jobId}/posterior-predictive`))
  return data
}

/**
 * The growing MCMC chain, as the three views the Progress tab draws (#244).
 *
 * Separate from getUQStatus because it is the heaviest thing a run produces: status is polled
 * for log lines at a rate that suits text, this at one that suits a plot.
 */
export async function getUQProgress(jobId) {
  const { data } = await axios.get(url(`/api/uq/${jobId}/progress`))
  return data
}

export async function cancelUQ(jobId) {
  const { data } = await axios.post(url(`/api/uq/${jobId}/cancel`))
  return data
}

export async function exportPipeline(payload) {
  const { data } = await axios.post(url('/api/export/pipeline'), payload)
  return data
}

export async function exportPlotting(payload) {
  const { data } = await axios.post(url('/api/export/plotting'), payload)
  return data
}

// --- Calibration workflows (circulatory_autogen's libcuflynx.calibration_workflow) ---

/** The open workflow: its file, which parameter of each step lands where, each step's state. */
export async function getWorkflow() {
  const { data } = await axios.get(url('/api/workflow'))
  return data
}

/**
 * The background build of the open workflow's tabs: {state: building | paused | done |
 * declined, left, seconds_per_box, predicted_s, budget_s}, or null.
 */
export async function getWorkflowWarmUp() {
  const { data } = await axios.get(url('/api/workflow/warm-up'))
  return data.warm_up ?? null
}

/** Build every tab of the open workflow ahead (everything), or none. */
export async function buildWorkflowTabs(everything) {
  const { data } = await axios.post(url('/api/workflow/warm-up'), { everything })
  return data.warm_up ?? null
}

/** The working dir's workflows ({path, name, steps, modified}, latest first) and the open one. */
export async function listWorkflows(workingDir = '') {
  const { data } = await axios.get(url('/api/workflow/list'), {
    params: { config_outputs_dir: workingDir },
  })
  return data
}

/**
 * Delete a step of the open workflow, reconnecting what took from it. When more steps would
 * go, nothing changes unless `confirm`: `{applied: false, deleted, rewired, dropped}`.
 */
export async function deleteWorkflowStep(step, confirm = false) {
  const { data } = await axios.post(url('/api/workflow/step/delete'), { step, confirm })
  return data
}

/**
 * What passes along one arrow of the open workflow's chart (`source` -> `target` by `key`):
 * `{what, recorded, rows, prior, distribution, emulator, model, note}`.
 */
export async function getWorkflowEdge(source, target, key) {
  const { data } = await axios.get(url('/api/workflow/edge'), { params: { source, target, key } })
  return data
}

/** Rename a step of the open workflow (and every reference to it); its results move with it. */
/**
 * Start a second CUFLynx server for `workingDir` (a run goes on in this one); returns
 * `{url}`, to be opened from a link the user clicks (never window.open: the macOS webview
 * drops it).
 */
export async function openNewWindow(workingDir) {
  const { data } = await axios.post(url('/api/window/new'), { working_dir: workingDir })
  return data
}

/**
 * Paste a copy of a step right below it, with its own copies of the step's data files.
 * Returns the workflow's description, with the copy's id as `copied`.
 */
export async function copyWorkflowStep(step) {
  const { data } = await axios.post(url('/api/workflow/step/copy'), { step })
  return data
}

export async function renameWorkflowStep(step, to) {
  const { data } = await axios.post(url('/api/workflow/step/rename'), { step, to })
  return data
}

/**
 * Change a calibration step's settings (the Calibration panel's, CalibrationSettingsForm)
 * without running it; the step is then stale. Returns the workflow's description.
 */
export async function saveWorkflowStepSettings(stepId, settings) {
  const { data } = await axios.post(url('/api/workflow/step/settings'), { step_id: stepId, settings })
  return data
}

/** The step a run of `flavour` (sobol, local, mcmc, laplace, else the step kind) from step
 * `stepId`'s tab changes, with study `modelId` loaded: its id, or null when it adds one. */
export async function getWorkflowNextStep(stepId, flavour, modelId) {
  const { data } = await axios.get(url('/api/workflow/step/next'),
    { params: { step_id: stepId, flavour, model_id: modelId } })
  return data?.step ?? null
}

/**
 * Draw or change an arrow of the open workflow:`target` takes `source` by `key` (CA's key),
 * with a list key's `options` ({kind, inflate, parameters, objective}); `old_key` when
 * changing what an existing arrow passes. Returns the workflow's description.
 */
export async function drawWorkflowLink({ source, target, key, options = null, oldKey = null }) {
  const { data } = await axios.post(url('/api/workflow/link'),
    { source, target, key, options, old_key: oldKey })
  return data
}

/** Take an arrow of the open workflow away. */
export async function deleteWorkflowLink({ source, target, key }) {
  const { data } = await axios.post(url('/api/workflow/link/delete'), { source, target, key })
  return data
}

/** Where a box of the chart sits: its column (of steps) and its order there. */
export async function placeWorkflowNode(node, col, row) {
  const { data } = await axios.post(url('/api/workflow/position'), { node, col, row })
  return data
}

/**
 * A new step on the chart (a draft): the description, with `draft` its id. `onTarget`: after
 * the target, a simulation of the merged target set up in its form.
 */
export async function addWorkflowDraft(col = null, row = null, onTarget = false, model = null,
  action = null) {
  const { data } = await axios.post(url('/api/workflow/draft'),
    { col, row, on_target: onTarget, model, action })
  return data
}

/** Make a Set values by hand box a set step: [{parameter, value, reason}]. */
export async function setWorkflowValues({ draft = null, stepId = null, entries, point = false }) {
  // stepId: the set step its Edit settings rewrites (#517)
  const { data } = await axios.post(url('/api/workflow/set_values'),
    { draft: draft || null, step_id: stepId || null, entries, point })
  return data
}

/**
 * Record where a value of the workflow's target comes from, in the target's parameters file:
 * its origin (one of libcuflynx's; '' for not recorded), data reference and reason. Returns
 * the workflow described again, the value in its origin's box.
 */
export async function setWorkflowValueOrigin({ name, origin = '', dataReference = '', reason = '',
  value = null }) {
  const { data } = await axios.post(url('/api/workflow/value_origin'), {
    name, origin: origin || null, data_reference: dataReference, reason,
    // the value itself, set by hand or measured (#517); null keeps the target's
    value: value === '' || value == null ? null : Number(value),
  })
  return data
}

/**
 * The target's own Python derivation `name`, for its form ({name, symbol?, inputs, outputs,
 * fixed_constants, function, source, comment}); null for a CellML or a module library's one.
 */
export async function getWorkflowPythonDerivation(name) {
  const { data } = await axios.get(url('/api/workflow/python_derivation'), { params: { name } })
  return data.derivation
}

/**
 * Set the target's value `output` by a Python derivation the user writes (Q-0337: CellML
 * derivations stay the default): `derivation` is {name, symbol, source, function, inputs:
 * {symbol: {parameter|input_item|data_item: name}}, fixed_constants: [{name, value, units,
 * origin, reason, data_reference}], comment}. Returns the workflow described again.
 */
export async function setWorkflowPythonDerivation({ output, derivation }) {
  const { data } = await axios.post(url('/api/workflow/python_derivation'), { output, derivation })
  return data
}

/** Remove the target's own Python derivation `name`. Returns the workflow described again. */
export async function removeWorkflowPythonDerivation(name) {
  const { data } = await axios.post(url('/api/workflow/python_derivation/remove'), { name })
  return data
}

/**
 * Calibrate a value of the target between `min` and `max` (#517): added to the calibration
 * step `step`'s params_for_id, or, with no step, a new calibration step on the study's
 * (`modelId`) obs_data. Returns the workflow described again.
 */
export async function calibrateWorkflowValue({ name, min, max, step = null, modelId = null }) {
  const { data } = await axios.post(url('/api/workflow/calibrate_value'), {
    name, min: Number(min), max: Number(max), step: step || null, model_id: modelId,
  })
  return data
}

/**
 * Several values of the target at once, as one edit with one CA check (#554): each of `values`
 * ({name, min, max}) calibrated between its bounds (`calibrate`, into `step` or a new step on
 * the study's obs_data), or else given one `origin`, `dataReference` and `reason`. An error
 * names its value. Returns the workflow described again.
 */
export async function editWorkflowValues({ values, calibrate = false, origin = '',
  dataReference = '', reason = '', step = null, modelId = null }) {
  const { data } = await axios.post(url('/api/workflow/values'), {
    values: values.map(({ name, min, max }) => ({ name, min: min ?? null, max: max ?? null })),
    calibrate, origin: origin || null, data_reference: dataReference, reason,
    step: step || null, model_id: modelId,
  })
  return data
}

/**
 * Set a shared fit step's ties and optimiser, checked by CA.
 *
 * @param {Object} form - {stepId, tie: [[target name]], paramIdMethod, optimiserOptions}.
 * @returns {Promise<Object>} The described workflow.
 */
export async function saveSharedFitStep({ stepId, tie, paramIdMethod = null, optimiserOptions = {} }) {
  const { data } = await axios.post(url('/api/workflow/shared_fit'), {
    step_id: stepId, tie, param_id_method: paramIdMethod, optimiser_options: optimiserOptions })
  return data
}

/** Make a Fit calibrations together box one shared fit step, the calibrations drawn into it its
 * parts, with no ties yet (saveSharedFitStep sets them). */
export async function makeSharedFitStep({ draft }) {
  const { data } = await axios.post(url('/api/workflow/shared_fit/make'), { draft })
  return data
}

/** Make a Choose a parameter set by cost box a combine step of the steps drawn into it
 * (CA's combine.method: best_fit or mean). */
export async function combineWorkflowSteps({ draft, method = 'best_fit' }) {
  const { data } = await axios.post(url('/api/workflow/combine'), { draft, method })
  return data
}

/** What a figure action box can draw: {functions: [{function, script, standard, name,
 * parameters, doc}], kinds: {name: {step_kinds, description}}} (CA's input kinds). */
export async function workflowFigureFunctions() {
  const { data } = await axios.get(url('/api/workflow/figure_functions'))
  return data
}

/** A figure script beside the workflow to edit, `figures/<name>.py`: {script, path, text,
 * exists}, the text a template taking `inputs` ({param: {kind, step}}) when it is new. */
export async function openWorkflowFigureScript({ name, inputs = {}, description = '' }) {
  const { data } = await axios.post(url('/api/workflow/figure_script/open'),
    { name, inputs, description })
  return data
}

/** Save a figure script beside the workflow: {script, path, functions}. */
export async function writeWorkflowFigureScript({ name, text }) {
  const { data } = await axios.post(url('/api/workflow/figure_script'), { name, text })
  return data
}

/** Save a figure script and draw `function` of it from the workflow's run: {script, path,
 * functions, files}, each file served at `workflowFigurePreviewUrl`. */
export async function plotWorkflowFigure({ name, text, function: fn, inputs }) {
  const { data } = await axios.post(url('/api/workflow/figure_preview'),
    { name, text, function: fn, inputs })
  return data
}

/** Make a figure action box CA's figure step: `function` (`<script>:<name>`) and per
 * parameter the step it reads and the input kind ({param: {kind, step}}). With `stepId`
 * instead of `draft`, that figure step is edited in place. */
export async function makeWorkflowFigure({ draft = null, stepId = null, function: fn, inputs,
  description = '' }) {
  const { data } = await axios.post(url('/api/workflow/figure_step'),
    { draft, step_id: stepId, function: fn, inputs, description })
  return data
}

/** The study's params_for_id entries a reduction chosen by hand can keep (CA's labels). */
export async function workflowReductionCandidates(modelId, stepId = null) {
  // stepId: a reduction's own params_for_id, for its Edit settings (#517)
  const params = stepId ? { step_id: stepId } : { model_id: modelId }
  const { data } = await axios.get(url('/api/workflow/reduction_candidates'), { params })
  return data
}

/** Make a model box a reduction chosen by hand: the entries kept, and why. */
export async function chooseWorkflowParameters({ draft = null, stepId = null, modelId, parameters,
  reason }) {
  const { data } = await axios.post(url('/api/workflow/choose_parameters'),
    { draft: draft || null, step_id: stepId || null, model_id: modelId, parameters, reason })
  return data
}

/** An orange box's Calibrate these: a model box right of the reduction `stepId`, taking the
 * parameters it keeps; `draft` in the response is its id. */
export async function calibrateWorkflowReduction(stepId) {
  const { data } = await axios.post(url('/api/workflow/calibrate_reduction'), { step_id: stepId })
  return data
}

/** Make the parameters the reduction `stepId` keeps the study's params_for_id (an upload's
 * shape back). */
export async function adoptWorkflowReduction(modelId, stepId) {
  const { data } = await axios.post(url('/api/workflow/reduction/adopt'),
    { model_id: modelId, step_id: stepId })
  return data
}

/** Several boxes placed at once ({id: {col, row}}): a new column made in a gap. */
export async function placeWorkflowNodes(positions) {
  const { data } = await axios.post(url('/api/workflow/positions'), { positions })
  return data
}

/** Name a stage column of the chart (`col` in the layout's numbering); '' gives its own back. */
export async function nameWorkflowColumn(col, name) {
  const { data } = await axios.post(url('/api/workflow/column'), { col, name })
  return data
}

/** Set the open workflow's description; '' removes it. Returns the workflow's description. */
export async function setWorkflowDescription(description) {
  const { data } = await axios.post(url('/api/workflow/description'), { description })
  return data
}

/**
 * Write the open workflow's complete run as the library model's parameter set it belongs to, with
 * its calibration record (libcuflynx's write_default_set). Returns the workflow described again.
 */
export async function writeWorkflowParameterSet(replace = false) {
  const { data } = await axios.post(url('/api/workflow/parameter_set'), { replace })
  return data
}

/** A new stage at `fromCol`: the column names from there on move one column on. */
export async function shiftWorkflowColumnNames(fromCol) {
  const { data } = await axios.post(url('/api/workflow/column/shift'), { from_col: fromCol })
  return data
}

/**
 * The module versions the open workflow's target uses, each a model a new step can analyse
 * alone (#632): `[{model: {module_type, version, parameterisation}, instances}]`.
 */
export async function getWorkflowTargetModules() {
  const { data } = await axios.get(url('/api/workflow/target_modules'))
  return data.modules ?? []
}

/**
 * Make an after-target new step a simulation of the merged target: its protocol (`obsData`,
 * else the study `modelId`'s obs_data), `outputs` recorded, swept `parameters`
 * ({name: CA's sweep_range}), `design`, `zip` (groups of parameters that move together) and
 * `dt`. With `stepId` instead of `draft`, that simulate or sweep step is edited in place (its own
 * obs_data kept unless `obsData` is given).
 */
export async function makeWorkflowSweep({ draft = null, stepId = null, obsData = null,
  modelId = null, outputs = [], parameters = {}, design = null, zip = null, dt = null }) {
  const { data } = await axios.post(url('/api/workflow/sweep'), {
    draft, step_id: stepId, obs_data: obsData, model_id: modelId, outputs, parameters, design,
    zip, dt })
  return data
}

export async function deleteWorkflowDraft(draft) {
  const { data } = await axios.post(url('/api/workflow/draft/delete'), { draft })
  return data
}

/** Move a step of the open workflow to `index`; the server refuses it above a step it takes from. */
export async function moveWorkflowStep(step, index) {
  const { data } = await axios.post(url('/api/workflow/step/move'), { step, index })
  return data
}

/** Open a calibration_workflow.json by path, or reopen a workflow run directory. */
/**
 * Bring the workflow a returning archive was sent from up to date with the archive's
 * (#640): `archiveWorkflow` is the import's `calibration_workflow.path`. Returns
 * `{origin, written, added, held, conflicts, backup}`.
 */
export async function updateWorkflowFromArchive(archiveWorkflow, workingDir) {
  const { data } = await axios.post(url('/api/workflow/update_from_archive'),
    { archive_workflow: archiveWorkflow, working_dir: workingDir })
  return data
}

export async function loadWorkflow({ path = '', runDir = '', workingDir = '' } = {}) {
  const { data } = await axios.post(url('/api/workflow/load'), {
    path,
    run_dir: runDir,
    working_dir: workingDir,
  })
  return data
}

/**
 * Start a new workflow of the study's model in the working dir, with no steps yet, and open
 * it: New step puts boxes on it before any run (#512).
 */
export async function newWorkflowFile(modelId, workingDir) {
  const { data } = await axios.post(url('/api/workflow/new'), {
    model_id: modelId,
    config_outputs_dir: workingDir,
  })
  return data
}

/** Open an uploaded calibration_workflow.json (a browser cannot name its path). */
export async function uploadWorkflow(file, workingDir = '') {
  const form = new FormData()
  form.append('file', file)
  const { data } = await axios.post(url('/api/workflow/upload'), form, {
    params: workingDir ? { working_dir: workingDir } : {},
  })
  return data
}

export async function closeWorkflow() {
  const { data } = await axios.post(url('/api/workflow/close'))
  return data
}

/**
 * The working dir changed: the server opens its study workflow in place of another's. A
 * workflow the user opened stays open with `would_close` until `action` says 'bring' (copy
 * it into the working dir and reopen it there) or 'close'.
 */
export async function followWorkingDir(workingDir, action = '') {
  const { data } = await axios.post(url('/api/workflow/working-dir'), {
    config_outputs_dir: workingDir,
    action,
  })
  return data
}

/**
 * One tab of the workflow -- a step id, or 'target' -- as a study: the same response a
 * dropped .omex gives, plus `workflow_view` (fixed values, own results, what it waits for).
 */
/** Load one tab of the workflow; an external Python model is kept in `workingDir`. */
export async function openWorkflowView(view, workingDir = '', { inputs = true, inputsFrom = '', module = null } = {}) {
  const { data } = await axios.post(url('/api/workflow/view'), {
    view,
    config_outputs_dir: workingDir,
    // false: the model only, without the step's obs_data and params_for_id
    ...(inputs ? {} : { inputs: false }),
    // a step run on the target: the target's model with this step's obs_data and params_for_id
    ...(inputsFrom ? { inputs_from: inputsFrom } : {}),
    // a library module no step uses yet: its model alone, as a new step on it runs it (#649)
    ...(module ? { module } : {}),
  })
  return data
}

/**
 * Where an editor's Save writes the open study's input.
 *
 * @param {string} modelId - The study's model.
 * @param {string} role - 'obs_data' or 'params_for_id'.
 * @returns {Promise<{step: string|null, path: string, mode: 'overwrite'|'new'|'version'}>} The
 *   workflow step's file it writes; `step` null when the study is not a step's tab.
 */
export async function getStepInputSave(modelId, role) {
  const { data } = await axios.get(url('/api/workflow/step_input/save'), {
    params: { model_id: modelId, role },
  })
  return data
}

/** The model a workflow step was last loaded as, `{model_id}` (null when none is). */
export async function getWorkflowStepModel(stepId) {
  const { data } = await axios.get(url('/api/workflow/step/model'), { params: { step_id: stepId } })
  return data
}

/** A workflow step's obs_data or params_for_id as the workflow names it: {path, content}. */
export async function getWorkflowStepInput(stepId, role) {
  const { data } = await axios.get(url('/api/workflow/step_input'), {
    params: { step_id: stepId, role },
  })
  return data
}

/** The variables a workflow step's obs_data can name, whichever tab is open. */
export async function getWorkflowStepVariables(stepId) {
  const { data } = await axios.get(url('/api/workflow/step_variables'), {
    params: { step_id: stepId },
  })
  return data
}

/**
 * Write a workflow step's obs_data (an object) or params_for_id (JSON, or CSV text the
 * server converts to JSON); a step naming
 * none is given a file. Returns {path, workflow}: the workflow described again.
 */
export async function saveWorkflowStepInput(stepId, role, content) {
  const { data } = await axios.post(url('/api/workflow/step_input'), {
    step_id: stepId,
    role,
    content: typeof content === 'string' ? content : JSON.stringify(content, null, 2),
  })
  return data
}

/**
 * Run the open workflow: all of it, `fromStep` and every step after it, `only` that step,
 * or `toStep` and every step it takes from (at most one of the three).
 */
export async function runWorkflow({
  fromStep = '',
  only = '',
  toStep = '',
  // Run what's left: the steps not run, or whose inputs changed since
  staleOnly = false,
  // null: the top bar's Cores (the server's num_cores)
  numCores = null,
  writeCalibrated = false,
} = {}) {
  const { data } = await axios.post(url('/api/workflow/run'), {
    stale_only: staleOnly,
    from_step: fromStep,
    only,
    to_step: toStep,
    ...(numCores != null ? { num_cores: numCores } : {}),
    write_calibrated: writeCalibrated,
  })
  return data
}

export async function getWorkflowStatus(jobId, offset = 0) {
  const { data } = await axios.get(
    url(`/api/workflow/${encodeURIComponent(jobId)}/status?offset=${offset}`),
  )
  return data
}

/**
 * The open workflow as a COMBINE archive that reruns it: the target model, the workflow
 * packed by CA (every step's files and the modules it uses, no results) and a study
 * manifest naming it. Returns `{filename, download_url, member_count}`, for a link.
 */
/** Download URL of the open workflow as a .omex that reruns it: a plain link, so one
 * click saves it in the browser and the desktop app (#340). */
export function workflowExportUrl(workingDir = '') {
  return url(`/api/workflow/export.omex?output_dir=${encodeURIComponent(workingDir)}`)
}

export async function cancelWorkflow(jobId) {
  const { data } = await axios.post(url(`/api/workflow/${encodeURIComponent(jobId)}/cancel`))
  return data
}

// --- Variable mapping: the LaTeX symbol of every variable (libcuflynx.reporting) ---

/** Every variable of the model with its symbol, the file it is kept in, and its problems. */
export async function getVariableMapping(modelId, workingDir = '') {
  const { data } = await axios.get(
    url(`/api/models/${encodeURIComponent(modelId)}/variable_mapping`),
    { params: workingDir ? { working_dir: workingDir } : {} },
  )
  return data
}

/** Save edited symbols ([{variable_name, latex}]); the server writes the file through CA. */
export async function saveVariableMapping(modelId, rows, workingDir = '') {
  const { data } = await axios.put(
    url(`/api/models/${encodeURIComponent(modelId)}/variable_mapping`),
    { rows, working_dir: workingDir },
  )
  return data
}
