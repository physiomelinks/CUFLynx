import { computed } from 'vue'
import { startUQ, getUQStatus, getUQProgress, getUQPosteriorPredictive, cancelUQ } from '../lib/api'
import { runRecords } from '../lib/runRecords'

/** An empty UQ record: the store's fields, as a run that has not started has them. */
function blank() {
  return {
    state: 'idle', // idle | running | done | error | cancelled
    lines: [],
    method: null, // 'mcmc' | 'laplace'
    // [{ qname, mean, std, q05, q50, q95, bins, counts }, ...]
    params: [],
    // Whether the posterior reproduces the data it was fitted to. null means the
    // run was not scored, which is not the same as scoring badly.
    coverage: null,
    // A Laplace step's draws outside the params_for_id bounds: {count, of}, or null.
    outsideBounds: null,
    posteriorPredictive: null,
    error: '',
    // Set when a result is real but qualified -- a posterior from a cancelled run's partial chain.
    warning: '',
    // The three live views of the chain; null until the run writes its first checkpoint.
    progress: null,
  }
}

/**
 * Drives a UQ job: start, poll status, expose the streamed log, the chain as it grows, and
 * the final per-parameter posterior distributions.
 *
 * The chain is polled on its own slower timer (#244). CA rewrites mcmc_chain.npy every
 * checkpoint, so asking more often than it is written returns the same array again — at the
 * size of a chain, that is the most expensive way to learn nothing.
 *
 * A run saved as a study-workflow step keeps its own record, shown only on that step's tab
 * (lib/runRecords.js, #739).
 */
