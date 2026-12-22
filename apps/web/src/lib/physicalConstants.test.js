import { describe, it, expect } from 'vitest'
import { recognise, reference, unrecordedConstants } from './physicalConstants'

describe('physical constants (#517)', () => {
  it("recognises Faraday's and the gas constant by name and value, in a model's own units", () => {
    expect(recognise('environment/F', 96485.3365)?.constant.key).toBe('F')
    expect(recognise('env/F', 96485)?.constant.key).toBe('F')
    // C/mmol
    expect(recognise('env/F', 96.485)).toMatchObject({ scale: 0.001, codataValue: 96.48533212 })
    expect(recognise('env/R', 8.314)?.constant.key).toBe('R')
    // mJ/(mol K)
    expect(recognise('env/R', 8314.46)?.constant.key).toBe('R')
    expect(recognise('env/Faraday_constant', 96485.33212)?.constant.key).toBe('F')
  })

  it("recognises the spellings of Avogadro's constant, the demo model's N_avo among them (#553)", () => {
    for (const name of ['N_avo', 'N_Avogadro', 'N_A', 'NA', 'Avogadro_constant']) {
      expect(recognise(`parameters_global/${name}`, 6.02e23)?.constant.key).toBe('N_A')
    }
    expect(recognise('parameters_global/N_avoid', 6.02e23)).toBeNull()
  })

  it('takes neither a name alone nor a value alone', () => {
    // a resistance called R
    expect(recognise('circuit/R', 120)).toBeNull()
    // the right value under another name
    expect(recognise('env/K_o', 96485.33)).toBeNull()
    expect(recognise('env/F', 0)).toBeNull()
    expect(recognise('env/F', 'n/a')).toBeNull()
  })

  it('cites CODATA, and lists only constants not yet recorded as measured', () => {
    const f = recognise('env/F', 96485).constant
    const cited = "CODATA 2018: Faraday's constant, 96485.33212 C/mol (exact in the 2019 SI)"
    expect(reference(f)).toBe(cited)
    // the model's own value is named where it is not the CODATA one, in the model's units
    expect(reference(f, { name: 'env/F', value: 96485, units: 'C_per_mol' }))
      .toBe(`${cited}; model uses 96485 C_per_mol`)
    expect(reference(f, { name: 'env/F', value: 96.485, units: 'C_per_mmol' }))
      .toBe(`${cited}; model uses 96.485 C_per_mmol`)
    expect(reference(f, { name: 'env/F', value: 96.48533212, units: 'C_per_mmol' })).toBe(cited)
    const rows = [
      { name: 'env/F', value: 96485, origin: null },
      { name: 'env/R', value: 8314, origin: 'measured' },
      { name: 'env/T', value: 310, origin: null },
    ]
    expect(unrecordedConstants(rows).map((m) => m.row.name)).toEqual(['env/F'])
  })
})
