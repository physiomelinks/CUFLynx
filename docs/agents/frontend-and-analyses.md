# Key files, analysis backends and calibration workflows

Agent reference, linked from `CLAUDE.md`. Read the section you need.

## Key files

- `apps/web/src/App.vue` — main UI (left tabs: Parameters and the Step tab, whose menu picks Surrogate · Identifiability · Sensitivity · Calibration · UQ; `leftTab` is the panel shown; center: Output plots · Progress · Analysis)
- `apps/web/src/components/TourOverlay.vue` + `lib/tourSteps.js` — the **Tutorial**
  button's guided tour. **Every anchor is a `data-testid`** and nothing else:
  renaming one breaks a tour step silently in the app, which is why
  `tourSteps.test.js` reads every `.vue` under `src/` and fails when a referenced
  testid no longer appears anywhere. The overlay *observes* — it has no way to
  mutate app state, so "wait for the user to act" is structural rather than a
  convention. Steps whose anchor is absent or zero-sized are skipped, which is
  also how inactive `v-show` panes are handled with no tab bookkeeping.
- **The run window comes from the obs_data's `protocol_info` and from nowhere
  else.** There are no `t₁`/`pre` controls and no Run button: `simTime`/`preTime`
  in `App.vue` are `computed` over `useObsData`'s `protocolSimTime`/`protocolPreTime`,
  runs fire on the debounced parameter watcher, and `canRun` blocks everything
  when no protocol is loaded. Two owners for one window is what let a calibration
  and the live cost score the same parameters differently; don't reintroduce a
  second source.
