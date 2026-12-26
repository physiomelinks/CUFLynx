import { describe, it, expect, vi, afterEach } from 'vitest'
import { mount } from '@vue/test-utils'
import StatusBar from './StatusBar.vue'

// Message renders a slot, so stub it transparently rather than installing PrimeVue.
const stubs = {
  Message: { template: '<div class="msg" v-bind="$attrs"><slot /></div>' },
  ProgressSpinner: true,
  Button: {
    props: ['label'],
    emits: ['click'],
    template: '<button v-bind="$attrs" @click="$emit(\'click\')">{{ label }}</button>',
  },
}

const mountBar = (props) => mount(StatusBar, { props, global: { stubs } })

describe('StatusBar', () => {
  it('shows Ready when idle and Done when ok', () => {
    expect(mountBar({ status: 'idle' }).text()).toContain('Ready')
    expect(mountBar({ status: 'ok', lastRunMs: 42 }).text()).toContain('Done')
  })

  it('says what is loading in place of Ready or the last run\'s Done (#585)', () => {
    const idle = mountBar({ status: 'idle', activity: 'Opening enterocyte…' })
    expect(idle.find('[data-testid="status-activity"]').text()).toBe('Opening enterocyte…')
    expect(idle.text()).not.toContain('Ready')
    expect(mountBar({ status: 'ok', lastRunMs: 4, activity: 'Opening enterocyte…' }).text())
      .not.toContain('Done')
  })

  it('says a run is in flight once it has taken 0.2 s, the last status until then', async () => {
    vi.useFakeTimers()
    const bar = mountBar({ status: 'ok', lastRunMs: 40 })
    await bar.setProps({ status: 'running', startedAt: Date.now() })
    await vi.advanceTimersByTimeAsync(190)
    expect(bar.text()).toContain('Done in 40 ms')
    expect(bar.find('[data-testid="status-running"]').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(20)
    expect(bar.text()).toContain('Simulating')
    expect(bar.text()).not.toMatch(/Done|Ready/)
    vi.useRealTimers()
  })

  it('shows what was loaded beside the status, but not over an error that says it', () => {
    const info = 'Opened calibration workflow enterocyte (31 of 31 steps done)'
    expect(mountBar({ status: 'idle', info }).find('[data-testid="status-info"]').text())
      .toBe(info)
    expect(mountBar({ status: 'error', message: info, info })
      .find('[data-testid="status-info"]').exists()).toBe(false)
  })

  // Issue #138: a simulation failure is now several lines — the solver's reason,
  // the settings it failed under, then what to change. Collapsing those into one
  // run of text is what the old single-line bar did.
  it('keeps the line breaks of a multi-line failure', () => {
    const message = [
      'Simulation failed: CVode() failed with flag CV_TOO_MUCH_ACC.',
      'Settings in force: solver=CVODE_myokit, MaximumStep=100.0.',
      'Raise rtol/atol in Settings.',
    ].join('\n')
    const bar = mountBar({ status: 'error', message })
    const el = bar.find('[data-testid="status-error"]')
    expect(el.exists()).toBe(true)
    expect(el.text()).toContain('CV_TOO_MUCH_ACC')
    expect(el.text()).toContain('MaximumStep=100.0')
    // pre-line is what preserves them; a plain <span> would not.
    expect(el.classes()).toContain('status-error')
  })

  it('shows no error element when the run succeeded', () => {
    expect(mountBar({ status: 'ok' }).find('[data-testid="status-error"]').exists()).toBe(
      false,
    )
  })
})

// A whole-cell model's live run can take minutes: the bar says how long it has
// been running and offers a way out, but not for a run that ends in a moment.
describe('StatusBar slow runs', () => {
  afterEach(() => vi.useRealTimers())

  it('shows the elapsed time and Cancel once a run is slow', async () => {
    vi.useFakeTimers()
    const bar = mountBar({ status: 'running', startedAt: Date.now() })
    expect(bar.find('[data-testid="status-cancel"]').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(5000)
    expect(bar.find('[data-testid="status-running"]').text()).toMatch(/5 s/)
    await bar.find('[data-testid="status-cancel"]').trigger('click')
    expect(bar.emitted('cancel')).toHaveLength(1)
  })

  it('says why a cancel did not stop the run', async () => {
    vi.useFakeTimers()
    const bar = mountBar({
      status: 'running',
      startedAt: Date.now(),
      cancelNote: 'Live runs in the app\'s own interpreter cannot be stopped',
    })
    await vi.advanceTimersByTimeAsync(200)
    expect(bar.find('[data-testid="status-cancel-note"]').text()).toContain('cannot be stopped')
  })

  it('says a cancelled run was cancelled, the plots on screen being from the last finished run', () => {
    const said = mountBar({ status: 'cancelled' }).find('[data-testid="status-cancelled"]')
    expect(said.text()).toBe('Cancelled. Plots on screen are from the last run that finished.')
  })

  it('claims no plots for a run cancelled before any result', () => {
    const said = mountBar({ status: 'cancelled', hasPlots: false }).find('[data-testid="status-cancelled"]')
    expect(said.text()).toBe('Cancelled before a result.')
  })
})
