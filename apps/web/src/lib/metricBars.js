import { isPlottableOverlay, isPlaceholderStd, POOLED } from './plot'
import { pooledCells } from './dataItemPlots'

/**
 * The scalar data_items of experiment `expIdx` that no trace or pooled figure draws (#8): a spike frequency, a
 * constant whose plot_type is "None", any metric that is not a y-vs-t marker. `items` are the data_items as the
 * plots draw them (with `model_value` and resolved plot_types). FFT `frequency` items are spectra, not scalars.
 */
export function metricItems(items, expIdx) {
  return (items ?? []).filter(
    (d) =>
      d &&
      Number(d.experiment_idx ?? 0) === expIdx &&
      (d.data_type ?? 'constant') === 'constant' &&
      !isPlottableOverlay(d),
  )
}

/** An item's figure: its name for plotting, else "<operation>(<operand>)" (not the generated data_item_name). */
function metricName(item) {
  const operand = String((item.operands ?? []).at(-1) ?? item.variable ?? '').split('/').at(-1)
  return item.name_for_plotting ?? item.item_name_for_plotting ?? `${item.operation}(${operand})`
}

/**
 * Experiment `expIdx`'s items with no trace, drawn as the pooled figures are (`pooledCells`): one figure per label,
 * each item's target a point with its ± std bar and the model's value a ring beside it, against the params_to_change
 * entry that varies across its sub-experiments (else one tick, the experiment). A placeholder std (no real target)
 * draws the model only, and the figure says so.
 */
export function metricCells(items, expIdx, obsData, units = {}) {
  const pooled = metricItems(items, expIdx).map((item) => ({ ...item, item_name_for_plotting: metricName(item), plot_type: [POOLED] }))
  return pooledCells(obsData, pooled, [], { units }).map((cell) => {
    const placeholders = cell.featureItems.filter(isPlaceholderStd).length
    const note = placeholders ? `${placeholders} item(s) with a placeholder std have no target: only the model is drawn.` : ''
    return {
      ...cell,
      key: `${expIdx}:metric:${cell.key}`,
      featureLayout: { ...cell.featureLayout, note: [cell.featureLayout.note, note].filter(Boolean).join(' ') },
    }
  })
}
