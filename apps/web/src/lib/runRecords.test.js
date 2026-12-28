import { describe, it, expect } from 'vitest'
import { ref } from 'vue'
import { runRecords } from './runRecords'

const blank = () => ({ state: 'idle', error: '', value: null })

describe('runRecords (#831, #836, #739)', () => {
  it('shows and writes the job while its run is saved as no step', () => {
    const rec = runRecords(blank)
    const { value } = rec.fields(['value'])
    rec.job.value = 1
    rec.showWhen(ref(false))
    expect(value.value).toBe(1)
    value.value = 2
    expect(rec.job.value).toBe(2)
  })

  it("keeps a step's run in its own record, shown only where showWhen says", () => {
    const rec = runRecords(blank)
    const { value } = rec.fields(['value'])
    const shown = ref(true)
    rec.showWhen(shown)
    rec.saveAs({ step: 's1', workflow: '/w.json', step_dir: '/d' })
    expect(rec.studyStep.value).toEqual({ step: 's1', workflow: '/w.json' })
    rec.job.value = 'run'
    rec.job.state = 'done'
    value.value = 'disk'
    expect(value.value).toBe('run')
    shown.value = false
    expect(value.value).toBe('disk')
    expect(rec.state.value).toBe('done')
    expect(rec.shownState.value).toBe('idle')
    rec.reset()
    expect(value.value).toBeNull()
    shown.value = true
    expect(value.value).toBe('run')
  })

  it('drops a job with no other record on reset unless it is running', () => {
    const rec = runRecords(blank)
    rec.job.state = 'running'
    rec.job.value = 1
    expect(rec.reset()).toBe(false)
    expect(rec.job.value).toBe(1)
    rec.job.state = 'done'
    expect(rec.reset()).toBe(true)
    expect(rec.job.value).toBeNull()
  })

  it("names a step's workflow by its real path", () => {
    const rec = runRecords(blank)
    rec.saveAs({ step: 's1', workflow: '/link/w.json', real_workflow: '/p/w.json' })
    expect(rec.studyStep.value).toEqual({ step: 's1', workflow: '/p/w.json' })
  })

  it("drops a finished step's run for a newer one, never one running or saved as no step", () => {
    const rec = runRecords(blank)
    rec.job.state = 'done'
    expect(rec.dropRun()).toBe(false)
    rec.saveAs({ step: 's1', workflow: '/w.json' })
    rec.job.state = 'running'
    expect(rec.dropRun()).toBe(false)
    rec.job.state = 'done'
    rec.job.value = 'run'
    expect(rec.dropRun()).toBe(true)
    expect([rec.studyStep.value, rec.job.value, rec.runShown.value]).toEqual([null, null, true])
  })
})
