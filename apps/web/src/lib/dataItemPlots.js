/**
 * One plot per group of data items measured across experiments.
 *
 * A group is the data items that share an item_name_for_plotting (protocol-kit's
 * `listDataFigures`), such as a peak current at each of five holding potentials.
 * Drawn per experiment, that is five time courses with one line each; drawn
 * together, it is the curve the points were read from: each item's value
 * against the protocol input that differs between its experiments.
 */
import {
  DATA_ITEM_VOCABULARY,
  listDataFigures,
  listInputPlaces,
  listProtocolInputs,
} from '@physiomelinks/protocol-kit'
import { isPlottableOverlay, modelFeatureFor, obsModelVar, unitForVars } from './plot'

/**
 * The kit's vocabulary with the obs_data's own operations too. The kit leaves an item with an
 * operation of the user's own out of every figure, as its editor cannot edit one; a plot only
 * needs the grouping, and its model value comes from the backend, which runs any operation.
 */
function plottingVocabulary(obsData) {
  const known = new Set(DATA_ITEM_VOCABULARY.operations.map(({ name }) => name))
  const own = [...new Set((obsData?.data_items ?? [])
    .map((item) => item?.operation).filter((name) => name && !known.has(name)))]
  if (!own.length) return DATA_ITEM_VOCABULARY
  return { ...DATA_ITEM_VOCABULARY,
    operations: [...DATA_ITEM_VOCABULARY.operations, ...own.map((name) => ({ name }))] }
}

const placeOf = (item) => `${Number(item.experiment_idx ?? 0)}:${Number(item.subexperiment_idx ?? 0)}`

/**
 * The groups of `obsData`'s data items measured at several settings of the protocol, as
 * `[{ name, unit, indices }]`, with `indices` the items' places in data_items: a group that
 * spans experiments, or one within one experiment whose sub-experiments a params_to_change
 * input steps through (a ratio at each ATP concentration). A group within one experiment and
 * no such input is left out: its time course already draws it as points, where they were
 * measured.
 */
export function groupedItemFigures(obsData) {
  const items = obsData?.data_items ?? []
  return listDataFigures(obsData, plottingVocabulary(obsData))
    .filter((figure) => figure.kind === 'points')
    .map((figure) => ({
      name: figure.name,
      unit: figure.shared.unit ?? '',
      indices: figure.points.map((point) => point.index),
    }))
    .filter(({ indices }) => {
      const members = indices.map((i) => items[i] ?? {})
      if (!isPlottableOverlay(members[0])) return false
      if (new Set(members.map((item) => Number(item.experiment_idx ?? 0))).size > 1) return true
      return new Set(members.map(placeOf)).size > 1 && chooseInputAxis(obsData, members) !== null
    })
}

/**
 * The params_to_change input to plot `items` against, and its value for each
 * item: `{ key, xs }`. An input qualifies when it has a number at every item's
 * (experiment, sub-experiment) and they are not all the same. One that differs
 * for every item is preferred. Returns null when no input qualifies.
 */
export function chooseInputAxis(obsData, items) {
  let fallback = null
  for (const key of listProtocolInputs(obsData)) {
    const byPlace = new Map(
      listInputPlaces(obsData, key, 'any').map((p) => [`${p.experiment}:${p.subexperiment}`, p.input]),
    )
    const xs = items.map((item) => byPlace.get(placeOf(item)))
    if (!xs.every(Number.isFinite)) continue
    const distinct = new Set(xs).size
    if (distinct === items.length) return { key, xs }
    if (distinct > 1 && !fallback) fallback = { key, xs }
  }
  return fallback
}

/**
 * The plot cells for `obsData`'s grouped data items, and the data_items places
 * they take over: `{ cells, indices }`.
 *
 * `items` are the data_items as the plots draw them (carrying the backend's
 * `model_value`), `experiments` the protocol run's per-experiment results. An
 * item the backend gave no model value is computed from its experiment's trace,
 * as its time course would. A cell's items carry `input_x`, which
 * `buildFeatureChartData` plots them at.
 */
export function groupedItemCells(obsData, items, experiments, units = {}) {
  const simTimes = obsData?.protocol_info?.sim_times ?? []
  const cells = []
  const indices = new Set()
  for (const figure of groupedItemFigures(obsData)) {
    const members = figure.indices.map((i) => items[i]).filter(Boolean)
    if (members.length !== figure.indices.length) continue
    const axis = chooseInputAxis(obsData, members)
    const featureItems = members.map((item, k) => {
      const e = Number(item.experiment_idx ?? 0)
      const exp = experiments?.[e]
      const feature = exp
        ? modelFeatureFor(item, {
            time: exp.time ?? [],
            values: exp.outputs?.[obsModelVar(item)] ?? [],
            subexpTimes: simTimes[e] ?? [],
          })
        : null
      return {
        ...item,
        input_x: axis ? axis.xs[k] : e,
        ...(feature && Number.isFinite(feature.value) ? { model_value: feature.value } : {}),
      }
    })
    for (const i of figure.indices) indices.add(i)
    cells.push({
      key: `items:${figure.name}`,
      title: figure.name,
      varLabel: figure.name,
      yUnit: figure.unit,
      xLabel: axis ? axis.key : 'experiment',
      xUnit: axis ? unitForVars(units, [axis.key]) : '',
      controlled: false,
      simResult: { time: [], outputs: {} },
      featureItems,
      dataItems: [],
    })
  }
  return { cells, indices }
}

/**
 * Whether an experiment's time course of a variable still earns its place once
 * grouped items have moved to their own plots: it does unless every item it drew
 * was grouped. A variable with no items in the experiment keeps its plot, as
 * does a prediction variable, which is drawn for its trace.
 *
 * @param {number} before - Items the plot drew before grouped ones were taken out.
 * @param {number} after - Items it draws now.
 * @param {boolean} isPrediction
 */
export const keepsTimeCourse = (before, after, isPrediction) =>
  isPrediction || before === 0 || after > 0
