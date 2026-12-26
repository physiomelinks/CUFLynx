<script setup>
// The posterior predictive draws of one model output as violins with box plots, one per
// condition it was measured in, each beside the Gaussian the measured mean and SD imply.
import { ref, computed, watch } from 'vue'
import { niceTicks } from '../lib/plot'
import { fmtSigFigs, fmtAxisTick } from '../lib/format'

const props = defineProps({
  // The backend's `outputs` (ca_run_history.predictive_outputs): [{label, conditions:
  // [{item, condition, name, measured, std, n, min, q25, median, q75, max, density}]}].
  outputs: { type: Array, required: true },
  // {data_item_name: data_item} of the obs_data, for the axis title and to tell the
  // measurements given as a distribution (``prob_dist_params``), which are not Gaussian.
  items: { type: Object, default: () => ({}) },
})

const selected = ref(0)
watch(() => props.outputs, (now, before) => {
  const label = before?.[selected.value]?.label
  selected.value = Math.max(0, now.findIndex((o) => o.label === label))
})

const LEFT = 66
const TOP = 12
const HEIGHT = 230
const SLOT = 148
const HALF = 30
const OFFSET = 34 // of each of a condition's two violins from its middle
// The measurement's violin: a Gaussian drawn to 3 SD, with its quartiles at 0.6745 SD.
const GAUSS_ENDS = 3
const GAUSS_QUARTILE = 0.6745
const GAUSS = Array.from({ length: 49 }, (_, k) => {
  const z = GAUSS_ENDS * (k / 24 - 1)
  return { z, width: Math.exp(-0.5 * z * z) }
})
const LABEL_CHARS = 20

const output = computed(() => props.outputs[selected.value] ?? props.outputs[0])
const unit = computed(() => {
  const found = new Set(output.value.conditions.map((c) => props.items[c.item]?.unit).filter(Boolean))
  return found.size === 1 ? [...found][0] : ''
})

// The start and the end are kept: names of one family often differ only at the end.
const short = (text) => (text.length > LABEL_CHARS ? `${text.slice(0, 9)}…${text.slice(-10)}` : text)
const num = (v) => fmtSigFigs(v, 4)

// What each condition is called, in parts: the item measured is one of them only where the
// others are the same for two conditions.
const names = computed(() => {
  const parts = output.value.conditions.map((c) => [c.condition, c.name].filter(Boolean))
  const all = parts.map((p) => p.join(': '))
  return parts.map((p, i) => (
    !p.length || all.filter((n) => n === all[i]).length > 1
      ? [...p, output.value.conditions[i].item] : p))
})

// The SD of the Gaussian a measurement is drawn as; 0 where it has none.
const gaussSd = (c) => (props.items[c.item]?.prob_dist_params ? 0 : c.std ?? 0)
const hasDots = computed(() => output.value.conditions.some((c) => !gaussSd(c)))
const quartiles = (c) => [-1, 1].map((sign) => c.measured + sign * GAUSS_QUARTILE * c.std)

