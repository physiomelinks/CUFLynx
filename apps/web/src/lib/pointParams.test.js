import { describe, it, expect } from 'vitest'
import { sliderForLabel, pointToSliderValues } from './pointParams'

const SLIDERS = { 'heart/lv/E_A': {}, 'a/k': {}, scale_R: {} }
// A group (a/k with b/k) and a modifier, as useParamsForId indexes them.
const SPECS = {
  'heart/lv/E_A': { primary: 'heart/lv/E_A', min: 0, max: 2 },
  'a/k': { primary: 'a/k', min: 0, max: 1 },
  'b/k': { primary: 'a/k', min: 0, max: 1 },
  scale_R: { primary: 'scale_R', min: 0.5, max: 2 },
}

describe('sliderForLabel', () => {
  it('reads every form a plot names a parameter in', () => {
    // a calibration history: '/' written as ' '
    expect(sliderForLabel('heart lv E_A', SLIDERS, SPECS)).toBe('heart/lv/E_A')
    // an emulator's entry label: a group's members joined by '+'
    expect(sliderForLabel('a/k+b/k', SLIDERS, SPECS)).toBe('a/k')
    // a group named by a member that is not its slider
    expect(sliderForLabel('b k', SLIDERS, SPECS)).toBe('a/k')
    // a modifier by its own name, and a plain qname
    expect(sliderForLabel('scale_R', SLIDERS, SPECS)).toBe('scale_R')
    expect(sliderForLabel('heart/lv/E_A', SLIDERS, SPECS)).toBe('heart/lv/E_A')
  })

  it('answers null for a parameter with no slider', () => {
    expect(sliderForLabel('c/z', SLIDERS, SPECS)).toBeNull()
  })
})

describe('pointToSliderValues', () => {
  it('maps a point onto the sliders and names what it could not', () => {
    const out = pointToSliderValues(
      ['heart lv E_A', 'a/k+b/k', 'c/z', 'scale_R'],
      [1.5, 0.2, 7, null],
      SLIDERS,
      SPECS,
    )
    expect(out.values).toEqual({ 'heart/lv/E_A': 1.5, 'a/k': 0.2 })
    // no slider, and a value with no known range (null, not 0)
    expect(out.unmatched).toEqual(['c/z', 'scale_R'])
  })
})

