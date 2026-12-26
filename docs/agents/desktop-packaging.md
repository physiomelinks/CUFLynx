# Desktop packaging (pywebview + PyInstaller)

Agent reference, linked from `CLAUDE.md`. Read the section you need.


**Current shipping model:** one folder per OS, built by `python scripts/package.py`
→ `dist/CUFLynx/CUFLynx[.exe]` (`dist/CUFLynx.app` on macOS), downloaded as one
archive (`--archive`: `.tar.gz` on Linux, `.zip` on Windows and macOS, plus a drag-to-Applications `.dmg` on macOS), published by
`.github/workflows/release.yml` on a `v*` tag. **Not onefile**: a onefile build
unpacks the whole bundle (2.1 GB for the full one) into a temp folder on every
launch and every MPI rank, which was most of a 13.6 s start (T-0315). The spec also
leaves out packages' `tests` and the jax stack only autoemulate's unused `harmonic`
needs (`_JAX_STACK`); see `packaging/README.md`.

**This is deliberately a thin shell, not a second frontend.** `apps/desktop/app.py`
starts the *same* uvicorn + `main:app` and points a pywebview window at
`http://127.0.0.1:<free port>`. It uses **no** pywebview JS bridge and no
`window.pywebview` APIs, so **the web-app path stays first-class** — the intended
future is to drop the shell and serve the same app remotely. Keep it that way:
**never** reach for pywebview APIs from Vue, and never let the frontend assume a
local filesystem/backend. `--browser` runs server-only and opens a normal browser.

