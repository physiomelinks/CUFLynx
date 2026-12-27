# The working dir, the study workflow and CA's outputs

Agent reference, linked from `CLAUDE.md`. Read the section you need.

**LaTeX symbols** (`apps/api/symbol_mapping.py`, `EditVariableMappingDialog.vue`, opened
from the Variables panel). A study's `<prefix>_variable_mapping.csv` -- the symbol of every
variable, which CA's `cuflynx-methods-latex` typesets the methods with -- is entirely CA's
(`libcuflynx.reporting.variable_mapping`, CA #547): rows, default rule, keeping edits.
CUFLynx only picks where the file lives: beside the target's parameters file for a
workflow's target tab (CA's `workflow_mapping_path`, where the methods writer looks), else
the version stored last in `<working dir>/inputs/variable_mapping/<stamp>/` (a save stores a new
one; top level in an older folder), else the uploads directory. `reporting` is a CA
package in `CA_PACKAGES` (and its two mirrors).

**The working dir** (`apps/api/working_dir.py`, user docs `tutorials/docs/working_dir.md`)
is the one folder a study lives in, inputs and outputs, so it can be zipped and opened
elsewhere. The old name, "Outputs directory", survives only in the aliases below. Rules:

- **Every input version lives in `<W>/inputs/<kind>/<yyyy-mm-dd_HHMMSS>/<file>`**, the
  layout libcuflynx writes (Finbar, 2026-10-31). **Write only through `working_dir.store`**
  (libcuflynx's `cuflynx_study.store_input`, reached with `ca_from`; a CA without it raises
  `WorkingDirUnavailable`, a 422 naming CA #619): a new content gets a new dated folder, the
  same content reuses its folder (content hash), `inputs/index.json` lists every version, and
  nothing is ever rewritten in place. So no file under a plain name can look current by
  mistake. Kinds: `model`, `obs_data` (also `uq_obs_data.json`), `params_for_id`,
  `user_inputs`, `funcs`, `variable_mapping`, `obs_extraction`, `workflows/<wf>`,
  `generated_models/<prefix>`. A working dir keeping one copy per input (#676, libcuflynx
  `keep_one_copy`, `"copies": "one"` in `inputs/index.json`, set by
  `POST /api/working-dir/one-copy`) is the exception, for git to keep the history: an input
  inside it is used where it is, one outside it has one folder `inputs/<kind>/<name>/`
  overwritten in place. Still write only through `working_dir.store` and read through
  `latest`. Something written by a converter or CA first (a conversion,
  PhLynx state, an unpacked workflow, the variable mapping) is written into a scratch folder
  and that folder or file stored.
- **A workflow step's tab uses the step's own files** (`_ModelRecord.step_files`,
  `main._open_on_step_files`): an editor's save (`for_step`) goes through
  `workflow.write_step_input`, and `_bind_working_dir` stores neither those files nor the
  model CA generated (`generated_model`; `_keep_generated_model` stores it for a run outside
  the workflow). An upload without `for_step` is a file of the study's, never the step's. A
  step shown a copy (vessel renamed `mod`, or protocol factors resolved) is written back
  through `step_inputs.to_step`. `SaveHint.vue` says in the editor which file a save writes
  (`GET /api/workflow/step_input/save`). A file picked for a step in its inspector opens the
  step's tab again (`open_in`), and a rename carries to its tabs (`_rename_open_step`).
- **Reopening opens the input saved or run last** (`load_outputs._saved_last`): of the shown
  step's own obs_data / params_for_id and the study's newest in `inputs/`. A run counts from
  when it was asked for, only for a step it ran that finished. CA's `started` comes seconds
  later and CA has no field for it, so **CUFLynx writes `<workflow run dir>/cuflynx_run_requests.json`**
  (`run_requests`): `{step: {"asked", "started"}}`, written atomically on each
  `step_finished` (`WorkflowManager._apply_event`; a tab or panel run replays its events in
  `record_study_step`, asked at the job's `started_at`). It holds no results and nothing of
  CA's (#210 allows it); its `asked` counts only while its `started` is the step result's, and
  a missing, corrupt or unwritable file falls back to `started`. It travels with the working
  dir, so a moved or zipped one keeps it. Never write into `step_result.json`.
  **Only a save counts**: `inputs/index.json`'s `stored` is when a version was saved, so CUFLynx
  keeping what a study already holds (a reopen's import, `_bind_working_dir` on a run or reopen)
  stores with `working_dir.store(..., saved=False)`, which hands back a content already stored
  without stamping it. A stored copy with the step's file's bytes opens the step's file, no note.
- **Load finds the model by its prefix** (`load_outputs._study`): the open model's, the
  manifest's or the calibrated model's, else the study workflow step's. A folder with no run at
  all (no run dir, step, result or `generated_models/`) whose working dir stores models of one
  name opens that model, also over another open one (`_with_stored_model`,
  `working_dir.stored_models`); a folder with results never opens a model stored beside them.
  When no model opens, `study.no_model` gives the reason the Load message shows (#742).
- **Which version is current** is the record's (`working_model`, `obs_path`, `params_path`,
  the paths a run is given and the manifest records), or for a file kept per working dir
  (funcs, `user_model.py`, the variable mapping) `working_dir.latest` (libcuflynx's
  `latest_input`: the version stored last; storing an earlier content again makes it the
  latest). `main._bind_working_dir(record, W)` stores a model record's inputs: every upload
  naming a working dir and every run calls it. `_write_study_file` writes the session copy
  and stores it once `record.working_dir` is set. The uploads dir (`UPLOAD_DIR`, pruned after
  7 days) stays the session's scratch copy, never what a study depends on. Readers never
  glob `inputs/<kind>/`: `load_outputs` and `study_manifest._resolve` ask `latest`.
- **A run needs a working dir.** `_require_working_dir` 422s with
  `working_dir.REQUIRED_MESSAGE`; there is no temp `calib_*`/`sa_*`/`uq_*`/`emu_*`
  fallback any more, and the frontend refuses before sending (`lib/workingDir.js`).
- **Outputs:** case dirs at the top (CA), sensitivity in `<W>/sensitivity/`
  (`sa_output_dir` in the runner config; the param-id side stays at the top so the
  manifest does), saved parameter sets in `<W>/saved_params/`.
- **Older folders stay readable where their files are**: `working_dir.readable()` is the
  latest stored version, else `user_funcs/`, `generated_models/` or the top level, and
  readers (`load_outputs`, `/api/runs`) look in both places. A save stores a version in
  `inputs/` and leaves the old file as it was.
- **Wire names:** `working_dir` and `/api/working-dir/*`. `wire_aliases.WorkingDirAliases`
  (ASGI middleware) copies `working_dir` onto `output_dir` / `outputs_dir` /
  `config_outputs_dir` in queries and JSON bodies at any depth, and rewrites
  `/api/outputs/*` to `/api/working-dir/*`, so the routes still declare the old field
  names. The old names are accepted for one release; when they go, rename the fields and
  drop the middleware. CA's own `param_id_output_dir` keeps its name. The browser
  setting is `cuflynx-working-dir`, migrated once from `cuflynx-outputs-dir`.

**Every analysis run is a step of the study workflow** (`apps/api/study_workflow.py`).
A working dir has one growing CA calibration workflow,
`<W>/workflow/study/calibration_workflow.json`, written with CA's `WorkflowBuilder`; its run
directory is `<W>/workflow/study/output/` (`study_workflow.run_dir`, which still reads CA's
`workflow_output/study/` there and an older working dir's `<W>/workflows/study/`). Each calibration, sensitivity (Sobol or local) and
UQ (MCMC or Laplace) run from a panel adds a step (`calibration-2`, `sobol-1`, ...) and
the panel's own manager runs it alone through `workflow_runner.py` (`only=`, or
`from_step=` when the run also added the step it starts from). Results are read from the
step dir (`<step>/param_id`, `<step>/sensitivity`, `<step>/uq`, `step_result.json`), so
the panels, progress polls and status shapes are unchanged. Values nobody fitted (the
sliders, a bounds midpoint, a stopped calibration's best-so-far) are a `set` step with
its reason, taken by `start_from` / `result_from`; a finished calibration is named
directly. Rules: the target is the loaded model (`cellml_model`, or `external_model` for
a `.py`), and every step names it; another model in the same working dir starts
`study-2` and keeps the old file as `calibration_workflow_study.json`. One step of the
study workflow runs at a time (409 otherwise). The direct runners stay for what has no
workflow form, decided in `study_workflow.direct_reason` and said in the run log: a
generated Python model type, held-out data (the direct calibration validates it), a
point for a params_for_id with a modifier, an external model run with a step's values
file, and emulator training (its bundle must stay under `emulators/` for the emulator
lookup). A libcuflynx without `cellml_model` / the `uq` kind / `start_from` keeps every
run direct (said once). `CUFLYNX_STUDY_WORKFLOW=0` does the same, and the test suite
sets it: route tests that want the workflow take the `study_workflow_on` fixture.
What the panels read from a step, all through `ca_run_history`: a local-SA step's
**signed** `local_sensitivity_signed.csv` (`step_local_sensitivity`; its rows carry the
Sobol indices' labels, `<item> (Exp<e>, Sub<s>)`, so the two heatmaps share axes, while a
direct local run labels them `var^{e,s} [op]`); a uq step's posterior predictive check
(`<step>/posterior_predictive`, `step_predictive_dir`, band by
`posterior_predictive_band`). A study run passes `write_calibrated` whenever it leaves
the workflow complete (CA refuses it otherwise), so the CellML target gets its
`<stem>_calibrated_parameters.json` and calibrated CellML. **Reopening** a working dir
(`load_outputs._with_study_steps`) fills each panel from the latest done step of its kind
(`study_steps` names them), unless a direct run's result files are newer than the step. A reopened local result carries `may_be_wrong` (#747,
`load_outputs.step_local_may_be_wrong` / `direct_local_may_be_wrong`) when it predates the fix
of #741 and a row is outside experiment 0's first sub-experiment, or it may be AD (CA #970:
the step's settings or the manifest entry name no other method); the panel shows a note above the
heatmap. A direct local run records `cuflynx_version`, `libcuflynx_version` and
`gradient_method` in its study-manifest `sensitivity` entry (libcuflynx's `update_study`,
called by `sensitivity_runner._record_local_run`) for that.

**Only circulatory_autogen writes results to the user's working dir** (#210). A run
leaves CA's own files there and nothing else — no CUFLynx-authored results
format, and no plumbing:

- `apps/api/ca_run_history.py` is **the one place that knows CA's output
  formats**. Managers and the exported plotting script both read through it:
  `best_param_vals.npy` / `best_cost.npy` / `param_names.csv` /
  `param_modifiers.json` (resolved baselines + affine chain-rule weights) /
  `percent_error_vec.npy` + `error_vec_names.npy` (CA#341 — the vectors
  self-identify, so labels are never guessed from obs_data) /
  `all_outputs_n<N>_Sobol_indices.csv` / `local_sensitivity_{relative,absolute}.csv`,
  plus CA's `param_id.run_history` reader (`read_run_history` / `clear_run_history`
  / `find_run_dir`, CA#392). A run directory produced by **CA's own scripts** is
  therefore just as readable as one produced through the GUI.
  The **live Progress payload** comes from `progress_history()` here, not from
  hand-written parsing in `calibration.py` (which used to hold ~260 lines of it).
  Three things it owns and CA does not: it takes CA's **`param_history_norm`**,
  never its denormalised `param_history` (the plot pins its y-axis to [0,1],
  titles it "normalised value" and denormalises in the tooltip — and CA writes
  `param_bounds.json` on every real run, so the wrong key is populated in
  production and `None` in most fixtures: wrong in the app, green in CI); it
  filters torn trailing rows (CA guards against *unparseable* rows, not short
  ones, and a run is polled while it is being written); and it clears **every**
  case subdirectory, because CA's clearer locates one run dir and an outputs
  directory reused across methods accumulates several.
- The runners' `<stage>_config.json` payloads go to a **temp dir** — they are
  `argv[1]` and nothing reads them back. `write_run_config` / `clear_run_config`
  in `calibration.py`, shared by all three managers.
- What no file holds — which method ran, the point a local SA was linearised
  about — travels on the stdout the manager already reads, via a `__*_META__`
  marker line. Keep those lines **small**: under `mpiexec` every rank shares that
  pipe and a line over `PIPE_BUF` can interleave.
- Where CA persists nothing usable, the run persists the **result**, in CA's own
  idiom, never a summary of it: forward-simulation traces as
  `all_outputs_exp_<i>.npz` (the shape CA writes for a best fit, so one reader
  covers both), UQ posteriors as `uq_posterior_samples.npy` (binned on read —
  CA's burn-in rule needs a live param-id object, so reading its raw
  `mcmc_chain.npy` would report a different posterior from the one the run did).
- **Held-out data** (CA #535): a `prediction_item` carrying `value` (+ `data_type`,
  `std`, `obs_dt`) is validation data, never scored. **libcuflynx does all of the
  validation**: after a calibration the runner calls its `save_prediction_data`,
  which scores the items (`param_id.validation`) and writes
  `validation_results.json`; the managers only read that file. CUFLynx keeps no
  copy of the scoring or of its rules -- a libcuflynx without `param_id.validation`
  gives no validation, and the Analysis tab shows a one-line note instead (from
  `/api/config` `held_out_validation_supported`). The status/load-outputs
  `validation` is None -- never empty -- without it.
- **Prediction items as features** ("Include prediction items" in the Sensitivity
  (Sobol and local) and Emulator forms): passed through as
  `sa_options.include_prediction_items` / `emulator_settings.include_prediction_items`;
  libcuflynx then also uses the prediction_items that have an `operation` (labelled
  by `data_item_name`) and skips the rest with a warning. CUFLynx does no feature
  logic. Which outputs are prediction features is read from libcuflynx, never from
  labels: Sobol's `sobol_output_features.json` (`ca_run_history.sobol_prediction_outputs`,
  filtered to the CSV's own columns so an earlier run's file tags nothing), the
  emulator bundle's `prediction_feature_labels` (last in `feature_labels`), and for
  local SA the rows libcuflynx's `SensitivityAnalysis._prediction_feature_sensitivities`
  returns -- the call its own `run_local_sensitivity` makes, evaluated here at
  CUFLynx's nominal point (libcuflynx's local SA only linearises about the model
  defaults) and normalised like the data_item rows; the runner's meta line carries
  their names, since CUFLynx writes that CSV. The UI tags all of these "prediction".
  The option is sent (runners, exported yaml) only when on **and** supported; the
  feature detect is `obs_data.PREDICTION_FEATURES_FLAG` (`(module, constant)`),
  **the one place its name is spelled**, read by
  `obs_data.ca_supports_prediction_features()` and surfaced as
  `prediction_features_supported` on `/api/sensitivity/defaults` and
  `/api/emulator/defaults`. SA on an emulator forwards it too; libcuflynx refuses a
  bundle trained without the features, and the SA status's `error` is the runner's
  own reason (its `__SENSITIVITY_FAILED__` line), so that message reaches the panel.
  Validation items with an `operation` are scalar features (`t` = end of run,
  `model` = the feature): the table names them "x (max)" and all scalar items share
  one parity chart (model vs data ± std, y = x).
- **An older libcuflynx rejects newer prediction_item keys** -- the held-out keys
  and `operation` / `operation_kwargs` -- so every hand-over goes through
  `obs_data.for_ca` (in-process) or `obs_data.with_ca_obs_path` (runners), which
  strip each group only when this libcuflynx cannot read it. The obs_data editor
  keeps them (an operation picker per prediction row; the rest ride on `_orig`).
- Reading via `find_run_dir` can reach an **earlier** run's `<case_type>` subdir,
  which the old direct read could not. `has_results(output_dir, newer_than=…)`
  takes the job's start time so a run whose own results are missing fails
  instead of reporting someone else's numbers.
- **An MCMC run has its own directory** (CA #650): `mcmc_<prefix>_<obs>/` (CA's
  `paramID.case_dir_name` with `UQ_CASE_METHOD`) beside the calibration's
  `<method>_<prefix>_<obs>/`, holding the chain, `param_names.csv` and the
  posterior predictive check. `find_run_dir` answers the calibration's and passes
  an MCMC dir over (its `best_param_vals.npy` is a posterior median);
  `uq_run_dir` / `uq_source_dir` answer the MCMC run's, and every chain, coverage
  and predictive reader goes through them.
- **The pipeline export is CA's `write_pipeline_bundle`.** CUFLynx only turns the
  GUI's settings into the user_inputs dict (`export_pipeline.build_user_inputs`,
  emulator keys included) and writes the bundle *beside* the working dir
  (`<W>_export_<yymmdd>/`): the bundle is a working dir of its own.
