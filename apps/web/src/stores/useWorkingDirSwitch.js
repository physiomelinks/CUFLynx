/**
 * A workflow runs in the working dir it started in. A new working dir while it runs asks
 * (WorkingDirSwitchDialog) whether to cancel the run and switch, or to open the new working
 * dir in a new window (a second CUFLynx server, `openNewWindow`) and keep this one.
 *
 * `workingDir`: the working dir ref (its field changes on every keystroke, so the asking is
 * done by `follow`, which App calls where it would switch the workflow); `wf`: the workflow
 * store (`running`, `cancel`, `followWorkingDir`).
 */
import { ref, watch } from 'vue'
import { errorMessage, openNewWindow } from '../lib/api'

export function useWorkingDirSwitch(workingDir, wf) {
  const runDir = ref('')
  // {from, to} while asking, else null
  const ask = ref(null)
  // the new window: {url, starting, error}
  const window = ref({ url: '', starting: false, error: '' })

  watch(() => wf.running.value, (on) => {
    if (on) runDir.value = (workingDir.value || '').trim()
  }, { immediate: true })

  /** Switch the workflow to `dir`, unless that has to be asked first. */
  function follow(dir) {
    if (wf.running.value && runDir.value && dir !== runDir.value) {
      ask.value = { from: runDir.value, to: dir }
      window.value = { url: '', starting: false, error: '' }
      return
    }
    wf.followWorkingDir(dir)
  }

  async function cancelAndSwitch() {
    const to = ask.value?.to
    ask.value = null
    await wf.cancel()
    if (to) wf.followWorkingDir(to)
  }

  async function newWindow() {
    const asked = ask.value
    if (!asked) return
    window.value = { url: '', starting: true, error: '' }
    try {
      const { url } = await openNewWindow(asked.to)
      window.value = { url, starting: false, error: '' }
      workingDir.value = asked.from
    } catch (e) {
      window.value = { url: '', starting: false, error: errorMessage(e) }
    }
  }

  /** Close the question: this window keeps the run's working dir. */
  function close() {
    if (ask.value) workingDir.value = ask.value.from
    ask.value = null
  }

  return { ask, window, follow, cancelAndSwitch, newWindow, close }
}
