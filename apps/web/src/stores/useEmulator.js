import { emulatorPredictionFlags } from '../lib/obsDataJson'
import { computed, ref, watch } from 'vue'
import {
  cancelEmulatorTraining,
  getEmulatorInfo,
  getEmulatorStatus,
  startEmulatorTraining,
} from '../lib/api'

/**
 * Drives emulator training and holds the trained emulator's metadata (CA #333).
 *
 * Shaped like useSensitivity — start, poll, streamed log — with one difference
 * that matters: a trained emulator **outlives the job**. It is a file in the
 * working dir, so the panel loads whatever is already there on open
 * (`refresh`) rather than showing nothing until the user trains one in this
 * session. That is also what makes an emulator trained by circulatory_autogen's
 * own script usable from the GUI.
 *
 * `useEmulator` (the tick box) is held here rather than in the panel because it
 * governs the *other* tabs: sensitivity, calibration and UQ read it when they
 * build their run settings, and the parameter sliders read it to decide whether
 * to draw the emulator's prediction beside the model's.
 */
export function useEmulator(options = {}) {
  const intervalMs = options.intervalMs ?? 1000
  const state = ref('idle') // idle | running | done | error | cancelled
  const lines = ref([])
  const error = ref('')
  /** CA's progress.json of the running (or last) training (CA #702), or null. */
  const progress = ref(null)

  /** CA's emulator_metadata.json for the trained emulator, or null. */
  const metadata = ref(null)
  /**
   * CA's held-out points for it: {theta, y_true, y_pred, residual, labels}.
   * Null on an emulator trained before circulatory_autogen saved them -- which
   * is why the Analysis view distinguishes "no emulator" from "no points".
   */
  const errorPoints = ref(null)
  const emulatorDir = ref('')
  /**
   * Whether `emulator_settings.reuse_samples` has anything to reuse: CA needs
   * the saved training samples *as well as* the metadata, and refuses the run
   * when either is missing. Its own flag rather than `trained`, because a bundle
   * from a circulatory_autogen that predates the saved samples is a perfectly
   * usable emulator with nothing to refit.
   */
  const reusable = ref(false)
  /**
   * Every bundle this study could be read with, best-first: `{dir, name,
   * model_name, worst_r2, median_r2, num_features, num_samples, reusable}`.
   *
   * Normally one, and then there is nothing to choose. A study that fits one
   * design with several emulator families -- the same simulations under RBF, an
   * MLP and a forest -- has several, and without a choice the backend falls back
   * to whichever was written last. That is a coin toss dressed as an answer, so
   * the list is surfaced and the user picks.
   */
  const choices = ref([])
  /**
   * The bundle the user picked, or '' for "let the backend decide".
   *
   * Held here rather than on the server because it is a view preference, not a
   * property of the study: two windows on the same outputs directory may
   * reasonably be looking at different emulators. It is sent with every run so
   * the analysis evaluates the emulator on screen and not another one.
   */
  const selectedDir = ref('')
  /** Whether the reported bundle is the user's pick rather than a fallback. */
  const chosen = ref(false)
  /** The tick box: evaluate the emulator in SA / calibration / UQ. */
  const useEmulator = ref(false)

  let jobId = null
  let offset = 0
  let timer = null

  /** True once there is an emulator to use. */
  const trained = computed(() => metadata.value != null)
  const running = computed(() => state.value === 'running')

  /** The worst held-out R2 across features — the number that decides trust. */
  const worstR2 = computed(() => metadata.value?.worst_r2 ?? null)

  /** Per-feature rows for the panel's table. */
  const features = computed(() => {
    const meta = metadata.value
    if (!meta) return []
    const prediction = emulatorPredictionFlags(meta)
    return (meta.feature_labels ?? []).map((label, i) => ({
      label,
      r2: meta.feature_r2?.[i] ?? null,
      rmse: meta.feature_rmse?.[i] ?? null,
      // a prediction feature (emulator_settings.include_prediction_items)
      prediction: prediction[i],
    }))
  })

  /**
   * The emulator can only be *used* when one has been trained. Ticking the box
   * with nothing trained would put every downstream run into a state CA refuses,
   * so the box unticks itself rather than the run failing later.
   */
  const canUse = computed(() => trained.value)

  /**
   * Emulator only (#361): moving a slider redraws the emulator's features and does not run the model. Off
   * whenever no emulator is trained, since there would then be nothing to draw.
   */
  const emulatorOnly = ref(false)
  watch(trained, (t) => {
    if (!t) emulatorOnly.value = false
  })

  async function refresh(modelId, configWorkingDir = '') {
    if (!modelId) return
    try {
      const info = await getEmulatorInfo(modelId, configWorkingDir, selectedDir.value)
      emulatorDir.value = info.emulator_dir ?? ''
      metadata.value = info.metadata ?? null
      errorPoints.value = info.error_points ?? null
      reusable.value = info.reusable === true
      choices.value = info.choices ?? []
      chosen.value = info.chosen === true
      // A selection that no longer names one of the choices is dropped rather than
      // kept and quietly ignored: the study may have been retrained into different
      // directories, and a stale pick would leave the panel claiming a choice while
      // the backend served the default.
      if (selectedDir.value && !chosen.value) selectedDir.value = ''
      if (!metadata.value) useEmulator.value = false
    } catch (e) {
      // Not an error state for the panel: no emulator is the normal start.
      metadata.value = null
      reusable.value = false
      choices.value = []
      chosen.value = false
    }
  }

  /**
   * Pick a bundle and reload from it. Passing '' returns to the default.
   *
   * The reload is the point: metadata, held-out points and reusability all belong
   * to one bundle, and leaving any of them from the previous pick on screen would
   * describe an emulator that is not the one selected.
   */
  async function select(dir, modelId, configWorkingDir = '') {
    selectedDir.value = dir || ''
    await refresh(modelId, configWorkingDir)
  }

  function reset() {
    if (timer) clearTimeout(timer)
    timer = null
    jobId = null
    offset = 0
    state.value = 'idle'
    lines.value = []
    error.value = ''
    progress.value = null
  }

  async function train(modelId, settings) {
    reset()
    state.value = 'running'
    try {
      const { job_id } = await startEmulatorTraining(modelId, settings)
      jobId = job_id
      await poll(modelId, settings?.working_dir ?? '')
    } catch (e) {
      state.value = 'error'
      error.value = e?.response?.data?.detail || String(e)
    }
  }

  async function poll(modelId, configWorkingDir) {
    if (!jobId) return
    try {
      const s = await getEmulatorStatus(jobId, offset)
      if (s.lines?.length) {
        lines.value = lines.value.concat(s.lines)
        offset = s.next_offset
      }
      state.value = s.state
      progress.value = s.progress ?? null
      if (s.state === 'running') {
        timer = setTimeout(() => poll(modelId, configWorkingDir), intervalMs)
      } else {
        if (s.state === 'done' && s.metadata) {
          metadata.value = s.metadata
          emulatorDir.value = s.metadata.dir ?? emulatorDir.value
          // The points are not on the job status (they are a file, and a large
          // one); re-read them so the Analysis view has the new run's, not the
          // previous emulator's.
          await refresh(modelId, configWorkingDir)
        } else {
          // A failed training leaves whatever was there before: an older
          // emulator is still a real emulator, and silently forgetting it
          // would be worse than leaving it with its own (older) scores shown.
          await refresh(modelId, configWorkingDir)
        }
        error.value = s.error || ''
      }
    } catch (e) {
      state.value = 'error'
      error.value = e?.response?.data?.detail || String(e)
    }
  }

  async function cancel() {
    if (timer) clearTimeout(timer)
    timer = null
    if (jobId) {
      try {
        await cancelEmulatorTraining(jobId)
        // the last word on how far it got: its progress now reads stopped
        progress.value = (await getEmulatorStatus(jobId, offset)).progress ?? null
      } catch {
        /* best effort */
      }
      state.value = 'cancelled'
    }
  }

  return {
    state,
    lines,
    error,
    progress,
    running,
    metadata,
    errorPoints,
    emulatorDir,
    features,
    worstR2,
    trained,
    reusable,
    choices,
    selectedDir,
    chosen,
    canUse,
    useEmulator,
    emulatorOnly,
    refresh,
    select,
    train,
    cancel,
    reset,
  }
}