- **No app module may share a name with a module in CA's `sys.path` dirs**
  (`ca_imports.ca_paths()`): the runners put those first, so the app's module is
  shadowed (`test_no_app_module_shares_a_name_with_one_on_cas_paths`).
- **The study manifest is CA's** (`apps/api/study_manifest.py`). libcuflynx
  (`utilities/cuflynx_study.py`) records every calibration, UQ, sensitivity and emulator
  run from one config in `<param_id_output_dir>/<study_name>_cuflynx_study.json`: model,
  base_model, obs_data, params_for_id, `user_funcs` ({kind: path}), `solver_info` (+dt),
  `runs` (newest first, `analyses` per dir), `sensitivity` and `emulator`, every path
  relative to the manifest's folder (libcuflynx copies inputs into `inputs/`). CUFLynx only
  reads it; bare `cuflynx_study.json` (what sympathetic_neuron's pipeline wrote) is still
  read. Relative paths resolve against the manifest's own folder; an older manifest's
  absolute paths are rebased from its recorded `study_dir` onto that folder, or found in
  `inputs/<kind>/` by name (`study_manifest._resolve`). A copy away from its study
  resolves against `study_dir` when it records one (`base_dir`). Dropping one on the app
  (`POST /api/working-dir/manifest`, `handleStudyManifest` in `FileImport.vue`) only sets
  the working dir and reloads it — one path for a dropped manifest and a picked folder.
  A dropped (or picked) **.zip** goes to `POST /api/working-dir/zip` first
  (`study_manifest.zip_study`): a `manifest.xml` at its root makes it an OMEX (an OMEX
  carries a study manifest too), else a `*_cuflynx_study.json` at its root or one folder
  down makes it a working dir, staged in `UPLOAD_DIR/working_dir_zips/` until
  `/api/working-dir/zip/extract` is told where (a 409 for a folder holding files unless
  `overwrite`). Any member with `..`, an absolute path or a symlink refuses the whole zip.
  The answer is `study_location`'s for the extracted manifest, so `handleWorkingDirZip`
  then takes the dropped-manifest path (`openStudyDirectory`); outputs the manifest flags
  outside the working dir are named by the reload's `warnings` banner.
  `pre_time`/`sim_time` in it are informational: timing comes from the obs_data protocol.
- **Declared funcs are the user's file, not ours.** `user_funcs._user_file` returns the
  manifest's `user_funcs[kind]` when declared, so runs, option lists and the editor all
  act on it; saving/deleting then goes through `_splice` (replace only that `def`'s
  lines), never `_render`, which would replace the user's docstring, imports and module
  constants with this app's header.

One analysis is deliberately **not** in that tier: `apps/api/cost_sensitivity.py`
(`POST /api/cost_sensitivity`, `CostSensitivityBar.vue`, #188) — `d ln(cost)/d ln(p)`
per parameter, shown beside the cost while the sliders are being dragged. It runs
in the **live** tier (`engine`, hence the worker interpreter) because it has to
answer in the time a drag allows, and it differences the very cost the panel shows
(`main._single_run_cost` / `_protocol_run_cost` → `obs_cost.evaluate` → CA). Central
FD, `rel_step` defaulting to CA's `1e-3` **not** local SA's `1e-2` — the two differ
by up to 48% on a rough functional, and these numbers sit next to CA's. CA's
analytic `get_gradient` is better and unused: it needs a solver-backed
`ParamID` (compile per call, casadi/aadc/FSA only), which is the subprocess
tier this is avoiding. Opt-in and off by default: 2M+1 simulations per settle.
