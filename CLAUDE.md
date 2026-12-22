# CUFLynx — Agent summary

## Purpose

interactive calibration for computational models: sliders change constants, simulations update plots. The user can define their observable data and parameters to calibrate, then create an emulator, do sensitvity analysis, calibration, and UQ. 

This file holds what every task needs. Detail needed only for some tasks is in `docs/agents/`: **read the matching file before changing code in its area**, and read only the section you need (`grep -n '^\*\*\|^#'`).

| Read before working on | File |
|---|---|
| importing CA (`ca_from`), the CA dir, config formats (obs_data, params_for_id, parameters) | `docs/agents/ca-integration.md` |
| `App.vue`, the tour, analysis panels and runners (Sobol, local SA, calibration, UQ, IA, ROM, emulator), calibration workflows, LaTeX symbols | `docs/agents/frontend-and-analyses.md` |
| the working dir, the study workflow, reading CA's outputs (`ca_run_history`), held-out data, the study manifest, cost sensitivity | `docs/agents/working-dir-and-runs.md` |
| OMEX import/export, sending to or receiving from PhLynx (`/api/inbox`), module-library archives, `cuflynx://` links | `docs/agents/phlynx-exchange.md` |
| the GUI config editors, user-authored funcs, solver settings from a study's yaml | `docs/agents/config-editing.md` |
| the desktop app, PyInstaller, the simulation worker, frozen-app hazards, `POST /api/config`, settings persistence | `docs/agents/desktop-packaging.md` |

## Architecture

```
apps/web/          Vue 3 + Vite + PrimeVue
apps/api/          FastAPI, depends on sibling circulatory_autogen
apps/desktop/      pywebview shell (native window around the same server)
packaging/         PyInstaller spec + runtime hooks (a folder build per OS)
```

**Backend engine:** circulatory_autogen (`libcuflynx`) `protocol_runners.ProtocolRunner` + `solver_wrappers.get_simulation_helper` (**Myokit** CVODE). Not the in-browser RK4.

## Rules that apply to every change

