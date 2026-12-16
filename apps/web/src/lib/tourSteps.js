/**
 * The guided tour's step list: pure data plus two pure DOM predicates.
 *
 * `App.vue` wires this generically -- it hands the list and a `ctx` of getters
 * to `TourOverlay.vue` and never grows a `switch` over step ids. The overlay
 * *observes*: there is deliberately no `action`/`prep` field, so "wait for the
 * user to do the thing" is structural rather than a convention someone forgets.
 *
 * Step shape (only `id`, `target`, `text` and `side` are required):
 *   {
 *     id:        'obs-edit',                   // stable; the tests key off it
 *     target:    '[data-testid="obs-edit"]',   // ALWAYS a data-testid selector
 *     title:     'Observed data',              // optional heading
 *     text:      '…',
 *     side:      'left',                       // top | right | bottom | left
 *     advanceOn: { target, event },            // delegated listener; target
 *                                              //   defaults to step.target
 *     waitFor:   (ctx) => boolean,             // polled every 200 ms
 *     when:      (ctx) => boolean,             // false => step is skipped
 *   }
 *
 * **`target` is always a `data-testid` selector** -- never a class or a tag.
 * The testids are the anchors the rest of the suite already asserts on, and
 * `tourSteps.test.js` reads every `.vue` under `src/` to prove each one still
 * exists. A class selector would make the tour silently drift instead.
 *
 * A step needs no "is that tab open?" bookkeeping: the overlay skips any step
 * whose anchor is missing, `visibility: hidden`, or has a 0x0 rect -- which is
 * exactly what an inactive `v-show` pane's contents have.
 *
 * ---------------------------------------------------------------------------
 * Renumbering
 * ---------------------------------------------------------------------------
 * The list the user wrote had 28 entries and was renumbered into a clean 1..37,
 * then grew to 41: a Progress step before the closing one, two export steps
 * after it (pipeline-to-python, plotting script), and a Priors step split out of
 * the min/max one, since the two answer different questions.
 * `5.1`-`5.4` became 6-10: the gear plus three Settings popups, plus a dedicated
 * *close Settings* step so the tour is never left pointing at UI sitting behind
 * a modal. The duplicated `14`/`15` (save obs_data, edit params_for_id) became
 * 22-23. Each analysis section gained an explicit "click the tab" step, because
 * those panes are `v-show`n and the tour has to *ask* the user to open what it
 * is about to describe -- it cannot open it itself. **Nothing the user listed
 * was dropped.**
 *
 * Mapping: user 1-4 -> 1-4 · 5 -> 5 · 5.1 -> 6 · 5.2 -> 7 · 5.3-5.4 -> 8-9
 * (+10 close) · 6 -> 11 · 7 -> 12 · 8 -> 13 · 9,10 -> 14,15 · 11,12,13 ->
 * 16,17,18 · 14,15 (user-defined ops) -> 19,20,21 · 14dup -> 22 · 15dup -> 23 ·
 * 16,17,18 -> 24,25,26 · 19 -> 27 · 20 -> 28 · 21 -> 29 · 22 -> 30 · 23,24 ->
 * 31,32 · 25,26 -> 33,34 · 27,28 -> 35,36 · +37 progress · +38 analysis ·
 * +39,40 the two exports · +ia-tab, ia-run for the Identifiability tab (43).
 */

/** Is an anchor on the page right now? Queries `document`, not `#app`: every
 *  PrimeVue dialog is portalled to `document.body`, outside the app root. */
export const present = (sel) => !!document.querySelector(sel)

/** The inverse, spelled out so a step reads as "wait until it is gone". */
export const gone = (sel) => !document.querySelector(sel)

const START_DIALOG = '[data-testid="start-dialog"]'
const EDIT_OBS = '[data-testid="edit-obs"]'
const EDIT_PARAMS = '[data-testid="edit-params"]'
const EDIT_OP_FUNCS = '[data-testid="edit-op-funcs"]'

