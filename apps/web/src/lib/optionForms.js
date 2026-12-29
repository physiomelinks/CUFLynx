/**
 * Helpers of the option forms built from circulatory_autogen's descriptors (the
 * Identifiability tab's reduction and identifiability-analysis forms).
 */

/** A descriptor's name as a field label: `num_points` -> "Num points". */
export function optionLabel(name) {
  const s = String(name).replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

/** An enum descriptor's choices for a Select: the raw value, labelled as a name is. */
export const labelledChoices = (descriptor) =>
  (descriptor.choices ?? []).map((value) => ({ value, label: optionLabel(value) }))

/** Seed each descriptor's default, keeping any value the user already chose. */
export function seed(values, descriptors) {
  for (const o of descriptors) {
    if (values[o.name] === undefined) values[o.name] = o.default ?? null
  }
}

/** Only what has a value: CA fills in the rest from its own defaults. */
export function collect(values, descriptors) {
  const out = {}
  for (const o of descriptors) {
    const v = values[o.name]
    if (v !== null && v !== undefined && v !== '') out[o.name] = v
  }
  return out
}

// Forms render bool, enum, str, int and float options; a dict option (CA's
// profile-likelihood optimiser_options) has no field and is left to CA's default.
export const renderable = (o) => ['bool', 'enum', 'str', 'int', 'float'].includes(o.type)
