# The working dir

The **Working dir** is the folder that holds one study: every input it was run
from and every output it produced. It replaces the field the app used to call the
"Outputs directory", because the folder now holds the inputs too.

Set it under **Working dir** in the import panel (type a path, or browse for a
folder) before you run anything. Calibration, sensitivity, UQ, emulator training
and calibration workflows all refuse to start without one, and say so: a run has
to have somewhere to keep what it was run from.

## What is in it

`<W>` is the working dir. `<prefix>` is the name of the model file you loaded
(`3compartment` for `3compartment.cellml`), and `<obs>` the name of the obs_data file.

```
<W>/
├─ <study>_cuflynx_study.json        the study manifest: every part of the study, paths relative to <W>
├─ inputs/                           every input of the study, one dated folder per version
│   ├─ index.json                    every stored version: its kind, file, folder, content hash,
│   │                                when it was first used and last saved, and the runs that used it
│   ├─ model/<stamp>/                one of:
│   │     <prefix>.cellml            the model as it runs (a multi-file CellML is flattened into one)
│   │     <main>.cellml + imports    a multi-file CellML as you dropped it
│   │     <prefix>.mmt / .model      the Myokit or EasyML file a model was converted from
│   │     <prefix>.omex              the COMBINE archive a study was loaded from, kept whole
│   │     user_model.mmt / .model    the copy "Edit source" opens for a converted model
│   ├─ obs_data/<stamp>/             <prefix>_obs_data.json (what the study runs with),
│   │                                <stem>_<yymmdd>.json (saved from the obs_data editor),
│   │                                <prefix>_obs_data.json from a .mmt protocol, uq_obs_data.json
│   │                                (the obs_data a UQ run scored with, its MLE cost type set)
│   ├─ params_for_id/<stamp>/        <prefix>_params_for_id.json (a CSV is converted), editor copies
│   ├─ user_inputs/<stamp>/          user_inputs.yaml, a user_inputs.yaml loaded in Settings, as given
│   ├─ user_inputs/user_inputs_<yymmdd>.yaml   the dated copy a libcuflynx script run archives
│   ├─ funcs/<stamp>/                operation_funcs_user.py, cost_funcs_user.py,
│   │                                modifier_funcs_user.py, user_model.py (an external_python model)
│   ├─ variable_mapping/<stamp>/     <prefix>_variable_mapping.csv, the LaTeX symbol of each variable
│   ├─ obs_extraction/<stamp>/       obs_extraction_config.json, the choices made in "Add from dataset"
│   ├─ system/<stamp>/               a generated model's module array and parameters file (libcuflynx)
│   ├─ emulator/<stamp>/             an emulator a script run used from outside <W> (libcuflynx)
│   ├─ workflows/<wf>/<stamp>/       a calibration workflow and the inputs packed with it
│   └─ generated_models/<prefix>/<stamp>/   a Myokit / EasyML model converted to CellML,
│                                    or PhLynx's module_config
├─ <prefix>_calibrated.cellml        the model with the best fit written in
├─ <method>_<prefix>_<obs>/          one per calibration (circulatory_autogen's run dir, <method> its
│                                    param_id_method): best fit, progress history, error vectors, plots
├─ mcmc_<prefix>_<obs>/              the MCMC run, in a directory of its own: the chain, param_names.csv,
│                                    posterior statistics, median and mean, the posterior predictive check
│                                    (<obs> is uq_obs_data for a UQ run from the app)
├─ uq_posterior_samples.npy          the posterior a UQ run from the app settled on, + uq_param_names.csv
│                                    and uq_method.json (laplace or mcmc)
├─ posterior_predictive*             a Laplace run's posterior predictive check; _held.json names the
│                                    parameters it held at their best fit (not identifiable)
├─ sensitivity/                      Sobol indices and local sensitivity, with their plots (SA_plots/)
├─ emulators/<prefix>_<obs>/         trained emulator bundles
├─ workflow/<wf>/                    a calibration workflow: calibration_workflow.json, the files it
│                                    names, and in output/ its run (one folder per step and its
│                                    result)
└─ saved_params/                     parameter sets saved from the sliders (.npy / .csv + _outputs.json)
```

