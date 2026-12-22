/**
 * Whether a row named by `names` (a parameter's `component/name`, its label, ...) matches
 * the search text: case-insensitive, anywhere in any name. Empty text matches every row.
 */
export function matchesSearch(text, ...names) {
  const q = String(text ?? '').trim().toLowerCase()
  return !q || names.some((n) => String(n ?? '').toLowerCase().includes(q))
}