**The webview is not a browser, and its backend differs per OS.** pywebview picks
Cocoa/**WKWebView** on macOS, GTK/**WebKitGTK** on Linux and **WebView2** on
Windows, and they do not agree on what the page is allowed to do. Two rules follow,
both learned from shipped bugs (#340, #114):

- **Never open an external URL from script.** Render a real
  `<a target="_blank" rel="noopener">` and let the user click it. pywebview's macOS
  backend forwards a new-window request only when
  `action.navigationType() == WKNavigationTypeLinkActivated` — a genuine link
  click — so a `window.open()` is `WKNavigationTypeOther` and is dropped silently.
  Linux happened to work because the GTK backend keys off the `_blank` frame name
  instead, which is why "Send to PhLynx" worked everywhere except the packaged Mac
  app. `apps/web/src/lib/externalLinks.test.js` pins this as a *source* contract,
  because no DOM-level runner — jsdom, happy-dom, even Playwright's WebKit — models
  the embedder that breaks it.
- **Never download from a `blob:` URL.** Serve the bytes from the API and link to
  that URL (`/api/phlynx/archive/...`, `CalibrationPanel.vue`'s
  `calibratedModelUrl`). The macOS download path cancels the navigation and
  re-fetches with `NSURLSession`, which cannot read `blob:`. Downloads also need
  `webview.settings['ALLOW_DOWNLOADS'] = True`, set in the shell before `start()`;
  pywebview defaults it off, which had silently disabled every download in the
  packaged app on all three platforms.

Setting pywebview *settings* in `apps/desktop/app.py` is shell configuration and
does not breach the no-JS-bridge rule above — the frontend stays untouched.

**What is and isn't bundled.** The app has two execution tiers with different needs:

| Tier | Runs | Deps come from |
|------|------|----------------|
| Live simulation (sliders/plots) | **in-process** (`engine.py` imports CA's `solver_wrappers`) | **bundled**: myokit, libcellml, casadi, numpy, scipy, pandas |
| Calibration / sensitivity / UQ | **subprocess** (`*_runner.py`) | the **user's own Python**, picked in Settings (emcee, SALib, nevergrad, mpi4py…) |

`circulatory_autogen` itself is **not** bundled — it's chosen at runtime (Settings
→ CA dir). When CA becomes pip-installable, add it to the build env and it gets
collected like any other package; no change to this split. (Issue #18.)

**The module library** (`bundled_library.py`): the bundle carries the archive of the
physiome-modules release that libcuflynx pins, so its pin is the only one. The packaged app
puts it in libcuflynx's cache at launch through `library_download.fetch`; never build a path
into that cache here. A libcuflynx that pins another release downloads its own.

**The split is the app's biggest structural flaw, and we want it gone.** The two
tiers do not merely have different *dependencies* — they run in **different Python
interpreters**, and only the subprocess tier honours the one the user picks in
Settings. So "switch Python" only ever switches half the app:

- The interpreter picker is a **half-truth**. Choosing a venv that has `aadc` (or a
  patched CA, or a different numpy) changes calibration/SA/UQ and leaves live
  simulation on the app's own interpreter, which does not have it. That is the
  whole of issue #122's failure mode: the user selected the right environment and
  the live engine kept saying "aadc is not installed".
- The CA dir has the **same asymmetry**. Subprocess runs pick it up on their next
  launch; the in-process engine caches CA's modules after its first simulation, so
  a mid-session switch only fully re-points it after a restart.
- A user editing CA cannot see their edits in the sliders without restarting, only
  in analysis runs.

**Fixed by the simulation worker** — `sim_worker.py` (parent) +
`sim_worker_runner.py` (child), issue #167. Live simulation now runs in the
interpreter chosen in Settings, so one choice governs both tiers.
`_set_analysis_python()` sets `engine.worker_python` alongside the three analysis
managers; there is deliberately no separate setting for it.

Persistent, not per-request: the expensive thing is the model compile, and the
worker holds the same helper/runner caches the engine used to. Changing
interpreter, CA dir, solver, dt or solver_info **restarts** it rather than
reconfiguring it — CA caches its modules on first import, so a mid-life change
could not fully take effect, which is the bug being removed.

Rules it follows, and must keep following:

- **In-process stays the fallback** when no interpreter is chosen — the frozen
  app's default, so a user who never opens Settings sees no change.
- **The worker is skipped when the chosen interpreter is the environment already
  running**, because it would cost a process and a compile and change nothing
  importable. "Same environment" is judged by **`sys.prefix`, never by resolved
  executable path**: a venv's `bin/python` is usually a symlink to its base
  interpreter, so realpath makes a venv look identical to the interpreter it was
  created from — the same mistake that once hid venvs from the picker.
- **A worker that will not start is an error, not a silent fallback.** Running
  somewhere other than where the user asked is precisely the confusion this
  removes.
- Launch through `runtime_paths.runner_command()` + `subprocess_env()`. Never a
  bare `sys.executable` (in a bundle that relaunches the GUI), and never inherit
  the bundle's loader vars (an external Python then imports the bundle's numpy).
- `sim_worker_runner.py` ships as **data** in the `runners/` subdir, because an
  external interpreter executes it as a file — and it must stay free of imports
  from the app, whose modules are frozen into the bundle and unreachable from
  outside it. `_resolve_output_key`, `bind_protocol`, the sub-experiment
  helpers (`_sub_counts`, `_run_protocol_by_sub`, `_subexperiment_outputs`, the
  join) and the CA import resolver (`_ca_import` / `_ca_from`, mirroring
  `ca_imports.py`) are duplicated there for that reason; keep each pair in step,
  or the cost silently depends on whether an interpreter is configured in
  Settings.
- The worker returns the **captured solver output plus a fallback reason**, and
  the parent composes the message through `failure_message` — so the issue #138
  error quality lives in one place rather than on both sides of a pipe.
- **Four verbs** (`configure` / `simulate` / `run_protocol` / `ping`). The failure
  mode for this design is a second API growing beside the first.

Its stderr is mirrored to the server log with a `[sim-worker]` prefix and the tail
is kept, so a worker that dies on `import myokit` says so instead of presenting as
an empty pipe.

**Frozen-app hazards — all fixed; do not regress:**

- **`sys.executable` is the bundle, not a Python.** A naive
  `Popen([sys.executable, runner.py, …])` *relaunches the GUI*. Always go through
  `runtime_paths.default_python()`, which returns `None` when frozen so the caller
  falls back to a user-chosen interpreter. Never reintroduce bare `sys.executable`
  in `calibration.py` / `sensitivity.py` / `uq.py`.
- **`__file__` doesn't point at real files.** Use `runtime_paths.resource_path()` /
  `frontend_dist()`. The `*_runner.py` scripts ship as **data**, not frozen modules,
  because an *external* Python has to execute them as files.
- **Myokit JIT-compiles a CPython extension at run time, inside the frozen
  process.** That drags in things static analysis can't see, all handled in
  `packaging/cuflynx.spec` + `packaging/rthook_myokit.py`:
  - Myokit derives `DIR_CFUNC` from `abspath(dirname(inspect.getfile(...)))`, which
    in a bundle resolves against the **CWD** → `FileNotFoundError: cmodel.h`. The
    runtime hook repoints `DIR_CFUNC` / `DIR_DATA` (they're read at call time).
  - The compile needs **setuptools/distutils command modules** (looked up *by name*,
    so every one must be a hidden import) and **CPython's headers** (`Python.h`),
    which the spec bundles at `include/python<X.Y>`.
  - **Sundials/CVODE headers + libs are bundled** and the hook repoints
    `myokit.SUNDIALS_INC` / `SUNDIALS_LIB`, so users needn't install Sundials.
- **`resources/` is not in the bundle — only what is listed is.** The "Start"
  dialog's examples are served from `resources/`, and nothing collected that dir,
  so the example 404'd with "example model file missing" in the packaged app only
  (issue #180). `apps/api/examples.py` now holds the manifest and the spec imports
  it (`datas += examples.example_datas()`), so route and bundle cannot drift; a
  listed file that is missing fails the *build*. Examples ship as **`.omex`**, not
  loose CellML, because an example is a study — model + obs_data + params_for_id —
  and the frontend loads it through the existing archive path.
- **A C compiler cannot be bundled away — but only the compiling cellml solvers need one.**
  Of CA's solver wrappers, `myokit_helper.py` (CVODE_myokit) and `batched_c_helper.py`
  (BE_batched_c, which also needs **CMake**) compile each model at run time;
  `python` (scipy `solve_ivp`) and `casadi_python` (`casadi_integrator`) are
  compiler-free and both are verified working in the frozen app. So a missing
  compiler is a **warning, not an error**: `compiler_check.py` detects it,
  `GET /api/config` returns `cpp_compiler: {present, hint, affects, alternatives,
  unavailable_solvers}`, and `App.vue` shows a `warn` banner naming the backends that
  still work. Don't regress this to an error. BE_batched_c is instead **withheld from
  the solver menu** when CMake or the compiler is missing (`unavailable_solvers`, read
  by `solver_options`), and Settings says why. `scripts/install.py` shares the
  detection — keep it in one place.
- **BE_batched_c reads `MaximumStep` and `MaximumNumberOfSteps` differently from CVODE**
  (no step cap by default; a step budget per block over the whole run), so CVODE's
  defaults — CA's ProtocolRunner's 0.001/5000, its parser's 5000, the runners' 1e-4 —
  must never reach it: `solver_info_defaults.py` puts the solver's own declared
  defaults under the settings first, in the engine (`run_solver_info`, which also adds
  its `build_dir` under the user cache) and in every runner. Its build-cache key is a
  digest of two of libcuflynx's own source files, which is why the spec collects
  those as data (`_SOURCES_READ_AT_RUN_TIME`).

- **The browser fallback must still end the process.** A Linux build has no
  GTK/Qt bindings, so pywebview cannot open a window and the shell opens the
  system browser instead. Closing a tab ends no process and a file-manager launch
  has no terminal to Ctrl+C, so the shell must stop itself, or the server would
  live until logout. Tabs report through
  `/api/presence/{beat,leave}` (`lib/presence.js` → `apps/api/presence.py`) and
  `wait_until_abandoned` stops the server once the last one has gone. Never wait
  on an Event nothing sets (`test_no_browser_mode_waits_forever` checks). Keep
  `stale_after` above Chrome's one-run-a-minute throttle for hidden tabs, or a
  backgrounded tab reads as closed.

**`POST /api/config` semantics — `ca_dir` omitted means "leave unchanged".** It is
`str | None = None`; only an explicit `""` resets to the default. This is load-
bearing: the Settings popup saves solver choices with a payload that carries no
`ca_dir`, and when omission meant "reset", **every solver change silently wiped the
CA directory**. From source that was invisible (the default is the sibling clone,
which is correct on a dev box); in the packaged app there is no sibling, so CA was
lost and the non-Myokit backends died with `No module named 'generators'`. Relatedly,
`engine._circulatory_autogen_src()` returns `""` when frozen and unconfigured rather
than guessing a sibling (which produced `/circulatory_autogen`).

**Settings persist** (`settings_store.py` → user config dir; `CUFLYNX_CONFIG_DIR`
overrides, and the test suite points it at a tmp dir). `ca_dir` and `python_path`
*must* persist: the frozen app has no sibling CA checkout and no default
interpreter, so without this the user reconfigures on every launch.