A working dir from before 0.8.0 may also hold `workflows/<wf>/`, the runs of
`workflow/<wf>/` kept apart. The app still reads them there and runs that workflow
into them, so its results stay reusable; it moves nothing. A workflow with no runs
there runs into `workflow/<wf>/output/`. A workflow run with `cuflynx-calibration-workflow`
in `workflow/<wf>/` and no `--output-dir` writes `workflow/<wf>/workflow_output/<wf>/`; the
app reads that run too and keeps running the workflow there.

A run's obs_data and params_for_id are the versions in `inputs/` its manifest entry
names; they are not copied into its run directory.

**Export pipeline** writes a runnable script bundle beside the working dir, as
`<W>_export_<yymmdd>/`, not inside it: circulatory_autogen writes the bundle
(`write_pipeline_bundle`), and the bundle is a working dir of its own. Its
`run_pipeline.py` writes the results, a study manifest and `inputs/` into the
bundle folder, laid out as above. A trained emulator the study uses (Emulator tab,
"use the emulator") is copied into it as `emulator/`; with none trained, the
pipeline trains one first.

`<stamp>` is the local date and time the version was first used,
`yyyy-mm-dd_HHMMSS` (`_2`, `_3`... for a second version in the same second).

**Saving never rewrites an input.** When you load, edit or save an input, the app
stores it as a version: a content it has not stored before gets a new dated
folder, and a content stored before reuses its folder. The earlier versions stay
where they are, so every run's inputs can still be read. No input sits under a
plain name outside a dated folder, so none can be taken for the current one by
mistake. Which version is current is what the study uses (each run in the manifest
names the versions it ran with), and for your funcs and the variable mapping, the
version you saved last (`inputs/index.json` records when).

A file opened with **Edit source** is edited where it is, in its dated folder.

### A working dir tracked by git

If you keep the working dir in git, tick **Keep one copy of each input (git keeps
the history)** under Working dir. Then git keeps the history instead of dated folders:

- an input already in the working dir (your `modules/`, `system_models/`...) is used
  where it is, and never copied;
- an input from outside it has one folder, `inputs/<kind>/<its name>/`, overwritten
  when it changes;
- a calibration workflow in the working dir is not packed into `inputs/workflows/`.
- a save in the obs_data or params_for_id editor drops its `_<yymmdd>` suffix, so
  it overwrites the input's one copy.

A workflow step opened as the study uses the step's own obs_data and params_for_id, in any
working dir. Saving either in its editor writes the file the step names, or gives the step a
file of its own when other steps read that one, so `inputs/` holds no second copy of it.

Commit after a run to keep that run's inputs. The setting is kept in
`inputs/index.json`, so it applies to every study inside the working dir. Folders
already dated stay as they are: delete them, or use **Prepare working dir for export**.

Nothing the study needs is outside `<W>`. The app still keeps a working copy of
each upload in a temporary folder, which it clears after 7 days; the copies in
`inputs/` are the ones that last.

## Sending a study to someone

Every input is copied into `inputs/` and every path in the study manifest is
relative to the folder it is in. So the folder is the whole study:

```bash
zip -r BVC_RAAS6.zip BVC_RAAS6/
```

Or press **Prepare working dir for export** under Exports in the import panel. It lists the
runs in the working dir, with the newest ticked. Runs a workflow still needs are always kept
and say why: a step a later step takes from or whose values the target takes, and the folder
a workflow keeps its results in. Untick the runs you don't want to send. They are
**permanently deleted** from the working dir, with the input versions only they used, and the
dialog shows how much space that frees before you confirm. Older packed copies of a workflow
that nothing names any more go too. Choose what the zip holds: every result; results without
the sweep and simulate steps' time traces (the default, usually a fraction of the size: those
steps read as not run until the recipient reruns them); or the inputs only. What the zip leaves
out stays in your working dir. It then writes
`<study>_<yyyy-mm-dd>.zip` beside the working dir, or where you say, and offers to show it in
its folder.

