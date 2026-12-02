/**
 * What the delete dialog says about a step's delete, from the server's plan
 * (`{step, deleted, dropped: [{step, key, from, parameters}]}`): the other steps that go
 * (they cannot be without it), then, per step that stays, the values that revert to the
 * model's own.
 *
 * @returns {{also: string[], reverts: {step: string, from: string[], parameters: string[]}[]}}
 */
export function deleteLines(pending) {
  if (!pending) return { also: [], reverts: [] }
  const also = (pending.deleted ?? []).filter((s) => s !== pending.step)
  const byStep = new Map()
  for (const d of pending.dropped ?? []) {
    const row = byStep.get(d.step) ?? { step: d.step, from: [], parameters: [] }
    if (!row.from.includes(d.from)) row.from.push(d.from)
    for (const p of d.parameters ?? []) if (!row.parameters.includes(p)) row.parameters.push(p)
    byStep.set(d.step, row)
  }
  return { also, reverts: [...byStep.values()] }
}

/** One step's revert, in words. */
export function revertWords(row) {
  const from = row.from.join(' and ')
  if (!row.parameters.length) {
    return `${row.step} uses the model's own values in place of ${from}'s (none recorded yet).`
  }
  const names = row.parameters.join(', ')
  return `${row.step} uses the model's own value${row.parameters.length === 1 ? '' : 's'} `
    + `for ${names} (from ${from} until now).`
}
