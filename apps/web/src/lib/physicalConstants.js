/**
 * Established physical constants a model's values may be (#517): recognised by their variable's
 * name *and* their value, so a resistance called R is not taken for the gas constant. A model
 * may give a constant in other units than SI: a value is recognised at the SI value times
 * 1000^k (k from -4 to 4: C/mmol for C/mol, mJ for J, ...), within REL_TOL, which also
 * takes the rounded values models write (96485, 8.314).
 *
 * A recognised constant is recorded as libcuflynx's `measured` origin with its CODATA
 * reference: the values are those of CODATA 2018, exact in the 2019 SI where marked. The model
 * keeps its own value (Q-0534), which the reference names where it differs.
 */

export const CODATA = 'CODATA 2018'

export const CONSTANTS = [
  { key: 'F', label: "Faraday's constant", value: 96485.33212, units: 'C/mol', exact: true,
    names: /^(f|f_?const|faraday(_?const(ant)?)?)$/i },
  { key: 'R', label: 'molar gas constant', value: 8.314462618, units: 'J/(mol·K)', exact: true,
    names: /^(r|r_?gas|r_?const|gas_?const(ant)?)$/i },
  { key: 'k_B', label: 'Boltzmann constant', value: 1.380649e-23, units: 'J/K', exact: true,
    names: /^(k_?b|boltzmann(_?const(ant)?)?)$/i },
  { key: 'N_A', label: 'Avogadro constant', value: 6.02214076e23, units: '1/mol', exact: true,
    names: /^(n_?(a|avo|avogadro)|avogadro(_?const(ant)?)?)$/i },
  { key: 'e', label: 'elementary charge', value: 1.602176634e-19, units: 'C', exact: true,
    names: /^(e|q|q_?e|e_?charge|elementary_?charge)$/i },
  { key: 'h', label: 'Planck constant', value: 6.62607015e-34, units: 'J·s', exact: true,
    names: /^(h|planck(_?const(ant)?)?)$/i },
  { key: 'epsilon_0', label: 'vacuum permittivity', value: 8.8541878128e-12, units: 'F/m',
    exact: false, names: /^(eps(ilon)?_?0|e0|permittivity(_?vacuum)?)$/i },
  { key: 'c', label: 'speed of light in vacuum', value: 299792458, units: 'm/s', exact: true,
    names: /^(c|c_?0|speed_?of_?light)$/i },
]

const REL_TOL = 2e-3

/**
 * "CODATA 2018: Faraday's constant, 96485.33212 C/mol (exact in the 2019 SI); model uses
 * 96.485 C_per_mmol": the constant, and the value the model uses (`model`: {value, units}, the
 * target's row) where it is not the CODATA value in its units.
 */
export function reference(constant, model = null) {
  const cited = `${CODATA}: ${constant.label}, ${constant.value} ${constant.units}${constant.exact ? ' (exact in the 2019 SI)' : ''}`
  const v = Number(model?.value)
  if (model?.value == null || model.value === '' || !Number.isFinite(v)) return cited
  const seen = recognise(model.name, v)
  const scale = seen?.constant.key === constant.key ? seen.scale : 1
  if (v === Number((constant.value * scale).toPrecision(12))) return cited
  return `${cited}; model uses ${model.value}${model.units ? ` ${model.units}` : ''}`
}

/**
 * The constant the target's value `name` (`component/variable`) of value `value` is, with the
 * scale its units put it at (`{constant, scale, codataValue}`: codataValue is the CODATA value
 * in the model's units), or null.
 */
export function recognise(name, value) {
  const variable = String(name ?? '').split('/').pop()
  const v = Number(value)
  if (!variable || !Number.isFinite(v) || v === 0) return null
  for (const constant of CONSTANTS) {
    if (!constant.names.test(variable)) continue
    for (let k = -4; k <= 4; k += 1) {
      const scale = 1000 ** k
      const expected = constant.value * scale
      if (Math.abs(v - expected) <= REL_TOL * Math.abs(expected)) {
        return { constant, scale, codataValue: Number((expected).toPrecision(12)) }
      }
    }
  }
  return null
}

/** The values of `rows` ({name, value, origin}) that are recognised constants not yet recorded
 * as measured: `[{row, ...recognise()}]`. */
export function unrecordedConstants(rows) {
  return (rows ?? [])
    .filter((r) => r.origin !== 'measured')
    .map((row) => ({ row, ...recognise(row.name, row.value) }))
    .filter((m) => m.constant)
}
