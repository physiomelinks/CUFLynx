<script setup>
import { Bar } from 'vue-chartjs'
import { Chart as ChartJS, BarController, BarElement, CategoryScale, LinearScale, Tooltip } from 'chart.js'
import { PALETTE, withAlpha } from '../lib/plot'
import { fmtSigFigs } from '../lib/format'

/**
 * An experiment's observables that are not drawn on a trace (#8): one small bar chart per item, the target with its
 * ± std beside the model's value, each on its own axis since their units differ,
 * with both numbers written under it (a model value of 0 draws no bar). `bars` come from `metricCell`.
 */
ChartJS.register(BarController, BarElement, CategoryScale, LinearScale, Tooltip)

defineProps({
  bars: { type: Array, default: () => [] },
  title: { type: String, default: '' },
  maximizable: { type: Boolean, default: false },
  maximized: { type: Boolean, default: false },
})
defineEmits(['toggle-maximize'])

const OBS = PALETTE[0]
const MODEL = PALETTE[1]

/** Draws `options.plugins.errorBars.std` as a capped whisker on the first (target) bar. */
const errorBars = {
  id: 'errorBars',
  afterDatasetsDraw(chart, _args, opts) {
    const std = opts?.std
    const bar = chart.getDatasetMeta(0).data[0]
    const value = chart.data.datasets[0].data[0]
    if (std == null || value == null || !bar) return
    const y = chart.scales.y
    const [lo, hi] = [y.getPixelForValue(value - std), y.getPixelForValue(value + std)]
    const cap = bar.width / 4
    const ctx = chart.ctx
    ctx.save()
    ctx.strokeStyle = opts.color
    ctx.lineWidth = 1.5
    ctx.beginPath()
    for (const [x0, y0, x1, y1] of [
      [bar.x, lo, bar.x, hi],
      [bar.x - cap, lo, bar.x + cap, lo],
      [bar.x - cap, hi, bar.x + cap, hi],
    ]) {
      ctx.moveTo(x0, y0)
      ctx.lineTo(x1, y1)
    }
    ctx.stroke()
    ctx.restore()
  },
}

function chartData(b) {
  return {
    labels: ['data', 'model'],
    datasets: [
      {
        data: [b.observed, b.model],
        backgroundColor: [withAlpha(OBS, 0.35), MODEL],
        borderColor: [OBS, MODEL],
        borderWidth: 1.5,
      },
    ],
  }
}

function chartOptions(b) {
  const values = [b.observed, b.model].filter((v) => v != null)
  if (b.observed != null && b.std != null) values.push(b.observed + b.std, b.observed - b.std)
  return {
    responsive: true,
    maintainAspectRatio: false,
    animation: false,
    scales: {
      x: { grid: { display: false } },
      y: {
        suggestedMin: Math.min(0, ...values),
        suggestedMax: Math.max(0, ...values),
        title: { display: !!b.unit, text: b.unit },
        ticks: { maxTicksLimit: 4, callback: (v) => fmtSigFigs(v, 3) },
      },
    },
    plugins: {
      legend: { display: false },
      errorBars: { std: b.std, color: OBS },
      tooltip: {
        callbacks: {
          label: (c) =>
            c.dataIndex === 0 && b.std != null
              ? `${fmtSigFigs(c.raw, 4)} ± ${fmtSigFigs(b.std, 3)} ${b.unit}`
              : `${fmtSigFigs(c.raw, 4)} ${b.unit}`,
        },
      },
    },
  }
}
</script>

<template>
  <section class="metric-panel" :class="{ maximized }" data-testid="metric-panel">
    <div class="plot-head">
      <h3 v-if="title" class="plot-title">{{ title }}</h3>
      <span class="metric-key"><i class="swatch obs" /> data ± std <i class="swatch model" /> model</span>
      <button
        v-if="maximizable"
        type="button"
        class="plot-maximize"
        :title="maximized ? 'Restore plot' : 'Maximize plot'"
        :aria-label="maximized ? 'Restore plot' : 'Maximize plot'"
        :aria-pressed="maximized"
        data-testid="metric-maximize"
        @click="$emit('toggle-maximize')"
      >
        <i :class="maximized ? 'pi pi-window-minimize' : 'pi pi-window-maximize'" />
      </button>
    </div>
    <div class="metric-grid">
      <figure v-for="(b, i) in bars" :key="i" class="metric" data-testid="metric-bar">
        <figcaption :title="b.name || b.label" data-testid="metric-label">{{ b.label }}</figcaption>
        <div class="metric-chart">
          <Bar :data="chartData(b)" :options="chartOptions(b)" :plugins="[errorBars]" />
        </div>
        <small class="metric-values" data-testid="metric-values">
          <template v-if="b.observed != null">
            data {{ fmtSigFigs(b.observed, 3) }}<template v-if="b.std != null"> ± {{ fmtSigFigs(b.std, 3) }}</template>
          </template>
          <template v-else>no target</template>
          · model
          <template v-if="b.model != null">{{ fmtSigFigs(b.model, 3) }}</template>
          <span v-else data-testid="metric-no-model">no value yet</span>
          {{ b.unit }}
        </small>
      </figure>
    </div>
  </section>
</template>

<style scoped>
.metric-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
  padding: 0.5rem;
}
/* The same head as PlotPanel's and ImagePanel's. */
.plot-head {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  margin: 0 0 0.25rem;
}
.plot-title {
  margin: 0;
  font-size: 0.8rem;
  font-weight: 600;
  opacity: 0.85;
}
.metric-key {
  font-size: 0.7rem;
  opacity: 0.8;
}
.swatch {
  display: inline-block;
  width: 0.7rem;
  height: 0.7rem;
  vertical-align: -0.1rem;
  margin-left: 0.3rem;
}
.swatch.obs {
  background: rgba(91, 155, 213, 0.35);
  border: 1.5px solid #5b9bd5;
}
.swatch.model {
  background: #ed7d31;
}
.plot-maximize {
  margin-left: auto;
  border: none;
  background: none;
  color: inherit;
  cursor: pointer;
  opacity: 0.5;
  font-size: 0.8rem;
  line-height: 1;
}
.plot-maximize:hover {
  opacity: 1;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(9rem, 1fr));
  gap: 0.5rem;
  flex: 1;
  overflow: auto;
}
.metric {
  margin: 0;
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.metric figcaption {
  font-size: 0.72rem;
  overflow-wrap: anywhere;
}
.metric-chart {
  position: relative;
  height: 9rem;
}
.metric-values {
  font-size: 0.68rem;
  opacity: 0.7;
}
</style>
