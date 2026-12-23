<script setup>
// The posterior predictive draws of one model output as violins with box plots, one per
// condition it was measured in, against that condition's measured mean and SD.
import { ref, computed, watch } from 'vue'
import { niceTicks } from '../lib/plot'
import { fmtSigFigs, fmtAxisTick } from '../lib/format'

const props = defineProps({
  // The backend's `outputs` (ca_run_history.predictive_outputs): [{label, conditions:
  // [{item, condition, name, measured, std, n, min, q25, median, q75, max, density}]}].
  outputs: { type: Array, required: true },
  // {data_item_name: unit} of the obs_data, for the axis title.
  units: { type: Object, default: () => ({}) },
})

const selected = ref(0)
watch(() => props.outputs, (now, before) => {
  const label = before?.[selected.value]?.label
  selected.value = Math.max(0, now.findIndex((o) => o.label === label))
})

const LEFT = 66
const TOP = 12
const HEIGHT = 230
const SLOT = 132
const HALF = 38
const LABEL_CHARS = 20

const output = computed(() => props.outputs[selected.value] ?? props.outputs[0])
const unit = computed(() => {
  const found = new Set(output.value.conditions.map((c) => props.units[c.item]).filter(Boolean))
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

const chart = computed(() => {
  const conditions = output.value.conditions
  const ends = conditions.flatMap((c) => [
    c.min, c.max, c.measured - (c.std ?? 0), c.measured + (c.std ?? 0),
  ])
  let lo = Math.min(...ends)
  let hi = Math.max(...ends)
  const pad = (hi - lo) * 0.06 || Math.abs(hi) * 0.1 || 1
  lo -= pad
  hi += pad
  const y = (v) => TOP + ((hi - v) / (hi - lo)) * HEIGHT
  const ticks = niceTicks(lo, hi, 5)
  const lines = names.value.map((p, i) => p.flatMap(
    (n, k) => (k || !conditions[i].condition ? n : n.split(', '))).map(short))
  return {
    width: LEFT + conditions.length * SLOT + 8,
    height: TOP + HEIGHT + 10 + 15 * Math.max(3, ...lines.map((l) => l.length)),
    ticks: ticks.map((v) => ({ y: y(v), text: fmtAxisTick(v, ticks) })),
    columns: conditions.map((c, i) => {
      const x = LEFT + (i + 0.5) * SLOT
      const side = (sign) => c.density.y.map(
        (v, k) => `${(x + sign * HALF * c.density.width[k]).toFixed(1)},${y(v).toFixed(1)}`)
      return {
        x,
        violin: c.density ? `M${[...side(-1), ...side(1).reverse()].join('L')}Z` : null,
        whisker: [y(c.max), y(c.min)],
        // A box of equal quartiles still shows as a line.
        box: { y: y(c.q75), height: Math.max(y(c.q25) - y(c.q75), 1) },
        median: y(c.median),
        measured: y(c.measured),
        sd: c.std ? [y(c.measured + c.std), y(c.measured - c.std)] : null,
        names: lines[i],
        title: [
          names.value[i].join(': '),
          `Model: median ${num(c.median)}, quartiles ${num(c.q25)} to ${num(c.q75)}, `
            + `range ${num(c.min)} to ${num(c.max)} (${c.n} draws)`,
          `Measured: ${num(c.measured)}${c.std ? ` ± ${num(c.std)}` : ''}`,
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
        median, whiskers the full range</span>
      <span><i class="key-data" />Measured mean ± SD</span>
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
          <path v-if="c.violin" class="violin-shape" :d="c.violin" />
          <line class="violin-line" :x1="c.x" :x2="c.x" :y1="c.whisker[0]" :y2="c.whisker[1]" />
          <rect class="violin-box" :x="c.x - 7" width="14" :y="c.box.y" :height="c.box.height" />
          <line class="violin-median" :x1="c.x - 7" :x2="c.x + 7" :y1="c.median" :y2="c.median" />
          <!-- Beside the violin, so neither hides the other. -->
          <g class="violin-data">
            <template v-if="c.sd">
              <line :x1="c.x + 50" :x2="c.x + 50" :y1="c.sd[0]" :y2="c.sd[1]" />
              <line v-for="(at, k) in c.sd" :key="k" :x1="c.x + 45" :x2="c.x + 55" :y1="at" :y2="at" />
            </template>
            <circle :cx="c.x + 50" :cy="c.measured" r="4.5" />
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
            <th>Draws</th><th>Measured mean ± SD</th></tr>
        </thead>
        <tbody>
          <tr v-for="(c, i) in output.conditions" :key="i">
            <td>{{ names[i].join(': ') }}</td>
            <td>{{ num(c.median) }}</td>
            <td>{{ num(c.q25) }} to {{ num(c.q75) }}</td>
            <td>{{ num(c.min) }} to {{ num(c.max) }}</td>
            <td>{{ c.n }}</td>
            <td>{{ num(c.measured) }}{{ c.std ? ` ± ${num(c.std)}` : '' }}</td>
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
.key-model { width: 12px; height: 10px; background: rgba(42, 120, 214, 0.35); border: 1px solid #2a78d6; }
.key-data { width: 9px; height: 9px; border-radius: 50%; background: currentColor; }
.violin-scroll { overflow-x: auto; }
.violin-tick line { stroke: currentColor; opacity: 0.12; }
.violin-tick text, .violin-name, .violin-unit { fill: currentColor; font-size: 11.5px; }
.violin-tick text, .violin-unit { opacity: 0.75; }
.violin-hit { fill: transparent; }
.violin-shape { fill: #2a78d6; fill-opacity: 0.28; stroke: #2a78d6; }
.violin-line { stroke: #2a78d6; stroke-width: 1.5; }
.violin-box { fill: var(--p-content-background, #fff); stroke: #2a78d6; stroke-width: 1.5; }
.violin-median { stroke: #2a78d6; stroke-width: 3; }
.violin-data line { stroke: currentColor; stroke-width: 2; }
.violin-data circle { fill: currentColor; }
.violin-values { margin-top: 0.3rem; font-size: 0.8rem; }
.violin-values th, .violin-values td { padding: 0.15rem 0.8rem 0.15rem 0; text-align: left; white-space: nowrap; }
</style>