const chart = computed(() => {
  const conditions = output.value.conditions
  const ends = conditions.flatMap((c) => [
    c.min, c.max, c.measured - GAUSS_ENDS * gaussSd(c), c.measured + GAUSS_ENDS * gaussSd(c),
  ])
  let lo = Math.min(...ends)
  let hi = Math.max(...ends)
  const pad = (hi - lo) * 0.06 || Math.abs(hi) * 0.1 || 1
  lo -= pad
  hi += pad
  const y = (v) => TOP + ((hi - v) / (hi - lo)) * HEIGHT
  const outline = (x, points) => {
    const side = (sign) => points.map(
      (p) => `${(x + sign * HALF * p.width).toFixed(1)},${y(p.y).toFixed(1)}`)
    return `M${[...side(-1), ...side(1).reverse()].join('L')}Z`
  }
  // A box of equal quartiles still shows as a line.
  const box = (q25, q75) => ({ y: y(q75), height: Math.max(y(q25) - y(q75), 1) })
  const ticks = niceTicks(lo, hi, 5)
  const lines = names.value.map((p, i) => p.flatMap(
    (n, k) => (k || !conditions[i].condition ? n : n.split(', '))).map(short))
  return {
    width: LEFT + conditions.length * SLOT + 8,
    height: TOP + HEIGHT + 10 + 15 * Math.max(3, ...lines.map((l) => l.length)),
    ticks: ticks.map((v) => ({ y: y(v), text: fmtAxisTick(v, ticks) })),
    columns: conditions.map((c, i) => {
      const x = LEFT + (i + 0.5) * SLOT
      const model = x - OFFSET
      const data = x + OFFSET
      return {
        x,
        violins: [{
          kind: 'model',
          x: model,
          shape: c.density && outline(model, c.density.y.map(
            (v, k) => ({ y: v, width: c.density.width[k] }))),
          whisker: [y(c.max), y(c.min)],
          box: box(c.q25, c.q75),
          middle: y(c.median),
        }, {
          kind: 'data',
          x: data,
          shape: gaussSd(c) ? outline(data, GAUSS.map(
            ({ z, width }) => ({ y: c.measured + z * c.std, width }))) : null,
          box: gaussSd(c) ? box(...quartiles(c)) : null,
          middle: y(c.measured),
        }],
        names: lines[i],
        title: [
          names.value[i].join(': '),
          `Model: median ${num(c.median)}, quartiles ${num(c.q25)} to ${num(c.q75)}, `
            + `range ${num(c.min)} to ${num(c.max)} (${c.n} draws)`,
          `Measured: ${num(c.measured)}${c.std ? ` ± ${num(c.std)}` : ''}${
            gaussSd(c) ? `, quartiles if Gaussian ${quartiles(c).map(num).join(' to ')}` : ''}`,
        ].join('\n'),
      }
    }),
  }
})
</script>

