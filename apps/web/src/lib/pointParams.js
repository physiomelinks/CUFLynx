/**
 * Turn a plotted point's parameter vector into slider values (#272).
 *
 * The plots name their parameters in CA's forms, not by slider key:
 * - a calibration's history: the first member's qname with '/' as ' ' (`heart lv E_A`);
 * - an emulator's held-out points: `param_entry_labels`, a group's qnames joined by '+',
 *   a modifier by its own name.
 * Each label resolves through `paramSpecs` (every member qname points at its row's
 * slider, `primary`), so a group lands on its one slider.
 */

function candidates(label) {
  const text = String(label)
  const first = text.split('+')[0]
  return [text, text.replaceAll(' ', '/'), first, first.replaceAll(' ', '/')]
}

/** The slider key a plotted label names, or null. */
export function sliderForLabel(label, sliders, paramSpecs) {
  for (const name of candidates(label)) {
    const target = paramSpecs?.[name]?.primary ?? name
    if (sliders?.[target]) return target
  }
  return null
}

/**
 * `{ values: { sliderKey: value }, unmatched: [label] }` for one point. Non-finite
 * or missing values (a history value with no known range) are skipped as unmatched,
 * so they never reach a slider.
 */
export function pointToSliderValues(labels, vector, sliders, paramSpecs) {
  const values = {}
  const unmatched = []
  ;(labels ?? []).forEach((label, i) => {
    const raw = vector?.[i]
    const value = raw == null ? Number.NaN : Number(raw)
    const key = sliderForLabel(label, sliders, paramSpecs)
    if (key && Number.isFinite(value)) values[key] = value
    else unmatched.push(String(label))
  })
  return { values, unmatched }
}

