import { describe, it, expect, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

vi.mock('../lib/api', () => ({ getOneCopy: vi.fn(), getStepInputSave: vi.fn() }))

import SaveHint from './SaveHint.vue'
import { getOneCopy, getStepInputSave } from '../lib/api'

async function hint(step, oneCopy = { on: false }) {
  getStepInputSave.mockImplementationOnce(async () => { if (step instanceof Error) throw step; return step })
  getOneCopy.mockResolvedValueOnce(oneCopy)
  const wrapper = mount(SaveHint, { props: { role: 'obs_data', modelId: 'm', workingDir: '/w' } })
  expect(wrapper.text()).toBe('') // nothing claimed before the server says
  await flushPromises()
  return wrapper.text()
}

describe('SaveHint', () => {
  it.each([
    ['overwrite', "overwrites step man's own file, o.json (no copy of the earlier one is kept)"],
    ['new', 'gives step man a file of its own, o.json (existing input files are kept)'],
    ['version', "stores a new version of the workflow with step man's edited obs_data"],
  ])('says what a save does in a step tab: %s', async (mode, text) => {
    for (const path of ['/w/o.json', 'C:\\w\\o.json']) {
      // the step's file wins over the working dir's one copy
      const said = (await hint({ step: 'man', path, mode }, { on: true })).replace(/\s+/g, ' ')
      expect(said).toContain(text)
      expect(said).not.toContain('original')
    }
  })

  it('says the one copy or a dated file for any other study', async () => {
    expect(await hint({ step: null }, { on: true })).toContain("overwrites this input's one copy")
    expect(await hint({ step: null })).toContain('…_yymmdd.json')
    expect(await hint(new Error('404'))).toContain('…_yymmdd.json')
  })
})