<template>
  <div class="violins" data-testid="predictive-violins">
    <label class="violin-pick">
      <span>Output</span>
      <select v-model="selected" data-testid="violin-output">
        <option v-for="(o, i) in outputs" :key="i" :value="i">{{ o.label }}</option>
      </select>
    </label>
    <div class="violin-legend">
      <span><i class="key-model" />Model over posterior draws: box is the middle half, line the
        median, whiskers the full range. No measurement noise</span>
      <span data-testid="violin-legend-data"><i class="key-data" />Measurement, assumed Gaussian:
        the normal curve of its mean and SD (to ±3&nbsp;SD), not the measured samples. Box is that
        curve's middle half (mean ±0.67&nbsp;SD), line the mean</span>
      <span v-if="hasDots" data-testid="violin-legend-dot"><i class="key-dot" />Measured value: it
        has no SD, or its data is not a mean and SD</span>
    </div>
    <div class="violin-scroll">
      <svg :width="chart.width" :height="chart.height" role="img"
           :aria-label="`Posterior predictive of ${output.label} against the data`">
        <g v-for="t in chart.ticks" :key="t.text" class="violin-tick">
          <line :x1="LEFT" :x2="chart.width" :y1="t.y" :y2="t.y" />
          <text :x="LEFT - 6" :y="t.y + 4" text-anchor="end">{{ t.text }}</text>
        </g>
        <text v-if="unit" class="violin-unit" data-testid="violin-unit" text-anchor="middle"
              :transform="`translate(12 ${TOP + HEIGHT / 2}) rotate(-90)`">{{ unit }}</text>
        <g v-for="(c, i) in chart.columns" :key="i" data-testid="violin">
          <title>{{ c.title }}</title>
          <rect class="violin-hit" :x="c.x - SLOT / 2" :y="TOP" :width="SLOT" :height="HEIGHT" />
          <g v-for="v in c.violins" :key="v.kind" :class="`violin-${v.kind}`">
            <path v-if="v.shape" class="violin-shape" :d="v.shape" />
            <line v-if="v.whisker" class="violin-line" :x1="v.x" :x2="v.x"
                  :y1="v.whisker[0]" :y2="v.whisker[1]" />
            <rect v-if="v.box" class="violin-box" :x="v.x - 7" width="14"
                  :y="v.box.y" :height="v.box.height" />
            <circle v-if="v.kind === 'data' && !v.box" :cx="v.x" :cy="v.middle" r="4.5" />
            <line v-else class="violin-middle" :x1="v.x - 7" :x2="v.x + 7" :y1="v.middle" :y2="v.middle" />
          </g>
          <text v-for="(name, k) in c.names" :key="k" class="violin-name" text-anchor="middle"
                :x="c.x" :y="TOP + HEIGHT + 17 + 15 * k">{{ name }}</text>
        </g>
      </svg>
    </div>
    <details class="violin-values">
      <summary>Values</summary>
      <div class="violin-scroll">
      <table data-testid="violin-table">
        <thead>
          <tr><th>Condition</th><th>Model median</th><th>Quartiles</th><th>Range</th>
            <th>Draws</th><th>Measured mean ± SD</th><th>Quartiles if Gaussian</th></tr>
        </thead>
        <tbody>
          <tr v-for="(c, i) in output.conditions" :key="i">
            <td>{{ names[i].join(': ') }}</td>
            <td>{{ num(c.median) }}</td>
            <td>{{ num(c.q25) }} to {{ num(c.q75) }}</td>
            <td>{{ num(c.min) }} to {{ num(c.max) }}</td>
            <td>{{ c.n }}</td>
            <td>{{ num(c.measured) }}{{ c.std ? ` ± ${num(c.std)}` : '' }}</td>
            <td>{{ gaussSd(c) ? quartiles(c).map(num).join(' to ') : '' }}</td>
          </tr>
        </tbody>
      </table>
      </div>
    </details>
  </div>
</template>

<style scoped>
.violin-pick { display: inline-flex; align-items: center; gap: 0.5rem; font-size: 0.85rem; }
.violin-pick select { max-width: 26rem; }
.violin-legend { display: flex; flex-wrap: wrap; gap: 0.2rem 1.2rem; margin: 0.5rem 0; font-size: 0.78rem; }
.violin-legend i { display: inline-block; margin-right: 0.4rem; }
.violin-legend i { width: 12px; height: 10px; border: 1px solid; }
.violin-legend .key-model { background: rgba(42, 120, 214, 0.35); border-color: #2a78d6; }
.key-data { background: color-mix(in srgb, currentColor 25%, transparent); }
.violin-legend .key-dot { width: 9px; height: 9px; border-radius: 50%; background: currentColor; }
.violin-data circle { fill: var(--violin); }
.violin-scroll { overflow-x: auto; }
.violin-tick line { stroke: currentColor; opacity: 0.12; }
.violin-tick text, .violin-name, .violin-unit { fill: currentColor; font-size: 11.5px; }
.violin-tick text, .violin-unit { opacity: 0.75; }
.violin-hit { fill: transparent; }
.violin-model { --violin: #2a78d6; }
.violin-data { --violin: currentColor; }
.violin-shape { fill: var(--violin); fill-opacity: 0.25; stroke: var(--violin); }
.violin-line { stroke: var(--violin); stroke-width: 1.5; }
.violin-box { fill: var(--p-content-background, #fff); stroke: var(--violin); stroke-width: 1.5; }
.violin-middle { stroke: var(--violin); stroke-width: 3; }
.violin-values { margin-top: 0.3rem; font-size: 0.8rem; }
.violin-values th, .violin-values td { padding: 0.15rem 0.8rem 0.15rem 0; text-align: left; white-space: nowrap; }
</style>