- `apps/api/main.py` — FastAPI app: `/api/*` routes + serves the built frontend
- `apps/api/engine.py` — live simulation; delegates to `sim_worker.py` /
  `sim_worker_runner.py` when an interpreter is chosen (#167), else runs in-process
- `scripts/install.py`, `scripts/run.py` — cross-platform setup + single-server launcher
- `apps/api/myokit_import.py` — `.mmt` → CellML at upload (model section only);
  `apps/api/mmt_protocol.py` + `scripts/mmt_to_obs_data.py` — the other half: the
  `[[protocol]]` section → obs_data `protocol_info`, since the protocol belongs in
  obs_data rather than in the CellML. `/api/models/upload` returns it as
  `protocol_obs_data`; `FileImport.vue` adopts it only when the user has no
  obs_data of their own, so a hand-written one is never replaced by a derived one
- **Trace plots** (`lib/plot.js` block "slide-35 trace plots", `PlotPanel.vue`,
  `App.vue` `plotGroups`): each experiment's trace cell carries a collapsible
  controlled strip (one small chart per changing input), grey phase shading from
  the sub-experiment windows (labels from `protocol_info.subexperiment_labels`,
  else the varying inputs), ±1 std bands, and legend/heading sources from
  `data_reference`. The same rules live in CA's
  `libcuflynx/param_id/trace_plot_rules.py` for its static plots: change both together
- `scripts/package.py` — build the desktop app, a folder per OS (see below)
- `apps/desktop/app.py` — pywebview shell; `packaging/cuflynx.spec` — PyInstaller spec
- `README.md` — user-facing quick start

**Analysis backends** (one API module + runner each, plus a Vue panel):

- `apps/api/sensitivity.py` / `sensitivity_runner.py` — global **Sobol** sensitivity; `local_sensitivity.py` — local sensitivity (`d ln Y/d ln P` about a nominal point: current values / reused calibration best fit / bounds centre; optional "run calibration first"). UI: `SensitivityPanel.vue`; results render in `AnalysisPanel.vue` (S1/ST/local heatmaps).

  **Every gradient source is computed by CA**, through the one backend-agnostic accessor `ParamID.get_observable_sensitivities(param_vals, gradient_method, fd_rel_step)` — FD (`fd_backend`), AD (`casadi_backend`) and FSA (`fsa_backend`) alike, so the runner builds the param-id engine for all three. CUFLynx reimplemented the FD loop and the CasADi jacobian until #210's follow-up; that is why it had to mirror CA's flatten/fold contract for grouped and modifier rows, and why CA #390 tightening that contract broke the AD path. **Do not reimplement a gradient here.** What `local_sensitivity.py` legitimately owns is only what CA does not answer: the nominal point, the *signed* relative coefficient (CA's is unsigned and 0.0 on a degenerate denominator), the `var^{e,s} [op]` labels shared with the Sobol heatmap, and the `CVODES`/`AUTO` alias resolution. Two traps: read the nominal features **before** the sensitivities (CA's CasADi arm leaves the helper in AD mode, so a later numeric evaluation returns an `SX`), and pass `rel_step` explicitly as `fd_rel_step` (CUFLynx defaults to 1e-2, CA to 1e-3 — up to 48% apart).
- `apps/api/calibration.py` / `calibration_runner.py` — GA parameter identification; `CalibrationPanel.vue` (also emits live settings reused by local-sensitivity "run calibration first").
- `apps/api/uq.py` / `uq_runner.py` — uncertainty quantification; `UQPanel.vue`.
- **Identifiability tab** (`IAPanel.vue`, before Sensitivity) — two halves, both built from CA's descriptors (`GET /api/identifiability/defaults`). **Parameter reduction** (`ANALYSIS_OPTIONS['param_reduction']`) runs through `sensitivity_runner.py` in its own manager slot (`sensitivity.param_reduction`): after a Sobol run (`do_param_reduction`) or alone over an existing one (`reduce_only`, nothing simulated). Each option carries the `methods` that read it, from CA's `REDUCTIONS` registry, because CA refuses another method's option set to anything but its default. The report is CA's `param_reduction.json`, read by `ca_run_history.param_reduction` and found under the Sobol run (`find_param_reduction`), never located by a second copy of CA's default; "Calibrate these" adopts its `reduced_params_for_id.json` through `_save_params_file`. **Identifiability analysis** is the UQ runner's `laplace` method with `ia_options`; a profile-likelihood run reports CA's profiles (`ca_run_history.profile_likelihood`) instead of a posterior.
- `apps/api/rom.py` / `rom_runner.py` — **reduced-order models (ROMs)**, the Surrogate tab's second section
  (`RomSection.vue`, under the Emulator one). A ROM is described by a *rom setup* file (libcuflynx
  `rom_setup.schema.json`) and built by libcuflynx's `cuflynx-rom setup` (`libcuflynx.rom.setup_cli`): the runner
  calls its `main(argv)` and CUFLynx keeps no ROM logic. Quick calls (`probe`, `generators`, `check`, `describe`)
  run the runner to completion (`rom.call`); `runs` and `fit` are jobs in their own slot. Results stay in
  libcuflynx's layout under the output folder (`runs/`, `fits/`, `results.json`, read back by `rom.read_results`).
  **`libcuflynx.rom` is not in the public release yet**: on a public libcuflynx `/api/rom/availability` answers
  unavailable with the reason, and the section shows only that. Using ROMs means pointing Settings (CA dir or
  interpreter) at a libcuflynx that has them. The runner imports `libcuflynx.rom.setup_cli` by its namespaced name
  (`ca_imports.NAMESPACE`), not through `ca_import`: `rom` has no flat spelling, so it is not one of `CA_PACKAGES`.
- `apps/api/emulator.py` / `emulator_runner.py` — trains a **surrogate** of the
  model's scalar observable features with CA's `EmulatorTrainer` (CA #333);
  `EmulatorPanel.vue`, the Emulator section of the **Surrogate** tab (between
  Parameters and Sensitivity; reduced-order models are its second section, below). Two independent
  controls, because emulation has two steps: **Train** fits one against the
  solver, and the **use** tick box (`useEmulator` store) makes sensitivity,
  calibration and UQ evaluate it instead. `solver:` keeps meaning the truth
  solver throughout, so an emulator run stays comparable with what it approximates.

  **The bundle outlives the session**, so nothing about it is remembered in
  memory: `ca_run_history.emulator_dir()` derives the location from the working
  dir by CA's own rule (`<working dir>/emulators/<prefix>_<obs_prefix>`) on
  *both* sides, and `emulator_metadata()` reads CA's `emulator_metadata.json`.
  One consequence worth keeping: an emulator trained by CA's own script into the
  same working dir is usable from the GUI, and nothing has to be re-pointed.

  `emulator_config.engine_kwargs()` is the one place "use the emulator" becomes
  CA engine kwargs; **all three** analysis runners call it (sensitivity twice
  more, for its local arm and its calibrate-first engine) so a study cannot be
  calibrated on the surrogate and analysed on the solver without saying so. It
  returns `{}` rather than `use_emulator=False` when off, because a CA that
  predates emulators does not accept the keyword at all.

  The panel form is built from CA's `ANALYSIS_OPTIONS['emulation']` — the only
  mode carrying a `use_flag` as well as an `enable_flag`, now passed through
  `solver_options._introspect_analysis_options`. `models` is a *runtime* registry
  (`solver_options.emulator_models()` → CA's `emulator_model_names()`), so it is
  a menu when the backend could read it and free text when it could not; an empty
  menu would read as "there are none".

  **Live comparison on the Parameters tab.** The sliders keep running the real
  solver; with the tick box on, the emulator's prediction of each scalar feature
  is drawn as a *third* reference line (dotted) beside the measurement (dashed)
  and the model's own feature (solid), in that feature's colour — so dragging a
  parameter shows where the surrogate stops agreeing with the model. That
  prediction is a **fifth sim-worker verb** (`emulator_predict`), not a fifth
  process: it answers during a drag, which is the live tier, and loading the
  bundle needs the autoemulate/torch CUFLynx does not bundle — so it has to run
  in the interpreter chosen in Settings. With no worker configured it says so
  rather than failing inside a joblib unpickle. `plot.js` matches predictions to
  data_items **by CA's feature label**, including the `[exp e, sub s]` form CA
  uses when a label repeats, never by position.

**Calibration workflows** (`apps/api/workflow_manager.py` + `workflow_runner.py`,
`WorkflowPanel.vue` / `WorkflowBar.vue` / `stores/useWorkflow.js`). A workflow
file orders calibrations -- each step a model (a module array or a library module), an
obs_data and a params_for_id -- merged into a target model, and **all of it is CA's**
(`libcuflynx.calibration_workflow`, CA #555): the format and its checks, finding library
modules (also in the **module libraries** set in Settings, `module_library_dirs`,
persisted), how a step's names map into the target, the run, and the run directory --
which holds the workflow it ran, so reopening that directory reopens the workflow.
CUFLynx keeps which workflow is open, runs `workflow_runner.py` like the other
runners (one job; refused while a calibration runs, and vice versa), and loads each
tab through CA's `workflow_model` -> `import_omex_bytes`, so a step tab is an
ordinary study. The workflow is the level **above** a step (`workflowLevel` in `App.vue`,
#467): `'chart'` gives the centre column to the chart (no plots tabs); double-clicking a box
(or a `WorkflowMiniMap.vue` dot) goes into the step (`'step'`: `WorkflowBar`'s breadcrumb +
Details, the mini map, and its Output plots / Progress / Analysis, whose tabs stay inside the
step); `null` is the plain study. In the column (`workflowOpen`) the left Step tab (named Step when none is selected) has no
menu: it is the kind of the step selected (`stepTab`: the box clicked, `onPickWorkflowStep`,
else the step or draft a panel Run makes), and with none it says to select one. A click on a
box of a kind a panel makes, opening a step (`onOpenWorkflowStep`) and the details' "Change its
settings" (`onSelectWorkflowStep`) all load it once and mark it "Editing" with its panel filled
with its settings (`editWorkflowStep`). That panel's Run is then a
split button (`RunSplitButton.vue`, `panelStepProps`): "Run only <step>" and the Workflow
view's runs, each writing the panel's settings to the step first (`writeStepSettings`, a
configure_only start) and then running the workflow (`runOpenStep`); the Workflow view's
own Run also writes them first when they changed since the panel was filled
(`onRunWorkflow`), and a refused write runs nothing. **Settings changed and not run** (#833)
are kept in the page only, per workflow and box (`lib/keptSettings.js`, App.vue
`keptSettings`): `leaveBox` before another box opens, `fillBox` puts them back over the step's
file, `writeKept` writes those of every step a workflow run covers (`coveredSteps`) with
`workflow_target.settings_only`, so the step keeps its own files and start point, on the model
`GET /api/workflow/step/model` names; they are written one by one, so a refusal names those
already written. `fillHold` stops a fill being read as the user's change.
The chart's "unsaved" is drawn beside the box, not in it: a box zoomed out shows only its name.
A step that has run is
held from the live run (`liveHold` in `scheduleRun`) until a value changes or the Output
plots' Simulate is pressed, which shows its saved results meanwhile. A workflow loaded does
not open the column by itself: a tab's run makes and reloads the study workflow, and someone
working from the tabs (how CUFLynx is taught) is never taken to it. The column goes to
`'chart'` when asked (the bar's entry, opening a workflow or its run directory, a study that
carries one), and only the bar's Exit workflows (`wf.close()`) leaves. With a workflow loaded
behind the plain study, the bar's way in reads "View workflow".
The way in and out is one button at the bar's right end, one fixed width, two labels:
"Workflows" on the plain study (to the chart's open/new controls) and "Exit workflows" in the
workflows (leaves, closing a loaded workflow). That is on purpose: kept apart from the
breadcrumb, steady from state to state, and quiet for users not using workflows; the next-run
chip and the breadcrumb show only in the workflows. **A step's failure is kept on the step** (#465): the job keeps every
`step_failed` as `step_errors`, puts a failure before any step started on the step about to
run (`only` / `from_step` / first queued), cancels queued steps on cancel, and counts CA's
`simulation failed` lines per step as `step_warnings`. CA's `workflow_status` knows only done
and not run, so the last run's failed/cancelled steps, errors and warnings are saved in the run
directory as `cuflynx_step_status.json` (`STEP_STATUS_FILE`; a step that later finishes drops
its entry, and the file goes when empty) and merged into `describe()`'s status rows
(`status`, `error`, `warning`), which the chart's boxes read; drop it once CA records failures.
Not yet: a failed run started from a panel (study workflow) is not marked on its step.
A step's `kind` (calibration, sensitivity, reduction, emulation,
identifiability; CA #585) is shown in the step list with what it takes from where; a
reduction has no model, so no tab. Neither has a `figure` step (CA #705): its arrows are its
inputs (`input:<parameter>`, `figureInputs`), describe's status lists the files a done one drew
(`ca_run_history.step_figures`, rebased onto the run dir), `/api/workflow/figure` serves only
those, and Analysis shows them (`lib/workflowFigures.js`). A **Draw figures** action box makes one (`WorkflowFigureForm.vue`, `workflow_layout.figure_functions` / `make_figure`, `POST /api/workflow/figure_step`): a function of libcuflynx's standard figures (copied beside the workflow by its `write_standard_figures` when first named) or of a script under `figures/`, and per parameter a step and one of CA's `INPUT_KINDS` that step's kind gives; CA declares no kind per parameter, so the form only guesses one named like the parameter (or a one-input function), and the user picks the rest. `make_figure` runs CA's `check_script` too, which `parse_workflow` does not. A **Fit calibrations together** action box (`WorkflowSharedFitMakeForm.vue`, `workflow_layout.make_shared_fit`, `POST /api/workflow/shared_fit/make`) turns the calibrations drawn into it into the parts of one `shared_fit` step, in their place; its `parts` arrows live only in the layout, and it refuses, with every reason, when a calibration cannot be a part or a step that reads one cannot read a shared fit. A `simulate` step is shown like a sweep. A stage or outputs column of the chart holding two boxes or more folds into one summary box (its header's chevron; arrows to its boxes end on that box; a column left with one box unfolds); the folds are a viewing preference, kept only in the browser (`localStorage` `cuflynx-workflow-folds:<workflow path>`, a stage by the layout's raw column, an outputs column as `out:<n>` after the target), never in the layout file. An existing figure, simulate or sweep step is edited with the same form (`WorkflowView`'s `editStep(id)`: the right-click menu's Edit settings or the step window's Change its settings): the routes take `step_id` instead of `draft` (exactly one) and `make_figure` / `make_sweep` rewrite that step in place, same id and place, keys the form does not write kept, checked by CA as a new one is. The chart's boxes of where values come from cover every value of the target, each in one box by the origin its parameters file records, from CA's plan (`target_values`, `workflow_edges.parameter_origins`): a value a step calibrates stays in its origin's box, marked "calibrated in <step>", and one with none (or inherited) that a step calibrates is "to be calibrated"; a libcuflynx without `target_values` gives the provenance graph's boxes. A step box says, in chips across its top edge (outside the box, which clips its text), when a later step replaces a value it gives (`↻ n replaced later`, the plan step's `overwritten_by`) and when it and a step on one serial path run with different values of a parameter (`≠ n value(s) differ`, the plan's `value_differences`; CA's warning shows as a problem too), each parameter in the badge's tooltip (`lib/workflowOverwrites.js`); a libcuflynx without them shows neither. **Export .omex** (`/api/workflow/export`) puts the
target model and the workflow as CA's `pack_workflow` packs it under `workflow/` in an
archive (no results), and a study sent from a workflow tab carries the pack too; an
imported archive's `workflow/` is unpacked whole into the uploads dir and offered, so
its relative paths resolve and it reruns from the archive alone. A calibration step's dialog
(`WorkflowStepDetail`) shows the Calibration panel's form (`CalibrationSettingsForm`, which the
panel uses too) and saves it with `POST /api/workflow/step/settings {step_id, settings}`: the
panel's settings made into the step's as a panel run makes them (`_calibration_step_extra`),
set over the step's own (`study_workflow.set_step_settings`, CA-checked), nothing run; 404 for
an unknown step, 422 with CA's reason. Two traps found
building it:

- **No app module may share a flat name with a CA module.** `ca_from` resolves
  `libcuflynx.<name>` *and* `<name>`, and an app module already in `sys.modules`
  wins -- the manager was first called `calibration_workflow.py` and was handed back
  as CA's. A new CA top-level package also has to join `CA_PACKAGES` (and its two
  mirrors, pinned by `test_ca_import_parity.py`) or its namespaced spelling is never tried.
- **Give a runner an explicit `cwd`.** Myokit `chdir`s the whole server into a
  temporary build directory while it compiles a live simulation, then deletes it; a
  runner spawned in that window starts in a directory that no longer exists and dies
  at its first compile with `[Errno 2] No such file or directory`. The workflow
  runner runs in its run directory. (The other managers still inherit the server's.)
