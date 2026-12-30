/**
 * A workflow runs in the working dir it started in. A new working dir while it runs asks
 * (WorkingDirSwitchDialog) whether to cancel the run and switch, or to open the new working
 * dir in a new window (a second CUFLynx server, `openNewWindow`) and keep this one.
 *
 * `workingDir`: the working dir ref (its field changes on every keystroke, so the asking is
 * done by `follow`, which App calls where it would switch the workflow); `wf`: the workflow
 * store (`running`, `cancel`, `followWorkingDir`).
 *
 * A workflow the user opened would close in the new working dir: the server leaves it open
 * with `would_close`, and WorkflowBringDialog asks (`closing`) whether to bring it into the
 * new working dir (`bring`) or close it (`closeIt`). One only carried over a page reload and
 * not used since (`wf.carriedOver`) closes without asking, unless it was opened with no
 * working dir (`opened_in`), where nothing else keeps it.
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

  // the server's `would_close` while asking, else null
  const closing = ref(null)
  // Another workflow opened (or this one closed) answers the question: it named the old one,
  // and its buttons act on the open one.
  watch(() => wf.described?.value?.path, () => { closing.value = null }, { flush: 'sync' })

  async function switchTo(dir, action = '', onLoad = false) {
    closing.value = null
    const unused = wf.carriedOver?.()
    const d = await wf.followWorkingDir(dir, action, onLoad)
    if (!d?.would_close) return
    if (unused && d.would_close.opened_in) await wf.followWorkingDir(dir, 'close')
    else closing.value = d.would_close
  }

  /**
   * Switch the workflow to `dir`, unless that has to be asked first. `onLoad`: the page has
   * just loaded, so a workflow that is not `dir`'s own closes (`wf.closedOnLoad`).
   */
  function follow(dir, onLoad = false) {
    if (wf.running.value && runDir.value && dir !== runDir.value) {
      ask.value = { from: runDir.value, to: dir }
      window.value = { url: '', starting: false, error: '' }
      return
    }
    return switchTo(dir, '', onLoad)
  }

  async function cancelAndSwitch() {
    const to = ask.value?.to
    ask.value = null
    await wf.cancel()
    if (to) await switchTo(to)
  }

  /** Copy the open workflow into the new working dir and reopen it there. */
  function bring() {
    return closing.value && switchTo(closing.value.to, 'bring')
  }

  /** Close the open workflow (the new working dir's own workflow opens, if it has one). */
  function closeIt() {
    return closing.value && switchTo(closing.value.to, 'close')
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

  return { ask, window, closing, follow, cancelAndSwitch, newWindow, close, bring, closeIt }
}
