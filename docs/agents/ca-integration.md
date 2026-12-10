# circulatory_autogen integration

Agent reference, linked from `CLAUDE.md`. Read the section you need.

```

**Backend engine (target):** [circulatory_autogen](https://github.com/...) `protocol_runners.ProtocolRunner` + `solver_wrappers.get_simulation_helper` (**Myokit** CVODE). Not the in-browser RK4.

> **No OpenCOR — ever.** CUFLynx must **not** bundle OpenCOR or any OpenCOR dependency, and must not depend on an OpenCOR runtime. CellML is simulated through **Myokit** (`CVODE_myokit`), not OpenCOR. Consequently CA's `CVODE_opencor` solver must never be surfaced in CUFLynx: it's filtered out of the solver options in `apps/api/solver_options.py` (`UNSUPPORTED_SOLVERS`), so `cellml` offers/defaults to `CVODE_myokit`. When consuming CA's discoverable schemas, always drop OpenCOR-only choices rather than passing them through. (CA is moving off OpenCOR's Python shell too — it now documents a plain venv — so there is no OpenCOR requirement to leak in either direction. If you point the CA dir at a checkout, no `pythonshell` is needed.)

**Reference implementation:** sibling repo `ICUHealthy` — FastAPI + cached `get_simulation_helper`, `helper.set_param_vals(param_names, param_vals)`, `helper.run()`, `helper.get_results()`.

**Config formats (circulatory_autogen):**

- `obs_data.json` — `protocol_info` (experiments/subexperiments) + `data_items` (ground truth / comparison targets) + optional `prediction_items`.
- `*_params_for_id.json` — `{"version": 1, "params": [{"targets": ["heart/lv/E_A", "heart/rv/E_A"], "min", "max", ...}, {"name", "modifies": [...], "modifier": "scale", ...}]}` (`libcuflynx.utilities.params_for_id_file`). CA refuses a params_for_id CSV; CUFLynx converts an uploaded one with CA's `params_for_id_csv_to_json` (what `cuflynx-upgrade params-for-id` writes: `vessel_name` "a b" + `param_name` "C" → `targets` ["a/C", "b/C"], a nested `heart__lv` as `heart/lv/C`). **One entry is one parameter**, even when `targets` names several: one quantity written into several components at once, and CA carries one value for the whole entry. CUFLynx mirrors that — one `ParamEntry` per entry with every member in `qnames`, one slider, expanded to all members only where the values are handed to the solver (`useSliders.paramDict`). Splitting an entry per target gives each component its own handle and lets the user build a state the model never has (#193).
- `<prefix>_parameters.json` — a module-array model's parameter values, nested instance → sub-instance → variable (`libcuflynx.utilities.parameters_file`). CA refuses a parameters CSV. PhLynx reads and writes a parameters CSV (`variable_name,units,value,data_reference`), so CUFLynx converts at that boundary: `rows_to_document` on the way in, `parameter_rows` (`<instance>/<var>` names) on the way out.

Docs: `circulatory_autogen/tutorial/docs/parameter-identification.md`, `circulatory_autogen/claude.md`, `src/utilities/obs_data_helpers.py`.

**Locating circulatory_autogen.** The source dir is resolved via the
`CIRCULATORY_AUTOGEN_SRC` env var, defaulting to the sibling clone. It is
selectable at runtime from the **Settings popup** (gear icon) "CA dir" picker (`POST /api/config`
sets the env var + `engine.reset()`); subprocess runs inherit it, the in-process
engine picks it up before its first sim (module caching means a mid-session
switch fully re-points the live-plot engine only after a restart).
**Planned:** once `circulatory_autogen` is pip-installable, default to the
**installed package** instead of the sibling dir — but keep the CA-dir override
so developers can point at a local checkout. (See issue #18.)

**Two module layouts, one resolver** (`apps/api/ca_imports.py`, CA #428/#437).
CA moved every module under a `libcuflynx.` namespace — `parsers` →
`libcuflynx.parsers`, and likewise `param_id`, `utilities`, `scripts`,
`solver_wrappers`, `generators`, `emulators`, `protocol_runners`,
`sensitivity_analysis`, `models`, `checks`, `coupler`, `solver1d`,
`identifiabilty_analysis`. CUFLynx **cannot pick a side**: the CA directory is
chosen at runtime, so one build is pointed at old flat checkouts and new
namespaced ones on the same machine, and upstream's deprecation shims last
exactly one release. So **never spell a CA module in an import statement** —
call `ca_from("parsers.PrimitiveParsers", "SOLVER_SCHEMA")` / `ca_import(...)`
with the *flat* name and let the resolver try `libcuflynx.<name>` first and
`<name>` second. Namespaced wins when both work (the flat one is the shim, and
its `DeprecationWarning`s are not the user's business). `CaImportError`
subclasses `ImportError`, so the "older CA → built-in fallback" arms all over
`solver_options` / `obs_options` keep working. Three rules that are easy to get
wrong: a `ModuleNotFoundError` naming something *other* than the candidate (CA's
`sensitivity_analysis` needing SALib) is re-raised, never turned into "this CA
does not provide it"; `engine.reset()` clears the cached layout because a new CA
dir can be the other one; and string targets — `mock.patch`, a probe run in
another interpreter — must go through `ca_imports.resolved_name()` or spell both
spellings, since neither is a literal any more. Tests inject fakes with
`conftest.set_ca_module`, which registers **both** names.

`ca_imports.py` **ships into `runners/`** alongside the other modules both tiers
share, so the analysis runners use the one resolver. `sim_worker_runner.py` is
the exception `docs/agents/desktop-packaging.md` carves out — it must stay free of every app
import — and carries a deliberate duplicate (`_ca_import` / `_ca_from`); keep the
two in step. The exported `run_pipeline.py` is CA's own
(`scripts.generate_pipeline_script`), imported as `libcuflynx.*` only.
