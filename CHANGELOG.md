# Changelog

## Unreleased

- A workflow whose `target` names its module array file alone (`"target": "chain_module_array.json"`, as libcuflynx allows) opens in the Workflow view with its provenance (**How every value was set**); the view showed Internal Server Error there.
- The desktop app starts when the home folder is read-only: Myokit keeps its settings in a private temp folder of its own, removed when the app closes. The app closed at launch with a PermissionError for `~/.config/myokit`. (#774)
- A model with no derivatives that still declares a time, run with BE_batched_c (or another solver that generates code from the CellML), says that libCellML could not analyse it: give each variable named an equation or a value, or, when the only one named is a time nothing uses, switch to CVODE_myokit; it advised a smaller MaximumStep or looser tolerances, which cannot help. (#767)
- A local sensitivity run from the Sensitivity tab names in its log each cell left empty because the model gave no derivative (the parameter, the data or prediction items, and why), also when it runs as a study workflow step, as it does with a working dir set, and with FSA or AD. A step's log named none, and a direct run named only the data items' cells of an FD run. (#745)
- The server stops at once on `kill` while a live run is solving: the live runs are cancelled first. It waited for the solve to finish, which could take minutes. Closing the desktop window also stops the live run's simulation worker, which it left running. (#819)
- Send to PhLynx and Open PhLynx go to staging.phlynx.com in a build run from source or a test build, unless an address is set in Settings; a released app still goes to phlynx.com. Settings shows the address used when the field is blank. (Q-0791)
- Opening a workflow tab while a live run is solving no longer waits for the solve: the tab, and every Workflow tab clicked after it, stayed on "building its model" until the run finished. (#818)
- Opening another workflow tab drops the live runs of step tabs already left that have not started solving, so the open tab's plots no longer wait behind them. A run that is solving goes on, and so does Target's. A step tab whose run was dropped runs again when it is opened. (#818)
- **Run only** a step, and Configure, work on a workflow opened from outside the working dir: the settings go into that workflow's own file and it keeps its run directory and module libraries. A step the open outside workflow no longer has is refused, never changed in the working dir's workflow of that step. A refused change no longer leaves an empty `workflow/study-N` folder. A workflow whose folder is read-only gives a message naming its file, for Run only and Configure; it gave a server error. (#728)
- A workflow opened from outside the working dir runs into a folder of its own, `<W>/workflow/<name>-<code>/output`, keyed by its file. It ran into `<W>/workflow/<name>/output`, the run folder of the working dir's own workflow of that name, and replaced that workflow's results, and two outside workflows of one name shared a folder. Its earlier finished runs there still open when they are its own (a run stopped part-way does not: libcuflynx writes its workflow_result.json only when it finishes). A working dir or workflow file named through a symbolic link keeps its run folder. On Windows, a workflow on another drive than the working dir runs; finding its run folder failed with "Paths don't have the same drive". A new step of an outside workflow is numbered past the steps that ran in its own run folder, so it never shows a deleted step's results as its own. (#812)
- A workflow kept in a library model's `parameterisations/<set>/` folder says in the Workflow view when that set is not its result for its inputs now, and **Save this run as the model's default set** writes its complete run as the set's `<set>_parameters.json` with its calibration record. Shown only with a libcuflynx that writes the record (1.0). (T-2370)
- A reopened local sensitivity result that can be wrong says so above its heatmap and asks for the analysis to be run again: one from before the fix for data outside the first sub-experiment of experiment 0 (a workflow step with libcuflynx before 0.9.3, or a direct run with CUFLynx before 0.8.0). A result that may have used AD (CasADi) gets the note even with all its data there: before the fix CasADi gave every data item the last sub-experiment's sensitivities. A direct local run now records the CUFLynx and libcuflynx versions in the study manifest; a result from before that record counts as old. (#747)
- The solver, `dt` and solver options chosen in Settings (or for a model's tab) are never written into a workflow step: a step runs with its own and its workflow's, so a run in CUFLynx and one outside it agree; Settings drive only the live simulation. To give a step its own solver options (such as a `MaximumStep` cap), set them in its `settings` in the workflow file. Every run that changes a step keeps the step's own solver, solver options and `dt`; when the run changes the step's model type (the backend chosen in Settings) and the step's own solver does not suit the new one, that solver and its options are dropped and a notice says so. One solver can still be written into a step: when the solver a step this run adds or changes runs with comes from its workflow (its `solver_info.solver`, else its `solver`, as libcuflynx reads them, a shorthand such as `CVODE` for a cellml model read as `CVODE_myokit`) and cannot run the step's model type (a workflow naming `CVODE_myokit`, with casadi_python chosen in Settings), the step is given libcuflynx's default solver for that type (`casadi_integrator`), never Settings', in its `solver` and, when the workflow's `solver_info` names the solver, in its `solver_info` too; a notice says so, in the Workflow view and the step's tab after the Configure dialog's Save or Save and run now. A solver the step names itself is left to it. The step was refused before. A new step was given the app's solver settings, and Run only from a step's tab wrote the solver options chosen in Settings into the step. (Q-0777)
- A Sweep's form can move parameters together: each parameter can join a group (A, B, ...), and the parameters of one group take their first values in the first run, their second values in the second, and so on (circulatory_autogen's `zip`). The run count, in the form and on the workflow chart's box, counts a group once; while a group has one parameter, or parameters with different numbers of values, the form shows why instead of a count and refuses to save. A parameter row wraps in a narrow window instead of cutting off its last fields, and its name field shows the full name on hover. Editing a sweep step that has groups keeps them; Save dropped them.
- A local sensitivity run from the Sensitivity panel writes libcuflynx's two files with libcuflynx's meanings: `local_sensitivity_signed.csv` holds the signed (p / Y) dY/dp the heatmap shows, and `local_sensitivity_relative.csv` |p| dY/dp / |Y|, which has the sign of dY/dp. The relative file held the signed values. A result from an earlier CUFLynx still opens with its heatmap's signs. (#746)
- A workflow step opened as the study uses the step's own obs_data and params_for_id: saving either in its editor changes the step's file (or gives the step one of its own when other steps read it), and no copy of them, nor of the model generated for the step, is added to `inputs/`. Reopening the working dir opens, for the obs_data and the params_for_id each, the one saved or run last: the step's file, or one loaded in the study outside the step. A run counts from when it was asked for, so a study input loaded while the step prepared or ran opens, and only if it ran that step and finished, so a failed, cancelled or skipped run changes nothing. CUFLynx keeps when each run was asked for in `cuflynx_run_requests.json` in the workflow's run directory. Reopening, or a run storing inputs the working dir already holds, does not count as saving them. When only the files' times can tell, a warning names the file opened and the one not. (#695)
- **Run only** from a workflow step's own view shows the step's new result in its Analysis tab when the run finishes; the result loaded before the run stayed until the step was selected again in the Workflow view. (#789)
- Load (**Reopen the study in this directory**) on a working dir with a stored model, obs_data and params_for_id but no run opens the model, its data and its parameters, also when another model is open; nothing opened and nothing said so. With stored models of several names it opens none and the message names them; a folder holding anything beyond a stored model, obs_data and params_for_id (a run, a workflow, also one run inside `inputs/workflows/`, other files) opens only the model its results name, as before, and the message says why the stored model was not opened, also when another model is open. (#742)
- A local sensitivity run whose model fails at a stepped value of one parameter keeps every other result: that parameter's cells are empty and the run's log names the parameter and data items, and says the model did not converge or gave no finite value there. The run stopped with a TypeError. (#745)
- A workflow step whose obs_data or params_for_id is not valid JSON names the file and the step, when the step is opened or run; the error gave only the parse error's line and column. (#783)
- A Run only refused in a workflow step's view (its settings could not be written to the step) shows the reason in the step view; it was shown only in the Workflow view. (#734)
- Add from dataset has fields for each feature's sd and weight, a parameter set for a group's recordings (such as a drug), the stimulus thresholds, and the source, species and tissue written into every item.
- In Add from dataset, a recording's sweeps can be given as a range (`1-5`), a sweep named twice is extracted once, and a sweep the recording lacks is named beside the field.
- In Add from dataset, a parameter that a group's recordings do not set (`auto`, or another group's parameter) takes the model's own value; it was written as 1.0. The parameter is fixed at that value in those recordings, so calibrating it has no effect on them, and a warning says so.
- The obs_data editor shows the warnings of an Add from dataset extraction; they were only in its report.
- In Add from dataset, Escape in an open list closes the list, not the dialogs around it; a negative weight is not taken; another parameter chosen for a group starts from the model's own value; and opening a saved config scans its folder, so sweeps a recording lacks are named at once.
- A workflow step that a figure reads can be deleted: the figure goes with it, and the question before the delete names it. It was refused with "takes from unknown step". (#716)
- Running a changed step again also draws the figures that read it again. (#716)
- Choosing another circulatory_autogen folder in Settings while a request is loading libcuflynx no longer fails now and then with a KeyError. (#752)
- Escape closes only the topmost dialog: with Add from dataset open over the obs_data editor, one Escape closed both and the editor's unsaved changes were lost.
- Escape on a closed list (such as Settings' Colour scheme) closes the dialog; it did nothing. An open list still closes first and keeps the dialog.
- Scanning a dataset folder that no longer exists says it does not exist; it said "not a directory".
- A release's page lists what changed in it, taken from this file's section for the tag; a tag with no section fails in seconds, before the build. A pre-release tag needs its own section too (`## 0.9.0rc1` for v0.9.0rc1). A failed upload of the downloads is tried once more.
- The posterior predictive is drawn as violin plots with box plots, one per condition, each beside the measurement drawn as the Gaussian its mean and SD imply, with a selector for the output. (#339)
- Opening a finished uq step of a workflow shows its posterior and predictive check. Its tab said the run was not scored against its data, or showed no result.
- Opening another step of a workflow keeps the predictive check beside the posterior it belongs to; only the posterior stayed.
- Run only a step (from its tab or the Workflow view) writes into the workflow file only the settings changed in the tab (under DEBUG, also into the debug options the step runs with). A UQ step keeps the cost type and obs_data it inherits. It wrote every setting the tab showed, so the tab's defaults (such as cost convergence 1e-4) replaced the workflow's own (1e-12), and it rewrote the file's indent and the other steps' paths. The tab now shows the settings the step inherits from its workflow, and the settings tabs show small numbers in scientific notation (a cost convergence of 1e-12 showed as 0.0). Workflow files that Run only already changed in 0.8.0 keep those values: check the step's settings in the workflow file and restore the ones that are wrong. If the file is in git, `git diff` shows changes that are not committed yet.
- After Run only from a step's tab, the tab shows the notices of writing its settings; this was shown only in the Workflow view. Opening another workflow (also through Load) drops the last run's notices, in the tab and in the Workflow view. (#766)
- The Windows app is built with a PyInstaller bootloader compiled in the release build, not the stock one antivirus signatures match. (#73)
- On Linux, a calibration or other analysis on several cores no longer stops as MPI starts (`invalid bandwidth 0.00`) on a machine whose network card reports a link speed of 0: the app keeps MPI to shared memory (`UCX_TLS=self,sm`) unless `UCX_TLS` is already set. (#714)
- Opening an uploaded workflow that names its module library folder relative to its own folder (`"../../../../.."`, say) no longer searches the folder that path happens to reach from the uploads folder, often the home folder, which could take minutes. The folder is named in the upload's hint, and library modules come from the libraries set in Settings. (#770)
- The desktop app comes with the physiome-modules release libcuflynx uses, so library modules work without a network, also in a workflow with no module library folder set. Settings names that release under Module libraries, and the Workflow tab no longer says no module library is set when it is there. (#390)
- While a live run solves in the app's own interpreter, the Workflow view and other requests that read many files answer in seconds; opening the Workflow view in another tab waited for the whole solve (minutes on a large model). The solve pauses between steps while another request is being served. (#780)
- Reloading or closing a page stops its live simulations, the queued ones included, so a reloaded workflow picker no longer waits minutes for a slow run the page will never show. Stop now also works for live runs in the app's own interpreter (Myokit). A workflow tab whose protocol warms up for over a million solver steps at its MaximumStep says so, names where that step comes from, and follows a Max step changed in Settings. A first run cancelled before its result offers Simulate instead of asking for a model. (#735)

## 0.8.0 (2026-12-26)

Requires libcuflynx 0.9.3 (libCellML 0.7.2 or later).

### Breaking changes
- libcuflynx 0.9.3 or later is required. Every calibrated model, and every model sent to PhLynx, is written by libcuflynx's writer; CUFLynx's own copy is gone. A circulatory_autogen folder chosen in Settings must be 0.9.3 or later too: before 0.9.0, some calibrated values are skipped or written to the wrong component, and 0.9.0 can stop a calibration on Windows with "Access is denied"; 0.9.1 cannot simulate a study returned from PhLynx; up to 0.9.2, some CasADi calibrations are wrong (see Analyses). (#307)
- Only libcuflynx's current forms are read: `ParamID`/`MCMC`, `run_UQ` with `uq_options`, `do_uq`, and JSON `params_for_id`. The old names, the `mcmc_options` and `cellml_only` keys and the `bdf_tape`/`bdf_kernel` entries are gone. (#387)
- An obs_data without `protocol_info`, or a bare list, is refused with libcuflynx's error; `cuflynx-upgrade obs-data` converts an old file. (#387)
- An uploaded params_for_id CSV is converted to JSON on the way in. (#387)
- The Outputs directory is now the Working dir, and every run needs one. (#397)
- The Emulator tab is renamed Surrogate. (#415)
- libCellML 0.7.2 or later is required. (#387, #410)

### Calibration workflows and the Workflow view
- An import warns when its workflow runs a different model from its study, and names what differs.
- A workflow's warnings are no longer shown on another workflow described at the same time.
- The question about bringing the open workflow into a new working dir goes away when another workflow is opened, instead of blocking the page and acting on that one.
- A new working dir asks before closing a workflow the user opened elsewhere (or with no working dir): **Bring it into <dir>** copies it, with the files beside it, into that working dir and reopens it there, so its runs go there; **Close it** closes it and opens the folder's own workflow, if any. Earlier results stay where they are. (#689)
- **Bring it into <dir>** brings the files beside the workflow even when it runs beside them, leaving only its results behind, and paths to files outside its folder still find them; it copied the workflow alone, so its model was "does not exist".
- After a page refresh, a new working dir closes a workflow left open from before it without asking, unless it has been used since or was opened with no working dir.
- A step's obs_data editor offers that step's own variables, in the names its file uses (`BullfrogAdult/S_eq`); it offered those of whichever model was open.
- Saving a step's obs_data or params_for_id in the editor re-reads the open workflow, so the Workflow view shows the step stale straight away instead of keeping its tick. (#686)
- A step box says when a later step replaces a value it calibrates, sets or combines (`↻ n replaced later`), and when it and a step it takes from, or that takes from it, run with different values of a parameter (`≠ n values differ`); the tooltip names each parameter. Needs libcuflynx's `overwritten_by` / `value_differences` in the plan (CA #803).
- The Workflow tab opens, runs and steps through a calibration workflow, from submodules to the supermodule. (#369)
- Every calibration, sensitivity analysis and UQ run is a step of one growing workflow per working dir, with CA's provenance diagram shown as the workflow grows. (#414)
- The Workflow view is an editable diagram of the study workflow; a run from a panel changes its step, and New step or New workflow adds one. (#417)
- A mouse click on the **Target** box opens the target with every calibrated value as the current study; the chart no longer takes the click to pan. (#732)
- Clicking the dashed New step box on the workflow opens the choice of step, as the New step button does; with no model to choose, that choice says to open a workflow or import a model.
- **Run only <step>**, and any run that changes an open step, keeps the step's settings its panel does not show (such as the optimiser's or a UQ step's `cost_type` and `seed`), and solves with the `dt` and solver options the step's tab is simulated with, not the app's.
- Workflow steps and targets can be external Python models, with step results and provenance shown. (#413)
- Calibration workflows can use CellML models, `start_from`, UQ steps and per-step error vectors. (#414)
- The LaTeX symbols dialog in the Variables panel edits a model's variable mapping for the generated methods text. (#370)
- Calibrate a selection of PhLynx instances: unset boundaries, step inputs and send-back are supported, and archives with selection steps open straight away. (#388)
- An OMEX carries a whole calibration workflow, packed on export and unpacked on import. (#386)
- The obs_data and params_for_id editors name a copy saved with no file loaded after the study's file_prefix (`<file_prefix>_obs_data_<yymmdd>.json`), as the study's own copy is, not after the CellML `<model name>`. (#595)
- A physical constant recorded from an origin box, one at a time or with Record them, keeps the model's value; its CODATA reference names the value the model uses where it differs ("…; model uses 8.314 J_per_mol_K"). No model output changes. (#552)
- Values ticked in an origin box are recorded, or sent to be calibrated, as one edit with one CA check, not one check (about 10 s) per value; a value CA refuses is named. (#554)
- When CA refuses Calibrate it, the params_for_id and obs_data files it wrote are removed, or put back as they were. (#555)
- When a workflow run finishes steps, the open tab is read again, so the line above the chart no longer says they are not yet calibrated. (#598)
- The Workflow bar's **Step view**, beside the Workflow crumb at the chart, minimises the chart into the step view (the step last clicked or open, else the first); **New workflow** sits at the chart's bottom right. **Exit workflows** is gone: a loaded workflow is not closed from the bar.
- Moving from step to step no longer shakes the screen: while the next step loads, the sliders and Imports keep their place (dimmed), a step that has run shows its saved-results note at once instead of flashing the last plots, and the loading note sits on the Imports heading line.
- Going back to a step whose Output plots are kept no longer flashes its saved-results note: the plots on screen stay until its own replace them, and the top bar no longer shifts for a "Load an obs_data" message while a step loads.
- A loader (a spinner, "Loading…", "Simulating…", a dimmed panel) appears only once the work has taken 0.2 s; quicker work shows none.
- Workflows' **Open file…** opens the file browser straight away, in the working dir, with a box to type or paste a path (a folder opens, a file is opened).
- A step opened on its saved results keeps the Output plots its Simulate drew: opened again at the same values, it shows them with no new run (the last few steps are kept, without copying their arrays).
- In a step's set-up dialog, a missing obs_data or params_for_id offers **Create** (the same editor, starting empty) in place of a greyed **Edit**; once the step has the file it reads Edit again.
- A calibration step's Configure dialog (the parameters it calibrates), Choose parameters and a value-origin box (e.g. "Origin not recorded") have a **Search parameters…** box, as the params_for_id window has: it shows only the parameters whose names match, and a ticked one it hides stays ticked; **Tick every value** ticks only those shown.

### PhLynx exchange
- A study returned from PhLynx simulates and calibrates in CUFLynx, with the values set there. (needs libcuflynx 0.9.2)
- **Update it** on a study back from PhLynx writes only the parameter values changed in PhLynx into the workflow's parameters file. It wrote every value, those the workflow's steps set or calibrated too, so a step scaling the inherited value scaled it again on the next run (5 became 25). Values changed in the workflow since the send are kept. A value changed in PhLynx that a step sets or calibrates is not written: the panel names it and the step to change. (#708)
- Send to PhLynx with "Last calibration best fit" sends a calibration workflow step's fit, in the same session or reopened; it found only a calibration run directly in the working dir. Modifiers of every type are sent as the values they give the model, and the choice is offered only when there is a fit.
- Send to PhLynx carries the study's observations and protocol, edits included, replacing the archive's copy under its own name. (#371)
- A study sent back as imported keeps its model's line endings, so the archive is unchanged on Windows too. (#455)
- A modular PhLynx OMEX opens: the SED-ML master is followed and archive paths are kept. (#428)
- A modular study is sent back as PhLynx's own files, with the new values written into the model that holds the parameter components. (#429)
- PhLynx's generated components are found by their ids, so a modeller's component with the same name is not mistaken for PhLynx's. (#426)
- OMEX import picks obs_data and params_for_id by name and content, and loads none instead of the nearest-looking file. (#364)
- An OMEX's operation, cost and modifier functions are installed on import, so its calibrations run straight away. (#367)
- Opening an OMEX applies a module-library calibration's values. (#389)
- `cuflynx://open?url=` opens a COMBINE archive from a link, after a confirmation dialog. (#389)
- `cuflynx://open?study=` opens a study directory from a link. (#393)
- Web pages other than CUFLynx's own can only ask whether CUFLynx is running and send it a study, which waits for the user's answer; the server answers only to `localhost` and `127.0.0.1`.
- A nightly and on-demand round trip against PhLynx checks the exchange in both directions. (#427)

### Studies and working directories
- A working dir tracked by git can keep one copy of each input: tick **Keep one copy of each input** under Working dir. Inputs in the working dir are used where they are, others are overwritten in one folder each, and no dated folders are added. Needs libcuflynx's `keep_one_copy` (CA #896). (#676)
- In a working dir keeping one copy per input, saving in the obs_data or params_for_id editor drops the `_<yymmdd>` suffixes from the file name, so a save overwrites the input's one copy instead of adding a dated duplicate, and the editors say so. (#605)
- A model dropped while a working dir is still being read is kept: the working dir's late answer no longer replaces it or its status message. A workflow the working dir opened meanwhile is shown.
- The notice about an obs_data made from a Myokit protocol goes away once another obs_data replaces it, and a long path in it wraps.
- The folder button beside the CellML box opens CUFLynx's own file browser in the working dir (the home folder when there is none), and picks one model file or a whole model folder; it opened the browser's folder picker, wherever that was last.
- A calibration run saves no figures in the working dir, only its data: the app draws the fits itself, and a study of many runs held thousands of image files. Needs a libcuflynx with `run_calibration_workflow(trace_plots=)`.
- The Working dir holds every input and output of a study; each input version is stored under a dated folder and `inputs/index.json` lists them. (#397)
- A study opens from libcuflynx's study manifest, which the OMEX also carries. (#385)
- A dropped `.zip` of a working dir is extracted where the user says and loaded. (#401, #402)
- A study's `user_inputs.yaml` solver, solver settings and dt apply to the live plot and to every run. (#368)
- Choose which emulator bundle a study is read with, listed with its worst-feature R2, instead of the newest. (#400)
- The pipeline export uses libcuflynx's bundle writer, and MCMC results are read from the new run layout, falling back to the old one. (#409, #423)
- On Linux, the process and its temporary files are removed when the last browser tab closes. (#379)
- A study manifest dropped from the browser that records no `study_dir` opens the working dir when that holds it. (#599)
- A model with Python derivations runs them wherever CUFLynx copies it: an uploaded folder or archive, the working dir, generated Python and CasADi, the Workflow view, a reopened run, an exported `.omex` and an exported pipeline. It ran with the stored values instead, without a warning. A model loaded without the files its derivations run from (`<prefix>_python_derivations.json` and `derivations/`) is refused with those files named. Needs libcuflynx 0.9.3. (#749, circulatory_autogen#1036)
- A CellML model picked without the files it imports is refused with those files named, and the CellML box offers the folder picker or a fresh pick of the model with its files. (#214)
- **Export .omex** in the Workflow view downloads the archive in one click, and carries the working dir's user funcs; it is greyed, with the reason, while a run goes, while the workflow has an error, or for an external Python target.
- Browsing for a working dir starts in the one already set, or in the home folder when that folder does not exist yet.

### Data and obs_data
- Each experiment's observables that no trace draws (a spike frequency, say) get figures like the pooled ones: the target a point with its ± std bar, the model's value a ring beside it, against the params_to_change entry that varies across sub-experiments (else the experiment). Frequency-spectrum items are not drawn yet. (#8)
- Add from dataset in the obs_data editor reads patch-clamp recordings, groups them, applies data modifiers and builds an obs_data. (#324, #325, #326, #327)
- Add from dataset reads recordings that are not patch clamp: CSV columns keep their header names and units, a group of **general channels** binds its command channel to a parameter and each measured channel to a variable, and a headerless file read by position says so and can be swapped. (#691)
- In Add from dataset, Browse also opens a saved extraction config, the current command scale (default -0.001) is shown and can be changed, and one recording can have its own study role and sweeps, apart from its group's.
- A sweep's time counts from the start of that sweep, whichever library reads the file, so a feature's range in seconds is right for every sweep of an .abf or .wcp recording. A feature that is a time (`first_peak_time`) is extracted on the simulation's clock, after the settling time, so it compares with the simulated one.
- A data modifier can read the recording's other channels, and validation recordings become held-out prediction items. (#380)
- The Analysis tab validates the best fit against held-out data and shows the result. (#365)
- Prediction items with an operation can be included as features in sensitivity analysis and emulator training. (#366)
- A data item whose `operation_kwargs` name an item in another sub-experiment (a ratio to a reference mean, say) is scored by circulatory_autogen in the live cost, as the calibration scores it. Before, the live cost and the per-item model values were missing for such a study. (#521)
- A data item whose operation's result isn't in its operand's units (a custom ratio, a period, a frequency) is plotted on a chart of its own, observed ± std beside the model value the cost scores, which the backend computes, custom operations included. Plain reductions (max, min, mean) stay over the trace, and take that model value too. (#519)
- That chart is the plot_type `pooled`: every item of one label (`item_name_for_plotting`) on one chart, whatever its experiment, against the protocol input that varies between them (or the one `plot_vs` names), with one colour per value of any other input that varies, and no lines. An input an item leaves to the model is drawn at the model's value and marked so. `pooled_vs_exp_name` draws the same against the experiments. A constant with no plot_type is pooled when its unit isn't its trace's or another constant has its label, as in libcuflynx's own figures, and the obs_data editor names that default. (#528, #543, #557)
- A null in `params_to_change` (the parameter's own value) is drawn on a pooled chart at the value the run had in that sub-experiment: a derived parameter was drawn at the one value stored in the model, and `global/<name>` lost its axis. (#748)
- `plot_type` may be a list, so one item is drawn on its trace and on its pooled chart. (#557)
- The plot_type `vertical_from_subexp_start` draws a time measured from its sub-experiment's start as a vertical line at that time. (#557)
- In the obs_data editor, a user operation's kwarg set to another item, such as a ratio's denominator, shows that item's name, and constants share a row only when they are drawn pooled, so a pre and a post value have a row each (protocol-kit 0.6.6). The 3-compartment multi-sub-experiment fixture draws its post max pooled. (#604)
- The obs_data editor refuses the older plot types `separate_vs_subexp` and `separate_vs_params_to_change` where libcuflynx does: after its schema's checks and on data items only, so an unknown key or a wrong value type shows first (protocol-kit 0.6.7).
- `N_avo` and `N_Avogadro` are recognised as Avogadro's constant. (#553)

### Analyses
- **Local sensitivities of data in more than one experiment or sub-experiment are now right; run these analyses again.** Each data item's relative sensitivity was divided by its value in the first sub-experiment of the first experiment, not in its own, so its size, and sometimes its sign, was wrong in every version since 0.1.5. libcuflynx 0.9.3 fixes the runs that are workflow steps, and the sensitivities `AD` computes; CUFLynx's own fix is for the runs that are not steps (a study with a `modifies` parameter). Data in a single sub-experiment was not affected. (#741)
- A local sensitivity run that is not a workflow step works with `AD` and prediction items; it stopped with a `TypeError`. (#741)
- A `modifies` parameter's best fit is applied once on an opened finished step or target: its slider opens at the fitted factor, about the baselines of the calibration, and sensitivity, calibration, UQ and identifiability runs use the same baselines. **Reset to best fit** and runs at the best fit scaled the fitted values a second time. This holds for a modifier whose inputs were fitted too; when the starting values cannot be worked out, the parameter has a warning. (#729)
- **Reset to best fit** and **Reset to UQ median** wait until the study being opened has loaded. (#729)
- A gradient calibration run outside the study's workflow starts at the point chosen in **Start from**. **Current parameter values** and **Previous best fit** were ignored there, and it started at the model's values. (#729)
- A modifier that is not a scale (a remainder, or a modifier function of your own) gives the live simulation, the cost sensitivity and Send to PhLynx its own values; every modifier was treated as a scale. Its slider starts at the model's value, and a modifier function saved in the working dir is accepted in a params_for_id.
- A function added by hand to a modifier file CUFLynx has already read is offered and accepted without a restart.
- The Analysis tab's calibration best fit shows CA's best cost, not the last one in the cost history, which can be higher.
- An operation in an Analysis label (`max_minus_min`) is plain text, not subscripts, and the sensitivity heatmap's headers wrap instead of being cut off.
- The Surrogate tab shows a small RMSE in scientific notation, not as 0.000; the Laplace table fits its panel and shows no relative Std where there is no Std.
- **Emulator only**, below the parameter sliders while a trained emulator is loaded: moving a slider redraws the emulator's features and does not run the model; **Run full model** runs it once. (#361)
- The Identifiability tab runs parameter reduction and identifiability analysis. (#412)
- The Surrogate tab has a Reduced-order model section, built and fitted through libcuflynx. (#415, #416)
- The Analysis tab's error bars come from the error vectors libcuflynx writes, including for a stopped calibration. (#424)
- Left-hand tabs show standard settings first and the rest under a collapsed Advanced settings section. (#419)
- The calibration and UQ panels keep updating while the first result after a start is read. Before, that read could block them for tens of seconds on a fresh install. (#712)
- A CasADi calibration with automatic differentiation fits the right model when one parameter row sets several parameters, or when `params_to_change` sets a state. Up to libcuflynx 0.9.2 the cost and the best fit of such a calibration were wrong, with no warning: **run those calibrations again**. (needs libcuflynx 0.9.3)

### Solvers and settings
- `BE_batched_c` is offered, runs live, in protocols and in all analyses, and has its own step defaults. (#384)
- `CVODE_libopencor` is listed only when libOpenCOR is importable. (#408)
- The top bar shows the selected solver; hovering shows its settings and clicking opens Settings. (#420)
- A newer live run stops a long one in flight, and the status bar has a Cancel button. (#421)
- A protocol whose sub-experiments return a constant output plots it against the right times: sub-experiments are joined by libcuflynx's `join_segments`, so every output is as long as the time. (#453)
- With the CasADi solver, a live plot after the first one starts from the model's initial state. Up to libcuflynx 0.9.2 it started from the last run's end state, with no warning. (needs libcuflynx 0.9.3, circulatory_autogen#1044)
- A protocol plot runs the protocol's `offline_pre_time` warm-up, as calibration does, so it shows the model the calibration fitted. Up to libcuflynx 0.9.2 it started from the model's initial values, with no warning. (needs libcuflynx 0.9.3, circulatory_autogen#1048)

### Desktop app and packaging
- The desktop bundle excludes the proprietary AADC and aadc-ode packages. (#392)
- Each macOS release also has a disk image (`CUFLynx-macos-<arch>.dmg`): open it and drag `CUFLynx.app` onto Applications. It is not signed yet (#71), so the quarantine flag still needs clearing. (#341)

### CI and tests
- The workflows use actions/checkout, setup-node and setup-python v7 (Node 24). (#454)
- CI pins ubuntu-24.04, runs on push for `main` only, and checks the libcuflynx pin on pull requests. (#357, #381, #403, #425)
- A runner's config is cleared before the job reports it finished, which removes a test race. (#358)
- Tests check that CUFLynx and the notebook route give the same results. (#411)
