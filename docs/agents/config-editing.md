# GUI config editing, user funcs and solver settings

Agent reference, linked from `CLAUDE.md`. Read the section you need.

**GUI config editing** (edit CA config files in the browser → download dated copy → apply immediately):

- **obs_data.json** — `EditObsDataDialog.vue` mounts **`@physiomelinks/protocol-kit`'s `ObsDataEditor`** (the editor PhLynx mounts too) on the study's whole obs_data document (`GET /api/obs_data/document`): `protocol_info` on a timeline, `data_items`, `prediction_items`, `prediction_plots`, and every key it does not know, which it keeps. Reading, editing, checking and expanding protocol shapes (`expandShape`, which `lib/plot.js` also uses) are protocol-kit's, checked against CA by its golden vectors — fix them there, not here. Time-varying inputs are written as **`protocol_shapes`** (Myokit's `[[protocol]]` vocabulary), which CA expands into `protocol_traces` on read (CA#339). Save writes the dated copy (`versionedJsonName` in `lib/obsDataJson.js`) and waits while protocol-kit reports what CA would refuse. The vocabulary comes from `apps/api/obs_options.py` (`GET /api/obs_data/options`, read with protocol-kit's `readObsDataOptions`), which introspects CA registries — **never hardcode** operations/cost_types/data_types/plot_types. A host can give the dialog a `document`, a `save` and `preselect` parameters (lanes with no value, `withParameters`): the Workflow tab edits a step's own obs_data that way. Its variables come from `GET /api/workflow/step_variables`: the step's own model's, a selection's in the target's names (`step_variables.py`), never the open tab's. `apps/api/obs_cost.py` calls cost funcs through CA's `call_cost_func`, so the panel's cost is the call the calibration makes: `std`/`weight` only when the signature declares them, plus the data_item's `cost_kwargs`.
- **Calibrating PhLynx selections (PhLynx #492, CA #594)** — a workflow step whose model is `{"select": [...]}` calibrates instances of its module-array target. An imported archive whose workflow has any (`calibration_workflow.select_steps`) opens it straight away. CA's `UnsetParametersError` (a boundary the selection cuts, with no protocol) reaches the GUI as a 422 from `/api/workflow/view` with `detail.unset_parameters {step_id, names}`, and from a run as the runner's `unset_parameters` event; either opens the step's own obs_data (`/api/workflow/step_input`, target names, not the tab's `mod` copy) with those names preselected. A study sent to PhLynx from a workflow tab also carries the target's module array and its parameters, top level, once every step has a current result: the merged values as CA writes them (`write_calibrated_parameters_to`, nested JSON) with the send's chosen values (sliders or best fit) set over them (`workflow_manager.set_parameter_values`, matched by CA's `model_name`; a changed one becomes `set_by_hand`, an unmatched qname is the response's `workflow_values.unmatched`). The study manifest's `system` names the array and that JSON, with the packed workflow's module libraries (`sent_system`): the files the flat target.cellml was generated from, which PhLynx opens the study at, while the packed workflow keeps its own parameters so a rerun is unchanged (Q-0263, agreed with CA; CA's `generation_inputs` reads the same block). Such a manifest's `file_prefix` is the array's prefix, not the tab's stem: CA's generator reads `<file_prefix>_module_array.*` and has no key for another name. The selection integration tests regenerate each sent archive through `generation_inputs` and compare its values with the sent model. `workflow_manager.phlynx_parameters_csv` also converts the JSON to the `<prefix>_parameters.csv` PhLynx reads (`parameter_rows`: `<instance>/<variable>`, `heart/lv/E_A`, a global by its name). `tests/fixtures/phlynx_send_back_parameters.csv` is that CSV, and PhLynx's tests read it. A step's params_for_id is written as JSON; a picked CSV is converted.
- **params_for_id.json** — `EditParamsDialog.vue` + `apps/web/src/lib/paramsCsv.js`; edits ranges/selection, writes a dated JSON, can apply best-fit to sliders. **An uploaded CSV is converted to JSON on the way in** (by CA, which owns the conversion; `params_json.csv_to_file_text`) and stored as `<study>_params_for_id.json`: CA reads no other form. CUFLynx keeps no copy of the mapping (#242): the app bundles libcuflynx, and a CA chosen in Settings without the converter gets a 422 asking for the JSON form (`params_json.CSV_NEEDS_CONVERTER`), never "set the CA directory".

**User-authored funcs** (`apps/api/user_funcs.py`) come in **three** kinds, one
file and one CA config key each, all under `<working dir>/inputs/funcs/` (an older
folder's `user_funcs/` is used where it already holds them):
`operation_funcs_user.py` / `cost_funcs_user.py` (CA#303, named by an obs_data
data_item) and `modifier_funcs_user.py` (CA#383, named by a params_for_id entry).
Each file is written by libcuflynx's `utilities.user_funcs_file.write_funcs_file`
(CA #652), the layout its `WorkflowBuilder.add_operation` writes too, so a notebook's
workflow functions and the editor's are one file format; `_render` is only the
fallback for a libcuflynx without it.
Everything is driven off the `_KINDS` map — the run config, the export copy into
`resources/`, and the yaml keys all fall out of it, and the exported script
matches the external-path keys **by suffix** so a fourth kind needs no edit
there. A study is not reproducible without its funcs: CA dies on an operation or
modifier it has never heard of, which is why they travel with the bundle. A
modifier's `inputs` (`{name: qname}` / `{name: [qnames]}`) round-trips verbatim
through both the backend and the editor — dropping it silently breaks the entry
on the next run. *Not yet built:* a form for entering those input qnames, so a
modifier that takes any is still only configurable in a hand-written file.

**An archive's funcs are installed on import.** A `.py` member named
`*operation_funcs*` / `*cost_funcs*` / `*modifier_funcs*` (`omex_import.user_func_kind`
— by name, never by manifest format, since an external_python model is
`text/x-python` too) is split into its top-level `def`s and each goes through
`save_user_func` into the store under the upload's `output_dir`, exactly as if typed
into Custom funcs. Never clobbers: an identical func is `unchanged`, a *different*
one of the same name is a `conflict` (kept, warned); a def the dialog would reject is
`invalid` (warned); the study loads regardless. Only defs travel, so module-level
names the stored header does not provide are named in a warning. The response's
`user_funcs` lists each with its status, and the inbox summary lists funcs members
so the confirmation dialog can say a delivery carries code before it is accepted.
**The study manifest wins:** an archive carrying a readable study manifest
(`application/x.vnd.cuflynx-study+json`) installs only the funcs files it declares, whole
(`main._apply_archive_study`); its funcs-named members are then listed with status
`manifest` and not installed a def at a time, so nothing is installed twice.

**A study's user_inputs.yaml sets the solver** (`main._adopt_solver_settings`). A
`*user_inputs*.yaml` in an `.omex` without a study manifest (with one, the manifest's
`solver_info` is adopted instead and the yaml is not read), in a reopened run directory (when its
`cuflynx_study.json` records no `solver_info`), or picked in Settings
(`POST /api/user_inputs/upload`) has its `solver`, `solver_info` and `dt` adopted
exactly as a Settings change: env, saved settings, `engine.reset()`. Keys the solver
cannot honour (`MaximumNumberOfSteps` under `CVODE_myokit`) and solvers the format does
not offer (OpenCOR) are **dropped with a warning, never a 422** on import. Responses carry
`solver_settings: {solver, solver_info, dt, source, ignored}` (null when there was none),
and the frontend re-reads `/api/config` on every model load so Settings is never stale.
Runs get `engine.dt` server-side (`_with_engine_dt`) unless the request names a `dt` —
the analysis panels therefore send none; a literal there overrode the adopted step.
