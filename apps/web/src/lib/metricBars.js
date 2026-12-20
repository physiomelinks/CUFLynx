import { isPlottableOverlay, isPlaceholderStd, phaseLabel } from './plot'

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

const finite = (v) => (v == null || v === '' || !Number.isFinite(Number(v)) ? null : Number(v))

/**
 * One item's bar pair: the target ± its std beside the model's value (null before a run, or when the backend could
 * not score it). The label is its name for plotting, else "<operation>(<operand>)", with its sub-experiment's label
 * when the experiment has several; `name` is its data_item_name, for the hover title.
 */
export function metricBar(item, protocolInfo, units = {}) {
  const e = Number(item.experiment_idx ?? 0)
  const k = Number(item.subexperiment_idx ?? 0)
  const operand = String((item.operands ?? []).at(-1) ?? item.variable ?? '').split('/').at(-1)
  const name = item.name_for_plotting ?? item.item_name_for_plotting ?? `${item.operation}(${operand})`
  const subs = (protocolInfo?.sim_times ?? [])[e]?.length ?? 1
  const std = isPlaceholderStd(item) ? null : finite(item.std)
  return {
    name: item.data_item_name ?? '',
    label: subs > 1 ? `${name} · ${phaseLabel(protocolInfo, e, k, units)}` : name,
    unit: item.unit ?? '',
    observed: isPlaceholderStd(item) ? null : finite(item.value),
    std: std == null ? null : Math.abs(std),
    model: finite(item.model_value),
  }
}

/** The bar panel cell of experiment `expIdx`, or null when it has no such items. */
export function metricCell(items, expIdx, protocolInfo, units = {}) {
  const bars = metricItems(items, expIdx).map((d) => metricBar(d, protocolInfo, units))
  return bars.length ? { key: `${expIdx}:metrics`, kind: 'metrics', title: 'Observables without a trace', bars } : null
}
