# Exchange with PhLynx and `cuflynx://` links

Agent reference, linked from `CLAUDE.md`. Read the section you need.

**Exchange with PhLynx** (`apps/api/omex_import.py` + `omex_export.py`, #287/#290).
A study travels between the two apps as a **COMBINE archive**, and the contract is
asymmetric: CUFLynx owns the model's constants and **nothing else in the archive**.
So `unpack` returns every member and the parsed manifest — not just the four roles
it understands — and `build_archive` copies them all back byte-for-byte with exactly
two exceptions: the model CellML (flattened, with the chosen values substituted;
a modular model keeps its own text and imports, see below) and
params_for_id (refreshed from the study, so range/selection edits travel). **obs_data
is never replaced** — verbatim when the archive has one, *added* only when it does
not. PhLynx's `flow.json` / `changes.json` / `module_config.json` / SED-ML /
`simulation.json` are never parsed, authored or mutated; whichever arrived is exactly
what leaves, and none is invented when absent (#287 has not settled which editor-state
file is authoritative, and this is what keeps CUFLynx from having to care).

The third CUFLynx-owned part is the **study**: `build_archive(study=, funcs=)` writes
the same study manifest CA writes beside results — `<prefix>_cuflynx_study.json`,
format `application/x.vnd.cuflynx-study+json` (`study_manifest.OMEX_FORMAT`) — with
its paths pointing at archive members, `solver_info`, and the user funcs under
`user_funcs/`; runs/sensitivity/emulator/study_dir and a manifest's `workflow` block
are dropped (they are one machine's directories), and `workflow` names the packed
workflow (`workflow/calibration_workflow.json`) when the archive has one. Being ours, it and the funcs are *replaced* on each send. On import,
`_apply_archive_study` adopts `solver_info` and writes the funcs to
`<working dir>/inputs/funcs/`, keeping a differing existing file as
`*.before_import_<stamp>.py`. One vocabulary for both: `study_manifest.KEYS`; the OMEX
role names (`cellml`/`obs`/`params`) stay internal to `omex_import`.

Three traps:

- **Classify JSON members by manifest format and content, never by "leftover
  `.json`".** A PhLynx archive ships `simulation.json` declared as plain
  `application/json` — the same format a real obs_data carries — so the manifest
  alone cannot separate them; `_looks_like_obs_data` sniffs for an obs_data (a bare
  list too, so `parse_obs_data` can refuse it naming `cuflynx-upgrade`). Upstream is explicit that `flow.json` may be
  **renamed**, so its format specifier (`application/x.vnd.phlynx-flow+json`) is the
  contract and its name is not. The embedded study manifest is classified the same way
  (`_declared_study`) and taken out of every other pool first, or a prefix containing
  "param" would make it the params_for_id. A params_for_id must be matched against `.json` too:
  CUFLynx stores the canonical JSON form, so without that an archive CUFLynx writes
  is not one CUFLynx can read.
- **The send URL is `${PHLYNX_URL}/?open=omex#<bare base64>`** (`phlynxOpenUrl` in
  `lib/examples.js`). PhLynx has no `phlynx://openFile/` scheme — `useLoadFromUrl`
  reads `?open=<keyword>` and `urlLoaders` registers `omex` — and its `base64ToBlob`
  builds the `data:` URI itself, so a data URI in the fragment arrives
  double-prefixed. One function owns the URL for when that changes.
- **The source archive has to be kept to be returned.** `UPLOAD_DIR/<model_id>.omex`,
  `_ModelRecord.archive_path`, restored by `_get_model`'s disk-recovery path.
  Deliberately **not** in `MODEL_SOURCE_SUFFIXES`: that tuple drives "Edit source",
  which would try to open a zip in the user's text editor.
- **A modular archive is a bundle of paths, not names** (#407). PhLynx's export marks
  `document.sedml` master; `model.cellml` (the SED-ML's `<model source>`) imports
  module files beside it and units from `units/`. `unpack` keys CellMLs by archive
  path and follows a SED-ML master to its model; `cellml_flatten.flatten_bundle`
  writes the bundle at those paths. Writing by basename breaks every `units/` href.
  `resources/phlynx_modular_decay.omex` is PhLynx's own output. **Sending it back**
  writes the values into the archive's own `model.cellml` text (PhLynx keeps every
  value in its `instance_parameters`) and returns the module and units files
  verbatim; a value whose constant lives in a module file comes back `unresolved`
  rather than being written into PhLynx's module. **A folder or a plain zip is the
  same archive** (#524): the CellML box sends a dropped or chosen folder, or several
  files, each named by its path (`lib/droppedFiles.js`), and `/api/models/upload`
  zips them (`omex_import.bundle_zip`, no manifest) into `import_omex_bytes`; a zip
  with no `manifest.xml` and no study manifest but a model file is `omex` to
  `/api/working-dir/zip`. Sent back, such an archive gets a manifest listing every
  member with the model as master.

**A module-library archive opens at its calibrated values**
(`apps/api/library_calibration.py`). physiome-modules ships
`<instance>_calibration.json` (`calibrated_parameters`, `cost`, `method`, `date`)
and `<instance>_calibrated_parameters.csv`. `omex_import` claims both as the
`calibration` role -- by `calibrat` in the name, and a JSON by a
`calibrated_parameters` object -- *before* the params_for_id and obs_data pools
are filled (the CSV's name contains "param"). `import_omex_bytes` writes the values
into the model with `calibrated_cellml.substitute_values` before parsing it, resolving the library's
bare names through the params_for_id rows, so the sliders, the entries'
`initial_value` and a later send all start from them; the response's `calibration`
says so and the UI's notice names the cost. Unmatched names are a warning.

Value substitution goes through `calibrated_cellml.substitute_values` — libcuflynx's
`param_id.calibrated_model.substitute_parameter_values` (the writer a workflow step's
calibrated model and the direct calibrated-model save use), so a send and a saved best
fit produce the same file for the same values (libcuflynx 0.9.0 or later: its writer
puts a value for a PhLynx model into PhLynx's own component). The report names the owning `component/var` per
parameter, which is how the send warns about a value written outside
`parameters` / `parameters_global`: per #287 PhLynx will not read those back.

**A returned study whose workflow runs another model** (`workflow_origin.model_differs`,
`model_difference.py`). PhLynx can return the study's CellML edited and leave the packed
workflow's CellML target as sent, so an import compares the two and adds
`calibration_workflow.model_differs` (`{file, equations, values}`), which the Workflow panel
shows (`workflow-model-differs`), also once that workflow is open. The models are compared as
flattened equations over connected variables in SI units, never as text: PhLynx splits the
file, renames components and starts states from a named constant. The study's step (by
`study_name`) gives the model to compare, else the target, with its parameters file's values; a
value a step gives is left out. A module array is not compared: `offer` reports its changed files.

**Receiving a study from PhLynx** (`apps/api/inbox.py`, #287). PhLynx hands a study
to a *running* CUFLynx by posting the archive to `/api/inbox` on localhost. Four
things about it are load-bearing:

- **Any page may deliver.** Anything running in the user's browser can reach the inbox, and
  the endpoint therefore **stages** rather than imports. The confirmation dialog in
  `FileImport.vue` is the security control — it names the *sending origin*, which
  is the only basis a user has for judging a payload they never asked for — and a
  route that imported on arrival would leave nothing to confirm.
- **The port range is a contract.** `inbox.RECEIVE_PORTS` (8787–8791) is written
  down once and imported by both the API and `apps/desktop/app.py`, which tries
  those ports before falling back to a random one. A browser cannot discover a
  random port, so a range that drifted between the two tiers would leave the app
  listening where PhLynx never looks. Falling back past the range is **not** an
  error: the app works, deliveries just do not, and it says so.
- **`/api/health` names the app.** PhLynx probes the range and checks
  `app == "CUFLynx"` before sending, so it cannot post a study at some unrelated
  service that also answers `/api/health` on 8787.
- **One importer.** `/api/inbox/accept` runs `main.import_omex_bytes`, the same
  body `/api/omex/upload` runs, and returns the same shape — which the frontend
  feeds into the same `applyImportedStudy` the drop path uses. A delivered study
  has to behave exactly like a dropped one, and the way to guarantee that is for
  there to be one function on each side, not two that agree today.

**One-click review** (`apps/api/review_relay.py`, `ReviewRequestDialog.vue`). A button on a review
page (`REVIEW_ORIGINS`) opens its model in the CUFLynx and PhLynx windows already open, with the
CUFLynx server between them:

- `POST /api/review` (`{title, working_dir, workflow, phlynx}`, absolute paths) holds one request; a
  new one replaces it. `GET /api/review?id=` says how each app got on.
- CUFLynx's page polls `GET /api/review/pending` and **always asks** (Q-0638: no setting skips it).
  Load opens the study as the working dir's Load does (`App.vue` `openReview`) and releases the
  archive; Discard refuses both apps. PhLynx learns of a model only after the yes.
- PhLynx's page (`PHLYNX_REVIEW_ORIGINS`) holds `GET /api/review/phlynx?wait=25` open, takes
  `/archive` and reports to `/state`. `window` tells two PhLynx windows apart: the first has it.
- Both pages must answer while hidden, when a page's timers run about once a minute: CUFLynx polls
  from a worker's timer (`lib/ticker.js`), PhLynx with the held request. CUFLynx's page does not
  hold one, since a browser allows six connections to a server and every tab would use one.
- The state names, the ports and `review` in `/api/health` are a contract with PhLynx and the loop
  app: raise `review_relay.PROTOCOL` when they change.

`ALLOWED_ORIGINS` is an explicit list and never `*`: it is the only door into an
API that is otherwise trusted because nothing off-machine can reach it. It only decides
who may *read* an answer, so `_refuse_other_pages` (`main.py`) also refuses (403) every request
another page sends, PhLynx's included, except `OTHER_PAGES_MAY` (any page: `GET /api/health` and
`POST /api/inbox`) and `ORIGIN_MAY` (the one-click review routes, each for its own origins). So a
page cannot accept its own delivery. `TrustedHostMiddleware`
refuses a Host other than `localhost` / `127.0.0.1` (DNS rebinding). Chrome
additionally treats public→private as Private Network Access, so a small
middleware answers its preflight with `Access-Control-Allow-Private-Network` —
and keeps the header from `CORSMiddleware`, which in recent Starlette versions answers 400 to it. That corner of the platform is
moving (Local Network Access will likely add a browser permission prompt), so the
flow's UX is not entirely ours.

**`cuflynx://open?url=<archive URL>` and `?study=<file: URL>` links** (`apps/api/open_link.py`,
`apps/desktop/url_scheme.py`). A page links to an archive by **URL**, never by
content: a scheme handler delivers the link through the OS process-launch path,
where truncation bites in the low thousands of characters. What is load-bearing:

- **A link stages, like a PhLynx delivery.** Any page can launch a `cuflynx://`
  link, so the app fetches the archive (https/http/file only, capped at
  `inbox.MAX_DELIVERY_BYTES`) and puts it in the inbox; the same dialog asks, and
  accept runs `import_omex_bytes`. A `study=` link (a `file:` URL of a study
  manifest or its directory; http(s) refused) stages the manifest as inbox kind
  `study`; accept returns `kind: "study"` and what `POST /api/working-dir/manifest`
  returns, and the UI opens that working dir as a dropped manifest does.
  Exactly one of `url` / `study`. A link that fails is recorded with
  `inbox.report_error` and returned once by `GET /api/inbox` as `error`, which the
  UI shows (`peekInbox` throws with `deliveryFailed`).
- **Single instance by an instance file, not a port.** The shell writes
  `<config dir>/instance.json` (port + random token, 0600) once its server
  answers; a second launch with a link posts it to `/api/open-link` with the token
  in `X-CUFLynx-Token` and exits. The route is off unless the shell set a token,
  and a page cannot read the token, so the app cannot be used to fetch URLs for a
  page. A stale file (nothing answering, or a different token) means start anew.
- **Every platform runs `<exe> --open-url <link>`.** The release is a folder
  per OS (a .app on macOS) with no installer, so the app registers itself per user on a
  frozen launch (`register_if_needed`, redone when the executable moves; skipped for
  an executable under a temp or cache folder, so a test or review build never takes
  the links from the installed app): a
  `.desktop` + `xdg-mime` on Linux, `HKCU\Software\Classes\cuflynx` on Windows,
  and on macOS an AppleScript applet in `~/Applications` whose Info.plist declares
  `CFBundleURLTypes` -- LaunchServices only routes schemes to bundles, and sends the
  URL as an Apple event (`on open location`), which the applet turns into argv.