- **No OpenCOR — ever.** Never bundle or depend on OpenCOR. CA's `CVODE_opencor` solver is filtered out (`solver_options.UNSUPPORTED_SOLVERS`); drop OpenCOR-only choices from CA's discoverable schemas rather than passing them through.
- **Never spell a CA module in an import statement**: use `ca_from("parsers.PrimitiveParsers", "SOLVER_SCHEMA")` / `ca_import(...)` with the flat name (`apps/api/ca_imports.py`). String targets (`mock.patch`, probes) go through `ca_imports.resolved_name()`; tests inject fakes with `conftest.set_ca_module`.
- **No app module may share a name with a CA module** (flat or on CA's `sys.path` dirs): the app's module wins in `sys.modules` or is shadowed in the runners. A new CA top-level package joins `CA_PACKAGES` and its two mirrors.
- **`sim_worker_runner.py` imports nothing from the app**; its duplicates (`_ca_import` / `_ca_from`, `_resolve_output_key`, `bind_protocol`, the sub-experiment helpers) are kept in step with the originals.
- **Give a runner an explicit `cwd`**: Myokit `chdir`s the server into a temp build dir and deletes it.
- **The run window comes only from the obs_data's `protocol_info`**: no second source of `t₁`/`pre`.
- **One params_for_id entry is one parameter** (one slider), even when `targets` names several (#193).
- **Only circulatory_autogen writes results to the user's working dir** (#210), and `apps/api/ca_run_history.py` is the one place that knows CA's output formats.
- **Tour anchors are `data-testid`s only**: renaming one breaks a tour step (`tourSteps.test.js` checks them).
- **The desktop shell stays thin**: never use pywebview APIs from Vue, never open an external URL from script (render a real `<a target="_blank">`), never download from a `blob:` URL (serve the bytes from the API). Frozen-app hazards are listed in `docs/agents/desktop-packaging.md`: do not regress them.
- **`POST /api/config` with `ca_dir` omitted leaves it unchanged**; only `""` resets it.
- **The PhLynx inbox stages, never imports on arrival**; `inbox.RECEIVE_PORTS` and `ALLOWED_ORIGINS` (never `*`) are contracts (`docs/agents/phlynx-exchange.md`).
- **Other web pages reach only `main.OTHER_PAGES_MAY`** (`GET /api/health`, `POST /api/inbox`) and, each for its own origins, `main.ORIGIN_MAY` (the one-click review), and the server answers only to `localhost` / `127.0.0.1` (Q-0564): never exempt a route from `_refuse_other_pages`; a test client needs `base_url="http://localhost"`.

## Conventions for agents

- Prefer **minimal diffs**; match ICUHealthy / circulatory_autogen patterns when adding API or UI.
- Do not extend the custom in-browser CellML parser for new features — delegate simulation to **protocol_runner**.
- Parameter names for Myokit must use **`component/param`** form from `params_for_id` (`PrimitiveParsers.get_param_id_info`).
- Slider debouncing: interactive exploration needs low-latency sim; protocol runs may take seconds on first compile (cache helper like ICUHealthy `acquire_helper`).
- **PR review pages** follow `Finbar_loop_repo/PR-REVIEWS.md` (a loop spec sent to the merge coordinator), as `git_projects/CLAUDE.md` says.

## Security caveats (localhost-only assumptions)

The backend assumes a single-user, localhost deployment and exposes the host filesystem to any client that can reach the API:

- **`GET /api/fs/list`** (`apps/api/main.py`) — the in-app file/folder browser (Python interpreter + working dir pickers) lists arbitrary server directories, defaulting to `$HOME`. No path confinement.
- **`GET /api/fs/model`** — the model browser's read: any model, archive or study-manifest file by path, or a whole folder as a zip.
- **`working_dir`** (every run, and uploads) — writes inputs and outputs to any absolute path the client supplies.

These are acceptable for the current local use. **If the API is ever served beyond localhost, gate/confine all three** under a configured root (and authenticate).

## Related repos (local paths may vary)

| Repo | Use |
|------|-----|
| `circulatory_autogen` | `ProtocolRunner`, `ProtocolExecutor`, `get_simulation_helper`, `obs_data.json` / `params_for_id` parsers |
| `ICUHealthy` | Example FastAPI + PrimeVue + `set_param_vals` integration |

## Tests

There are two suites — **keep both green** and run them before declaring work done:

- **Frontend (vitest):** `cd apps/web && npm test` (`vitest run`). Component/lib tests live beside their source as `*.test.js` (e.g. `EditObsDataDialog.test.js`, `lib/obsDataJson.test.js`).
- **Backend (pytest):** `cd apps/api && pytest -m "not integration"` (unit only, no Myokit required). Tests live in `apps/api/tests/`. Integration tests need Myokit + `circulatory_autogen` on `sys.path`; they skip automatically via the `requires_simulation` fixture (run them with plain `pytest`).

> **Add tests with every change.** Each new feature should ship with frontend and/or backend tests covering it, and each bug fix should add a regression test that fails before the fix and passes after. Match the existing patterns (co-located `*.test.js`, `apps/api/tests/test_*.py`). Recent PRs report **141 frontend + ~79 backend** passing — don't let that regress, and confirm `npm run build` is clean.

Test fixtures (`resources/`):

| Artifact | Role |
|----------|------|
| `resources/BG_MWC_Huang-Peskin_SS.cellml` | Primary test model (CellML 1.1, component `main`; `main/p_o2` is state, `main/alpha_o2` is parameter); upload, simulate and variable-list integration tests |
| `resources/Lotka_Volterra_forced.cellml` | Integration test model (CellML 2.0, component `Lotka_Volterra_module`; params `alpha`,`beta`,`delta`,`gamma`); primary fixture for protocol runs and param slider tests |
| `resources/Lotka_Volterra_obs_data.json` | Test obs_data fixture (1 experiment, 2 constant data_items for `x_max` / `y_max`) |
| `resources/Lotka_Volterra_params_for_id.csv` | Test params fixture (4 rows, vessel `Lotka_Volterra_module`): a CSV, so the tests cover the upload's conversion |
| `resources/*.csv` (e.g. Dash2016, winslow_rw2) | Experimental traces for overlay |