Whoever receives it opens it in CUFLynx in any of three ways:

- **drop the .zip** onto the import panel or anywhere on the page, or pick it with the
  file button beside the Working dir field. CUFLynx asks where to extract it (a folder
  named after the study, beside the zip in the desktop app, else in your Documents
  folder), refuses to write into a folder that already holds files unless you confirm,
  then sets the working dir to the extracted folder and loads it. A zip is read as a
  working dir when it has a `<study>_cuflynx_study.json` at its top or one folder down;
  one with a `manifest.xml` at its top is an OMEX and loads as one. A zip with an entry
  that would land outside the folder (`..`, an absolute path, a link) is refused;
- or unzip it anywhere and **drop the study manifest** (`<study>_cuflynx_study.json`) onto the import
  panel, or pick it with the file button beside the Working dir field. The app sets
  the working dir to the folder holding it and loads it;
- or **set the Working dir** to the unzipped folder and press the reload button
  (the circular arrow) beside it.

Each way the model, obs_data, params_for_id, user funcs and solver settings come
back, with the best fit, the progress history, the sensitivity results, the UQ
posterior and the emulator that were in the folder.

In the browser (rather than the desktop app) a dropped file does not say which
folder it came from, so there drop the .zip or set the Working dir to the folder instead.

## A libcuflynx script run writes the same folder

A study run from a script with libcuflynx (circulatory_autogen) produces the same
layout. Its `param_id_output_dir` is the working dir:

- the study manifest is written there, and each input from outside it (the model
  with the CellML files it imports, obs_data, params_for_id, the user_inputs yaml,
  the user funcs, a generated model's module array and parameters file, an emulator)
  is copied into `inputs/<kind>/<stamp>/` once per content, as the app stores
  them;
- the dated `user_inputs_<yymmdd>.yaml` goes into `inputs/user_inputs/`;
- sensitivity analyses write to `sensitivity/` unless `sa_options: output_dir`
  names another folder;
- a calibration workflow packs its workflow into `inputs/workflows/<name>/<stamp>/`.

So the folder a script run leaves opens in CUFLynx like one the app made. To keep
the old behaviour (inputs left where they are, recorded by absolute path) set
`cuflynx_study_copy_inputs: false` in `user_inputs.yaml`. See "The study working
dir" in circulatory_autogen's parameter-identification tutorial.

## Opening an older folder

A folder written before the working dir still opens, and nothing in it is moved:

- **Its manifest**, which recorded inputs by absolute path and the folder's own
  path as `study_dir`, is read relative to where the folder is now. A path inside
  the old `study_dir` is found in the moved folder; an input that is no longer where
  it was recorded (an upload the app has since cleared) is found under
  `inputs/<kind>/` by its name (the version saved last), if it has been stored there.
- **Its funcs** in `user_funcs/` are read and run where they are. The first time
  you save them, the saved file becomes a version in `inputs/funcs/<stamp>/`, and
  the one in `user_funcs/` is left as it was.
- **Its sensitivity results** at the top level, **its saved parameter sets** at the
  top level, a variable mapping at the top level and models in `generated_models/`
  are all read from where they are.

New inputs and outputs go to the new places, so an older folder you keep working
in gains an `inputs/` folder beside what it had.

The app's request names changed with the label: `working_dir` replaces
`output_dir`, `outputs_dir` and `config_outputs_dir`, and `/api/working-dir/*`
replaces `/api/outputs/*`. The old names and routes are still accepted for one
release. A working dir chosen in an earlier version is remembered: it is moved
from the `cuflynx-outputs-dir` browser setting to `cuflynx-working-dir` the first
time the app starts.
