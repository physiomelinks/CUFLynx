const TICKS = 'onmessage = (e) => setInterval(() => postMessage(0), e.data)'

/**
 * Call `onTick` every `ms`, also while the tab is hidden: a browser runs a hidden page's own
 * timers about once a minute, but not a worker's. Returns a function that stops it.
 */
export function startTicker(ms, onTick) {
  try {
    const source = URL.createObjectURL(new Blob([TICKS], { type: 'text/javascript' }))
    const worker = new Worker(source)
    worker.onmessage = () => onTick()
    worker.postMessage(ms)
    return () => {
      worker.terminate()
      URL.revokeObjectURL(source)
    }
  } catch {
    const timer = setInterval(onTick, ms) // no workers here
    return () => clearInterval(timer)
  }
}
