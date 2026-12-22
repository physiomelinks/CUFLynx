/**
 * Which of the study's params_for_id entries a calibration set up in the Workflow view fits
 * (its Configure dialog's ticks). The entries are the params_for_id editor's rows
 * (paramsCsv.mergedRows), so a subset is written exactly as the editor writes a file.
 */
import { mergedRows, rowsToSave } from './paramsCsv'
import { rowsToDoc } from './paramsJson'

/** An entry's identity: its name (a modifier's handle), else its qname. */
export const rowKey = (row) => row.name ?? row.qname

/** The study's entries, as ticks: [{key, label, min, max}]. */
export function fitChoices(currentParams, variables) {
  return rowsToSave(mergedRows(currentParams, variables)).map((r) => ({
    key: rowKey(r), label: r.name ?? r.qnames?.join(' + ') ?? r.qname, min: r.min, max: r.max,
  }))
}

/** {full, subset}: the study's params_for_id as the editor writes it, and the same with only
 * the entries `keep` names. */
export function fitDocs(currentParams, variables, keep) {
  const rows = rowsToSave(mergedRows(currentParams, variables))
  return { full: rowsToDoc(rows), subset: rowsToDoc(rows.filter((r) => keep.includes(rowKey(r)))) }
}