export function useUQ(options = {}) {
  const intervalMs = options.intervalMs ?? 1000
  // Slower than the log poll: a chain is orders of magnitude bigger than a line of text, and
  // CA only rewrites it every chain_save_every steps anyway.
  const chainIntervalMs = options.chainIntervalMs ?? 4000
  const rec = runRecords(blank)
  const { job, studyStep, runShown, state, shownState, error, running, showWhen } = rec
  const { lines, method, params, coverage, outsideBounds, posteriorPredictive, warning, progress } =
    rec.fields(Object.keys(job).filter((k) => k !== 'state' && k !== 'error'))

  // The run followed; every answer awaited is dropped once it is another (stop(), reset,
  // dropRun, a new start).
  let jobId = null
  let offset = 0
  let timer = null
  let chainTimer = null

  /** Stop following the job's run. */
  function stop() {
    if (timer) clearTimeout(timer)
    if (chainTimer) clearTimeout(chainTimer)
    timer = null
    chainTimer = null
    jobId = null
    offset = 0
  }

  /** Show no run: the other record emptied, or a job not running dropped. */
  function reset() {
    if (rec.reset()) stop()
  }

  /** Drop a finished run saved as a step, for a newer run of that step (a workflow run). */
  function dropRun() {
    if (rec.dropRun()) stop()
  }

  async function start(modelId, settings) {
    stop()
    rec.clear()
    job.state = 'running'
    try {
      const { job_id } = await startUQ(modelId, settings)
      jobId = job_id
      await poll()
      await pollChain()
    } catch (e) {
      job.state = 'error'
      job.error = e?.response?.data?.detail || String(e)
    }
  }

  async function poll() {
    const id = jobId
    if (!id) return
    try {
      const s = await getUQStatus(id, offset)
      if (id !== jobId) return
      rec.saveAs(s.study_step)
      if (s.lines?.length) {
        job.lines = job.lines.concat(s.lines)
        offset = s.next_offset
      }
      job.state = s.state
      if (s.state === 'running') {
        timer = setTimeout(poll, intervalMs)
      } else {
        job.method = s.method
        job.params = s.params ?? []
        job.error = s.error || ''
        job.warning = s.warning || ''
        job.coverage = s.coverage ?? null
        job.outsideBounds = s.outside_bounds ?? null
        // Fetched once, on the way out. It is a whole sweep of the model, so it
        // exists only after the run has finished, and it never changes after.
        await fetchPosteriorPredictive()
        // One last look at the chain now the run has stopped.
        //
        // CA writes the finished chain as the very last thing it does, *after* the poll that
        // saw the run still going -- and with an emulator the whole run can take less time
        // than one chain poll interval, so without this there was nothing to draw at all and
        // the section vanished the moment `running` went false. It also picks up the partial
        // chain of a cancelled or failed run, which is the other half of what CA #418 is for.
        await pollChain()
      }
    } catch (e) {
      if (id !== jobId) return
      job.state = 'error'
      // A 404 means the server no longer knows this job -- it was restarted, or the app is
      // talking to a different one. That is not "the run failed", and reporting it as a bare
      // Axios error sends someone looking for a bug in their model.
      job.error =
        e?.response?.status === 404
          ? 'The server is no longer tracking this run (it was restarted, or replaced). The'
            + ' sampling process may have been stopped with it; any chain it had already'
            + ' written is still in the run directory.'
          : e?.response?.data?.detail || String(e)
    }
  }

  /**
   * Fetch the chain, and keep fetching while the run is going.
   *
   * A failure here is deliberately silent: the chain is a picture of a run that is otherwise
   * fine, and turning "the plot is a few seconds stale" into an error state on the run itself
   * would be a worse trade than showing the previous chain for another tick.
   */
  async function pollChain() {
    const id = jobId
    if (!id) return
    try {
      const p = await getUQProgress(id)
      if (id !== jobId) return
      if (p.steps > 0) job.progress = p
    } catch {
      /* keep the last chain we had */
    }
    // Only keep a timer going while the run is; a finished run is fetched once, by poll().
    if (job.state === 'running') {
      chainTimer = setTimeout(pollChain, chainIntervalMs)
    }
  }

  /**
   * Pick up the posterior the server salvages from a cancelled run's partial chain.
   *
   * The salvage happens when the runner process actually exits, which is after the cancel
   * request returns -- so one immediate poll would usually miss it. A few short retries cover
   * the gap without keeping a timer alive for a run that is over.
   */
  async function collectCancelledResults(attempts = 6, delayMs = 500) {
    const id = jobId
    for (let attempt = 0; attempt < attempts; attempt++) {
      try {
        const s = await getUQStatus(id, offset)
        if (id !== jobId) return
        if (s?.params?.length) {
          job.params = s.params
          job.method = s.method ?? job.method
          job.warning = s.warning || ''
          return
        }
      } catch {
        return
      }
      await new Promise((resolve) => setTimeout(resolve, delayMs))
    }
  }

  async function cancel() {
    if (timer) clearTimeout(timer)
    if (chainTimer) clearTimeout(chainTimer)
    timer = null
    chainTimer = null
    if (jobId) {
      try {
        await cancelUQ(jobId)
      } catch {
        /* best effort */
      }
      job.state = 'cancelled'
      // A cancelled run still has every step it sampled before it stopped.
      await pollChain()
      await collectCancelledResults()
    }
  }

  /**
   * The posterior median as a `{qname: value}` parameter point, or null when the
   * UQ on screen does not carry one.
   *
   * `q50` is the median of the very draws the distribution plots are drawn from,
   * so this is the point those plots mark -- not a separately-fitted one. It is
   * filled the same way for a run finished here and for one read back out of an
   * working dir, so the two behave alike.
   *
   * A parameter whose `q50` is missing or non-finite is dropped rather than
   * written as a zero: a partial median is still a usable point, a fabricated
   * one is not. Null when nothing survives that, so a caller can gate on it.
   */
  const medianParams = computed(() => {
    const out = {}
    for (const entry of params.value || []) {
      if (!entry?.qname) continue
      if (typeof entry.q50 !== 'number' || !Number.isFinite(entry.q50)) continue
      out[entry.qname] = entry.q50
    }
    return Object.keys(out).length ? out : null
  })

  async function fetchPosteriorPredictive() {
    const id = jobId
    if (!id) return
    try {
      const check = await getUQPosteriorPredictive(id)
      if (id === jobId) job.posteriorPredictive = check
    } catch {
      // Not scored is not an error: an older engine has no check to run, and a
      // run that produced a posterior has not failed because it was not graded.
      job.posteriorPredictive = null
    }
  }

  return { state, lines, method, params, medianParams, coverage, outsideBounds,
    posteriorPredictive,
    error, warning, shownState, studyStep, runShown, showWhen, running, progress, start, cancel,
    reset, dropRun }
}