export const TOUR_STEPS = Object.freeze([
  /* ---------------------------------------------------------------- *
   * 1-5  Getting a model
   * ---------------------------------------------------------------- */
  {
    id: 'create',
    target: '[data-testid="start-edit"]',
    side: 'left',
    title: 'Start with a model',
    text: 'Everything here hangs off a model. Click Create to see the ways to get one.',
    // With a model already loaded this button reads "Edit source" and does
    // something else entirely, so 1 guards itself -- and 2-5 evaporate with it,
    // because the Start dialog they live in never opens.
    when: (ctx) => !ctx.hasModel(),
    advanceOn: { event: 'click' },
    waitFor: () => present(START_DIALOG),
  },
  {
    id: 'phlynx',
    target: '[data-testid="start-build-your-own"]',
    side: 'right',
    title: 'Build your own',
    text: 'ODE models can be built in PhLynx, the model builder. It opens in a browser tab; the CellML it gives you is dropped back onto the model box.',
  },
  {
    id: 'pmr',
    target: '[data-testid="start-pmr"]',
    side: 'right',
    title: 'Published models',
    text: 'Look for models to try out here. The Physiome Model Repository holds curated CellML — download one and drop it on the model box.',
  },
  {
    id: 'external',
    target: '[data-testid="start-external-python"]',
    side: 'right',
    title: 'External models',
    text: 'A PDE, an ODE with its own special solver — anything you already solve and want to calibrate, as long as Python can call it. Drop a .py with SIM_HELPER = MyClass at the bottom. The External Python tutorial has the whole contract.',
  },
  {
    id: 'example',
    target: '[data-testid="start-example-3compartment"]',
    side: 'right',
    text: "For now let's start from a model that is already prepared. Click 3-compartment circulation: it is an omex archive, and it brings all three parts of a study in one drop.",
    bullets: [
      'the CellML model itself',
      'its obs_data.json — the protocol, and the data to fit',
      'its params_for_id — which parameters may move, and between what',
    ],
    advanceOn: { event: 'click' },
    waitFor: (ctx) => ctx.hasModel(),
  },

  /* ---------------------------------------------------------------- *
   * 6-10  Settings
   * ---------------------------------------------------------------- */
  {
    id: 'settings-open',
    target: '[data-testid="settings-open"]',
    side: 'bottom',
    title: 'Simulation settings live here',
    text: 'Open the gear.',
    advanceOn: { event: 'click' },
    waitFor: (ctx) => ctx.settingsOpen(),
  },
  {
    id: 'ca-dir',
    target: '[data-testid="ca-browse"]',
    side: 'right',
    title: 'CA dir',
    text: 'Simulations run through libCUFLynx, within the circulatory_autogen repo, and CUFLynx brings its own copy. There is nothing to set up here.\n\nThis box is for development: if you are working on your own circulatory_autogen/libCUFLynx, point this at your checkout and refresh your window so it uses that on next launch.',
  },
  {
    id: 'model-format',
    target: '[data-testid="model-format-select"]',
    side: 'right',
    title: 'Generated model format',
    text: 'This is the backend the model runs through. Changing it regenerates and re-runs the model.',
    bullets: [
      'cellml runs through Myokit CVODE, and needs a C compiler',
      'python is generated code solved by scipy',
      'casadi_python is generated code solved by CasADi, and can give analytic gradients',
    ],
  },
  {
    id: 'solver',
    target: '[data-testid="solver-select"]',
    side: 'right',
    title: 'The solver and its settings',
    // The run window is the protocol's, not Settings' -- there is no pre-time
    // or sim-time control anywhere in the app to describe here.
    text: "Step size, tolerances, the random seed. Each field says what it does when you hover it. Time unit is the unit the protocol's times are in, and it labels the plots' time axis.",
  },
  {
    id: 'settings-close',
    target: '[data-testid="settings-dialog"]',
    side: 'left',
    // Exists purely so the tour is never left pointing at the sliders from
    // behind a modal mask. Either way out closes Settings: the user closes it
    // themselves (waitFor), or they press Next and it closes for them (onNext)
    // -- pressing Next and being walked on to a control behind the mask is the
    // one thing this step must not do.
    text: 'That is the lot. Close Settings to carry on.',
    waitFor: (ctx) => !ctx.settingsOpen(),
    onNext: (ctx) => ctx.closeSettings(),
  },

  /* ---------------------------------------------------------------- *
   * 11-12  The main screen
   * ---------------------------------------------------------------- */
  {
    id: 'sliders',
    target: '[data-testid="control-panel"]',
    side: 'right',
    title: 'Parameters',
    text: 'Here parameters can be changed easily in the model — one slider per row of params_for_id. Move one and the model re-runs. There is no Run button: runs fire on their own whenever a parameter changes.',
  },
  {
    id: 'plots',
    target: '[data-testid="plot-groups"]',
    side: 'left',
    text: 'Outputs of the model are shown here, one panel per plotted variable, with your observed data drawn over it.',
    when: (ctx) => ctx.centerTab() === 'plots',
  },

  /* ---------------------------------------------------------------- *
   * 13-22  obs_data: the protocol and the ground truth
   * ---------------------------------------------------------------- */
  {
    id: 'obs-edit',
    target: '[data-testid="obs-edit"]',
    side: 'left',
    text: 'This is where you edit the experimental protocol and the observable (ground truth) data you calibrate to. Click Edit.',
    advanceOn: { event: 'click' },
    waitFor: () => present(EDIT_OBS),
  },
  {
    id: 'protocol',
    target: '[data-testid="eo-protocol"]',
    side: 'right',
    title: 'The protocol',
    text: 'This sets the pre-simulation time (for example, the time needed to reach a physiological steady state), the simulation times, and the variable inputs the model is put through. One tab per experiment, and several subexperiments per experiment — say 1. baseline, 2. drug application, 3. washout.',
  },
  {
    id: 'protocol-detail',
    target: '[data-testid="eo-protocol"]',
    side: 'right',
    text: 'Each subexperiment has a pre-time (run to settle, not recorded) and a duration. Add a controlled parameter and you can step, pulse or ramp it inside that window — the shape is drawn as you type it. These are the numbers every run uses, so the simulation reproduces your bench protocol rather than some fixed length picked elsewhere.',
  },
  {
    id: 'data-items',
    target: '[data-testid="od-data-items"]',
    side: 'right',
    title: 'data_items contain the desired output features (observables)',
    text: 'Each data item is one number (or one series) the model output features are compared against, and the calibration cost sums the cost of each. Items plotted together, such as the points of an I–V curve, share one row. Import data items from CSV, under the list, adds a whole set of them at once.',
    when: (ctx) => ctx.hasObsData(),
  },
  {
    id: 'data-item-row',
    target: '[data-testid="od-data-row"]',
    side: 'right',
    text: 'On a row of one item: the variable it produces, the measured value, and its std — the uncertainty, which is what weights it in the cost. Then which experiment and subexperiment it came from. A row of several items says how many points it holds and in which experiments.',
  },
  {
    id: 'data-item-detail',
    target: '[data-testid="od-data-row"]',
    side: 'right',
    text: 'The operation turns the simulated trace into that number — max, mean, a series comparison. Open a row with the chevron for its operands, its weight and its cost_type (how the mismatch is scored). A row of several items opens on its table of points, where you can edit them, add one, or import them from a CSV.',
  },
  {
    id: 'custom-funcs',
    target: '[data-testid="eo-add-op-func"]',
    side: 'left',
    text: 'If no built-in operation matches your measurement, write your own. Click Custom funcs.',
    advanceOn: { event: 'click' },
    waitFor: () => present(EDIT_OP_FUNCS),
  },
  {
    id: 'op-funcs-templates',
    target: '[data-testid="of-templates"]',
    side: 'right',
    title: 'User-defined operations',
    text: 'Two kinds of function can be written here.',
    bullets: [
      'an operation reduces a simulated trace to a number',
      'a cost scores a predicted number against an observed one',
    ],
    outro:
      'Start from a template: the plain one, a multi-operand one, one with keyword arguments, a robust cost, a differentiable one.',
  },
  {
    id: 'op-funcs-save',
    target: '[data-testid="of-save"]',
    side: 'right',
    text: 'Edit the Python in the box and Save. It is written to your working dir, as inputs/funcs/<date>/operation_funcs_user.py (each save a new dated version), and travels with the study, so a run stays reproducible. It then appears in the operation list beside the built-ins. Mark it @differentiable if a gradient-based calibration should be allowed to use it.',
    waitFor: () => gone(EDIT_OP_FUNCS),
    onNext: (ctx) => ctx.closeDialog(EDIT_OP_FUNCS),
  },
  {
    id: 'obs-save',
    target: '[data-testid="eo-save"]',
    side: 'right',
    title: 'Save',
    text: 'This writes a new dated obs_data.json and loads it — the plots pick up the new items straight away. Save, or close the dialog, to carry on.',
    waitFor: () => gone(EDIT_OBS),
  },

  /* ---------------------------------------------------------------- *
   * 23-27  params_for_id: which parameters are free
   * ---------------------------------------------------------------- */
  {
    id: 'params-edit',
    target: '[data-testid="params-edit"]',
    side: 'left',
    text: 'Now the other half: which parameters are free, and how far they may move. Click Edit on params_for_id.',
    advanceOn: { event: 'click' },
    waitFor: () => present(EDIT_PARAMS),
  },
  {
    id: 'params-choose',
    // The column head, spanning down through every row's tick box: anchored on
    // one row's Checkbox the ring was a 20px square that sat under the scroll
    // bar's thumb and moved as the list was filtered.
    target: '[data-testid="ep-use-header"]',
    spanAll: '[data-testid="ep-include"]',
    side: 'right',
    text: 'Tick Use for each parameter you want identified.',
    bullets: [
      'every constant in the model is listed — search to find the ones you want',
      'only the ticked ones are included in the set of params to calibrate/vary/emulate',
    ],
  },
  {
    id: 'params-range',
    target: '[data-testid="ep-min"]',
    side: 'right',
    text: 'min / max are the bounds the calibration searches in, and the range a UQ prior spans. These should be your physical/physiologically plausible min/max, for your sensitivity analyses to be valid.',
  },
  {
    id: 'params-prior',
    // The whole Prior column, head included -- same treatment as Use. Both the
    // head and the row selects are `v-if`'d on the backend offering priors, so
    // this step disappears by itself on a backend that offers none, which is
    // exactly what its copy is conditional on.
    target: '[data-testid="ep-prior-header"]',
    spanAll: '[data-testid="ep-prior"]',
    side: 'left',
    title: 'Priors',
    text: 'Where the backend offers priors, pick the distribution here. It is what UQ samples from, and what the min / max above bound.',
  },
  {
    id: 'params-modifier',
    target: '[data-testid="ep-create-modifier"]',
    side: 'right',
    title: 'Modifier functions',
    text: 'These let one identified parameter drive several model constants. Select the rows (the small check box on the left of each), then create a modifier (a scale, an offset, etc.) so the calibration fits the new modifier parameter, which modifies the selected.',
  },
  {
    id: 'params-save',
    target: '[data-testid="ep-save"]',
    side: 'right',
    text: 'Save writes a new dated params_for_id JSON and loads it — the sliders on the left rebuild from it. Save, or close the dialog, to carry on.',
    waitFor: () => gone(EDIT_PARAMS),
  },

  /* ---------------------------------------------------------------- *
   * 29-43  Emulator, identifiability, sensitivity, calibration, UQ, progress,
   *        analysis, export
   *
   * Every pane below is `v-show`n, so each section opens with a step that asks
   * the user to choose it in the analysis tab's menu -- the tour cannot choose it
   * for them. Those steps skip themselves when it is already the open one.
   * ---------------------------------------------------------------- */
  {
    id: 'emulator-tab',
    target: '[data-testid="tab-kind-select"]',
    side: 'right',
    title: 'Surrogate',
    text: 'Choose Surrogate in this menu.',
    when: (ctx) => ctx.leftTab() !== 'emulator',
    waitFor: (ctx) => ctx.leftTab() === 'emulator',
  },
  {
    id: 'emulator-what',
    target: '[data-testid="emu-settings"]',
    side: 'right',
    text: 'An emulator is a cheap stand-in for the model: trained on a sample of runs, it then predicts the observables (set in data_items) in milliseconds instead of seconds/minutes.',
    bullets: [
      'choose how many samples to spend, then press Train',
      'it reports a held-out R² per output — that is how you decide whether to trust it',
      'the emulators are built with autoemulate, which is where the model choices here come from',
      'it is not in the default download: autoemulate pulls in torch, so it ships as a separate with-emulator build',
      'so either take that build, or pip install "autoemulate>=2.1,<3" into the Python chosen in Settings and restart CUFLynx',
      'either way that interpreter has to be Python >=3.10,<3.13, which is autoemulate\'s own pin',
    ],
    link: { href: 'https://www.autoemulate.com/', label: 'autoemulate.com' },
  },
  {
    id: 'emulator-use',
    target: '[data-testid="emu-use-row"]',
    side: 'right',
    // Not gated on ctx.hasEmulator(): the greyed-out state is exactly what the
    // copy explains, so the step is worth seeing before anything is trained.
    text: 'This button makes all other simulations use the created emulator — sensitivity, calibration and UQ evaluate it instead of the solver. It stays greyed out until an emulator has been trained, and the sliders keep using the real solver so you can always see the gap.',
  },
  {
    id: 'ia-tab',
    target: '[data-testid="tab-kind-select"]',
    side: 'right',
    title: 'Identifiability',
    text: 'This answers "which parameters can the data actually fix?", so a calibration fits only those. Choose Identifiability in this menu.',
    when: (ctx) => ctx.leftTab() !== 'ia',
    waitFor: (ctx) => ctx.leftTab() === 'ia',
  },
  {
    id: 'ia-run',
    target: '[data-testid="pr-settings"]',
    side: 'right',
    text: 'Parameter reduction reads a Sobol run (an existing one, or one it runs first with the Sensitivity tab\'s settings) and keeps the parameters that move the data by more than its noise, one per independent direction. "Calibrate these" makes the kept ones the params_for_id the Calibration tab fits.',
    bullets: [
      'pca scales the outputs by their obs_data std, so a parameter whose effect is below the noise is dropped',
      'sobol keeps the n_params with the highest Sobol index',
      'below it, the identifiability analysis checks a best fit: a Laplace approximation, or profile likelihood intervals',
    ],
  },
  {
    id: 'sensitivity-tab',
    target: '[data-testid="tab-kind-select"]',
    side: 'right',
    title: 'Sensitivity',
    text: 'This answers "which parameters actually matter?" before you spend a calibration finding out. Choose Sensitivity in this menu.',
    when: (ctx) => ctx.leftTab() !== 'sensitivity',
    waitFor: (ctx) => ctx.leftTab() === 'sensitivity',
  },
  {
    id: 'sensitivity-run',
    target: '[data-testid="sa-settings"]',
    side: 'right',
    text: 'Pick the method and the sample count, then Run. The result lands in Analysis as a per-output, per-parameter table, and parameters that move nothing are candidates for unticking in params_for_id.\n\nTip: tick Include prediction items to add prediction outputs that have an operation; they give more practical sensitivities than calibrated outputs alone.',
  },
  {
    id: 'calibration-tab',
    target: '[data-testid="tab-kind-select"]',
    side: 'right',
    title: 'Calibration',
    text: 'This fits the ticked parameters to your data_items. Choose Calibration in this menu.',
    when: (ctx) => ctx.leftTab() !== 'calibration',
    waitFor: (ctx) => ctx.leftTab() === 'calibration',
  },
  {
    id: 'calibration-run',
    target: '[data-testid="calib-settings"]',
    side: 'right',
    text: 'Choose the method, the budget and (for the gradient methods) where the gradient comes from, then Run. Progress shows the cost coming down live; when it finishes the best-fit parameters are pushed onto the sliders so you can see the fit.',
  },
  {
    id: 'uq-tab',
    target: '[data-testid="tab-kind-select"]',
    side: 'right',
    title: 'UQ',
    text: 'This goes past a single best fit to the distribution of parameters the data supports. Choose UQ in this menu.',
    when: (ctx) => ctx.leftTab() !== 'uq',
    waitFor: (ctx) => ctx.leftTab() === 'uq',
  },
  {
    id: 'uq-run',
    target: '[data-testid="uq-settings"]',
    side: 'right',
    text: 'Set the chains and samples, then Run. Long runs are what the emulator is for. The posterior and its intervals appear in Analysis.',
  },
  {
    id: 'progress',
    target: '[data-testid="tab-progress"]',
    side: 'bottom',
    title: 'Progress',
    text: 'Watch a calibration or a UQ run here while it goes: the cost coming down, and the parameters moving, sample by sample.',
  },
  {
    id: 'analysis',
    target: '[data-testid="tab-analysis"]',
    side: 'bottom',
    title: 'Analysis',
    text: 'This collects the results of all three.',
  },
  {
    id: 'export-pipeline',
    target: '[data-testid="export-pipeline"]',
    side: 'left',
    title: 'Export pipeline to python',
    text: 'To keep this flexible we never want you to be restricted by this GUI. If you need to do something else, export to python and run there — but please let us know in a GitHub issue what else you would like in CUFLynx, so we can keep improving system understanding through interactive calibration and keep pipelines reproducible.',
  },
  {
    id: 'export-plotting',
    target: '[data-testid="export-plotting"]',
    side: 'left',
    title: 'Export python plotting script',
    text: "If you want paper- or presentation-worthy plots, edit the exported plotting script. It starts from basic plots of every output the pipeline you just ran generated.\n\nThat's the tour — press the Tutorial button any time to run it again.",
  },
])
