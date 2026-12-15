import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import PrepareExportDialog from './PrepareExportDialog.vue'
import * as api from '../lib/api.js'

vi.mock('../lib/api.js', () => ({
  errorMessage: (e) => e.message,
  getExportPlan: vi.fn(),
  prepareExport: vi.fn(),
  revealFile: vi.fn(),
}))

const stubs = {
  Dialog: { props: ['visible'], template: '<div v-if="visible"><slot /><slot name="footer" /></div>' },
  Button: {
    props: ['label', 'disabled', 'loading', 'severity'],
    emits: ['click'],
    template: '<button v-bind="$attrs" :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>',
  },
  Message: { template: '<div v-bind="$attrs"><slot /></div>' },
  Checkbox: {
    props: ['modelValue', 'disabled'],
    emits: ['update:modelValue'],
    template: '<input type="checkbox" :checked="modelValue" :disabled="disabled" @change="$emit(\'update:modelValue\', $event.target.checked)" />',
  },
  RadioButton: {
    props: ['modelValue', 'value'],
    emits: ['update:modelValue'],
    template: '<input type="radio" v-bind="$attrs" :checked="modelValue === value" @change="$emit(\'update:modelValue\', value)" />',
  },
  InputText: {
    props: ['modelValue'],
    emits: ['update:modelValue'],
    template: '<input v-bind="$attrs" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
  },
}

const run = (id, extra = {}) => ({ id, label: id, kind: 'run', updated: '2026-12-01T10:00:00',
  bytes: 2000, within: null, locked: false, reason: null, ...extra })

const PLAN = {
  dir: '/w',
  runs: [
    run('workflow/wf/output', { kind: 'workflow' }),
    run('workflow/wf/output/fit', { within: 'workflow/wf/output', locked: true, reason: 'the target takes its values' }),
    run('workflow/wf/output/sweep', { within: 'workflow/wf/output' }),
    run('CMA-ES_old'),
  ],
  keep: ['workflow/wf/output', 'workflow/wf/output/fit', 'workflow/wf/output/sweep'],
  zip_path: '/study_2026-12-16.zip',
  busy: [],
}

/**
 * The dialog opened on the plan, with its first preview answered.
 *
 * @param {Object} plan - What the export plan says.
 * @returns {Promise<Object>} The mounted dialog.
 */
async function opened(plan = PLAN) {
  api.getExportPlan.mockResolvedValue(plan)
  api.prepareExport.mockResolvedValue({ deleted: { runs: ['CMA-ES_old'], inputs: ['inputs/obs_data/a'], bytes: 3000 } })
  const d = mount(PrepareExportDialog, { props: { visible: true, workingDir: '/w' }, global: { stubs } })
  await flushPromises()
  return d
}

const box = (d, id) => d.find(`[data-testid="prepare-export-run-${id}"] input[type="checkbox"]`)

describe('PrepareExportDialog', () => {
  beforeEach(() => vi.clearAllMocks())

  it('ticks the plan\'s runs, locks the needed ones and says why', async () => {
    const d = await opened()
    expect(box(d, 'workflow/wf/output').element.checked).toBe(true)
    expect(box(d, 'CMA-ES_old').element.checked).toBe(false)
    expect(box(d, 'workflow/wf/output/fit').attributes('disabled')).toBeDefined()
    expect(d.text()).toContain('kept: the target takes its values')
  })

  it('warns what will be permanently deleted, from a dry run', async () => {
    const d = await opened()
    expect(api.prepareExport).toHaveBeenCalledWith('/w', PLAN.keep, { dryRun: true })
    const warning = d.find('[data-testid="prepare-export-warning"]').text()
    expect(warning).toContain('1 run(s) and 1 input version(s)')
    expect(warning).toContain('permanently deleted')
    expect(warning).toContain('3.0 kB')
    expect(d.find('[data-testid="prepare-export-confirm"]').text()).toBe('Delete and zip')
  })

  it('a run inside an unticked workflow run goes with it', async () => {
    const d = await opened()
    await box(d, 'workflow/wf/output').setValue(false)
    await flushPromises()
    expect(box(d, 'workflow/wf/output/sweep').attributes('disabled')).toBeDefined()
    expect(d.text()).toContain('goes with its workflow run')
    expect(api.prepareExport).toHaveBeenLastCalledWith('/w', ['workflow/wf/output/fit', 'workflow/wf/output/sweep'], { dryRun: true })
  })

  it('prunes and zips where the user says, then offers to show the zip', async () => {
    const d = await opened()
    await d.find('[data-testid="prepare-export-zip-path"]').setValue('/elsewhere/s.zip')
    api.prepareExport.mockResolvedValueOnce({ deleted: { runs: ['CMA-ES_old'], inputs: [], bytes: 2000 }, zip: '/elsewhere/s.zip' })
    await d.find('[data-testid="prepare-export-confirm"]').trigger('click')
    await flushPromises()
    expect(api.prepareExport).toHaveBeenLastCalledWith('/w', PLAN.keep, { zipPath: '/elsewhere/s.zip', leaveOut: 'traces' })
    expect(d.find('[data-testid="prepare-export-done"]').text()).toContain('/elsewhere/s.zip')
    api.revealFile.mockResolvedValue({ opened: true, reason: '' })
    await d.find('[data-testid="prepare-export-reveal"]').trigger('click')
    expect(api.revealFile).toHaveBeenCalledWith('/elsewhere/s.zip')
  })

  it('leaves sweep traces out by default and can zip the inputs only', async () => {
    const d = await opened()
    expect(d.find('[data-testid="prepare-export-leave-out-traces"]').element.checked).toBe(true)
    await d.find('[data-testid="prepare-export-leave-out-results"]').setValue(true)
    api.prepareExport.mockResolvedValueOnce({ deleted: { runs: [], inputs: [], bytes: 0 }, zip: '/z.zip' })
    await d.find('[data-testid="prepare-export-confirm"]').trigger('click')
    await flushPromises()
    expect(api.prepareExport).toHaveBeenLastCalledWith('/w', PLAN.keep, { zipPath: PLAN.zip_path, leaveOut: 'results' })
  })

  it('refuses while a run is going', async () => {
    const d = await opened({ ...PLAN, busy: ['calibration'] })
    expect(d.find('[data-testid="prepare-export-busy"]').text()).toContain('calibration')
    expect(d.find('[data-testid="prepare-export-confirm"]').attributes('disabled')).toBeDefined()
  })
})
