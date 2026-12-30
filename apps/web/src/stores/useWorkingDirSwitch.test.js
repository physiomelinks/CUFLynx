import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'

vi.mock('../lib/api', () => ({
  openNewWindow: vi.fn(),
  errorMessage: (e) => e?.response?.data?.detail ?? String(e),
}))

import { openNewWindow } from '../lib/api'
import { useWorkingDirSwitch } from './useWorkingDirSwitch'

function setup(dir = '/a') {
  const workingDir = ref(dir)
  const wf = { running: ref(false), cancel: vi.fn().mockResolvedValue(), followWorkingDir: vi.fn() }
  return { workingDir, wf, s: useWorkingDirSwitch(workingDir, wf) }
}

async function startRun(wf) {
  wf.running.value = true
  await nextTick()
}

describe('a new working dir while a workflow runs', () => {
  beforeEach(() => vi.clearAllMocks())

  it('switches at once when nothing runs, or the run is in that working dir', async () => {
    const { wf, s } = setup()
    s.follow('/b')
    expect(wf.followWorkingDir).toHaveBeenLastCalledWith('/b', '', false)
    await startRun(wf)
    s.follow('/a')
    expect(wf.followWorkingDir).toHaveBeenLastCalledWith('/a', '', false)
    expect(s.ask.value).toBeNull()
  })

  it('asks; Cancel and switch stops the run, then switches', async () => {
    const { workingDir, wf, s } = setup()
    await startRun(wf)
    workingDir.value = '/b'
    s.follow('/b')
    expect(s.ask.value).toEqual({ from: '/a', to: '/b' })
    expect(wf.followWorkingDir).not.toHaveBeenCalled()
    await s.cancelAndSwitch()
    expect(wf.cancel).toHaveBeenCalled()
    expect(wf.followWorkingDir).toHaveBeenCalledWith('/b', '', false)
    expect(s.ask.value).toBeNull()
  })

  it('New window opens the new working dir on a second server; this one keeps the run', async () => {
    const { workingDir, wf, s } = setup()
    await startRun(wf)
    workingDir.value = '/b'
    s.follow('/b')
    openNewWindow.mockResolvedValueOnce({ url: 'http://127.0.0.1:40123/?working_dir=%2Fb' })
    await s.newWindow()
    expect(openNewWindow).toHaveBeenCalledWith('/b')
    expect(s.window.value.url).toBe('http://127.0.0.1:40123/?working_dir=%2Fb')
    expect(workingDir.value).toBe('/a')
    expect(wf.cancel).not.toHaveBeenCalled()
    s.close()
    expect(s.ask.value).toBeNull()
    expect(workingDir.value).toBe('/a')
  })

  it('a window that cannot start says why; closing keeps this working dir', async () => {
    const { workingDir, wf, s } = setup()
    await startRun(wf)
    workingDir.value = '/b'
    s.follow('/b')
    openNewWindow.mockRejectedValueOnce({ response: { data: { detail: 'server stopped' } } })
    await s.newWindow()
    expect(s.window.value).toEqual({ url: '', starting: false, error: 'server stopped' })
    s.close()
    expect(workingDir.value).toBe('/a')
    expect(wf.followWorkingDir).not.toHaveBeenCalled()
  })
})

describe('a new working dir that would close a workflow the user opened (#689)', () => {
  beforeEach(() => vi.clearAllMocks())

  const WOULD = { to: '/b', name: 'study', results: '/tmp/cuflynx_uploads/run', study_workflow: null }

  it('asks, then brings the workflow into the new working dir', async () => {
    const { wf, s } = setup()
    wf.followWorkingDir.mockResolvedValueOnce({ loaded: true, would_close: WOULD })
    await s.follow('/b')
    expect(s.closing.value).toEqual(WOULD)
    wf.followWorkingDir.mockResolvedValueOnce({ loaded: true, path: '/b/inputs/workflows/study/x/w.json' })
    await s.bring()
    expect(wf.followWorkingDir).toHaveBeenLastCalledWith('/b', 'bring', false)
    expect(s.closing.value).toBeNull()
  })

  it('closes one only carried over a page reload without asking, if a working dir keeps it', async () => {
    const { wf, s } = setup()
    wf.carriedOver = () => true
    wf.followWorkingDir.mockResolvedValueOnce({ loaded: true, would_close: { ...WOULD, opened_in: '/a' } })
    await s.follow('/b')
    expect(wf.followWorkingDir).toHaveBeenLastCalledWith('/b', 'close')
    expect(s.closing.value).toBeNull()
    // opened with no working dir: closing would lose it, so it still asks
    wf.followWorkingDir.mockResolvedValueOnce({ loaded: true, would_close: { ...WOULD, opened_in: null } })
    await s.follow('/b')
    expect(s.closing.value).toMatchObject({ opened_in: null })
  })

  it('Close it closes the workflow', async () => {
    const { wf, s } = setup()
    wf.followWorkingDir.mockResolvedValueOnce({ loaded: true, would_close: WOULD })
    await s.follow('/b')
    wf.followWorkingDir.mockResolvedValueOnce({ loaded: false })
    await s.closeIt()
    expect(wf.followWorkingDir).toHaveBeenLastCalledWith('/b', 'close', false)
    expect(s.closing.value).toBeNull()
  })

  it('asks nothing when the server keeps or closes the workflow itself', async () => {
    const { wf, s } = setup()
    wf.followWorkingDir.mockResolvedValueOnce({ loaded: true })
    await s.follow('/b')
    expect(s.closing.value).toBeNull()
  })

  it('drops the question when another workflow opens, so its Close cannot close that one', async () => {
    const { wf } = setup()
    wf.described = ref({ loaded: true, path: '/elsewhere/old.json' })
    const sw = useWorkingDirSwitch(ref('/a'), wf)
    wf.followWorkingDir.mockResolvedValueOnce({ loaded: true, would_close: WOULD })
    await sw.follow('/b')
    expect(sw.closing.value).toEqual(WOULD)
    wf.described.value = { loaded: true, path: '/elsewhere/old.json', status: {} }
    expect(sw.closing.value).toEqual(WOULD)
    wf.described.value = { loaded: true, path: '/copies/heat1d.json' }
    expect(sw.closing.value).toBeNull()
  })
})
