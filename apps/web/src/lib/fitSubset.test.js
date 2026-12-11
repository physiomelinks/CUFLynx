import { describe, expect, it } from 'vitest'
import { fitChoices, fitDocs } from './fitSubset'

const PARAMS = [
  { qname: 'm/a', qnames: ['m/a'], min: 0.1, max: 2 },
  { qname: 'm/b', qnames: ['m/b'], min: 1, max: 5 },
]

describe('fitSubset', () => {
  it("lists the study's entries, and writes a subset as the editor writes a file", () => {
    expect(fitChoices(PARAMS, {}).map((c) => [c.key, c.min, c.max])).toEqual(
      [['m/a', 0.1, 2], ['m/b', 1, 5]])
    const { full, subset } = fitDocs(PARAMS, {}, ['m/b'])
    expect(full.params).toHaveLength(2)
    expect(subset.params).toHaveLength(1)
    expect(JSON.stringify(subset.params[0])).toContain('m/b')
    expect(JSON.stringify(subset.params[0])).not.toContain('m/a')
  })
})
