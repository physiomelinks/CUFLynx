import { describe, it, expect } from 'vitest'
import { matchesSearch } from './paramSearch'

describe('matchesSearch', () => {
  it('matches every row when the text is empty or blank', () => {
    expect(matchesSearch('', 'a/b')).toBe(true)
    expect(matchesSearch('  ', 'a/b')).toBe(true)
  })
  it('matches any name, case-insensitively, anywhere in it', () => {
    expect(matchesSearch('ALPHA', 'main/alpha_o2')).toBe(true)
    expect(matchesSearch('o2', 'x', 'main/alpha_o2')).toBe(true)
    expect(matchesSearch('beta', 'main/alpha_o2', null)).toBe(false)
  })
})
