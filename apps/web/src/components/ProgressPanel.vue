<script setup>
import { computed, ref } from 'vue'
import { Line } from 'vue-chartjs'
import {
  Chart as ChartJS,
  LinearScale,
  LogarithmicScale,
  PointElement,
  LineElement,
  LineController,
  Filler,
  Legend,
  Tooltip,
} from 'chart.js'
import { PALETTE, shadeForStart } from '../lib/plot'
import MCMCProgress from './MCMCProgress.vue'
import WorkflowRunProgress from './WorkflowRunProgress.vue'
import RunPhases from './RunPhases.vue'
import SobolPairs from './SobolPairs.vue'
import SobolConvergence from './SobolConvergence.vue'
import { vFold } from '../lib/vFold'

ChartJS.register(
  LinearScale,
  LogarithmicScale,
  PointElement,
  LineElement,
  LineController,
  Filler,
  Legend,
  Tooltip,
)

// ---------------------------------------------------------------------------
// Data cursor (issue #179)
//
// The lines are drawn with pointRadius: 0, and Chart.js's default hover mode
// requires the pointer to intersect a point -- so there was nothing to hover
// and the tooltips, though registered, were effectively unreachable. Every
// chart below therefore uses index mode without intersection: hover anywhere
// and you get the values at that generation/iteration.
// ---------------------------------------------------------------------------
const CURSOR_INTERACTION = { mode: 'index', intersect: false }

// The vertical line that makes it a cursor rather than a floating box. Chart.js
// ships no crosshair, and it is a few lines to draw one against the active
// element's x.
const crosshair = {
  id: 'cuflynx-crosshair',
  afterDatasetsDraw(chart) {
    const active = chart.tooltip?.getActiveElements?.() ?? []
    if (!active.length) return
    const { ctx, chartArea } = chart
    const x = active[0].element.x
    ctx.save()
    ctx.beginPath()
    ctx.moveTo(x, chartArea.top)
    ctx.lineTo(x, chartArea.bottom)
    ctx.lineWidth = 1
    ctx.setLineDash([4, 3])
    ctx.strokeStyle = 'rgba(120, 120, 120, 0.9)'
    ctx.stroke()
    ctx.restore()
  },
}

/**
 * A number as a reader needs it, not as toLocaleString gives it.
 *
 * The whole point of the cursor is reading an *exact* value: a cost of 1.2e-7
 * rendered as "0" answers nothing, and Chart.js's default formatting does that.
 */
function exact(v) {
  if (v == null || !Number.isFinite(v)) return '—'
  const abs = Math.abs(v)
  if (abs !== 0 && (abs < 1e-4 || abs >= 1e6)) return v.toExponential(4)
  return String(Number(v.toPrecision(6)))
}

const props = defineProps({
  // [[best, …up to top-10], …] one row per generation
  costHistory: { type: Array, default: () => [] },
  // display-friendly param names (one per param)
  paramNames: { type: Array, default: () => [] },
  // [[v0, v1, …], …] normalised best param values, one row per generation
  paramHistory: { type: Array, default: () => [] },
  // Per-start cost curves for multi-start gradient descent:
  // startCosts[start] = [cost per iteration]. Empty for GA / single-start runs.
  startCosts: { type: Array, default: () => [] },
  // Per-start parameter trajectories for multi-start gradient descent:
  // { param_names, starts } where starts[start][iteration] = [val per param].
  startParams: { type: Object, default: () => ({ param_names: [], starts: [] }) },
  // qname -> { min, max, … } from params_for_id, used to normalise the per-start
  // parameter plot to [0, 1] against each param's allowable range.
  paramSpecs: { type: Object, default: () => ({}) },
  // Cost-gradient (dJ/dp) history for gradient-based runs (CA #296). Single-start:
  // one gradient vector per iteration ([[dJ/dp per param], …]). Empty otherwise.
  gradHistory: { type: Array, default: () => [] },
  // Multi-start cost-gradient trajectories: { param_names, starts } where
  // starts[start][iteration] = [dJ/dp per param]. Empty for GA / single-start runs.
  startGrads: { type: Object, default: () => ({ param_names: [], starts: [] }) },
  // The growing MCMC chain, as /api/uq/{job}/progress returns it (#244). Null until the run
  // writes its first checkpoint; `uqRunning` distinguishes "not started" from "not yet".
  uqProgress: { type: Object, default: null },
  uqRunning: { type: Boolean, default: false },
  // The UQ run's state, so a finished run keeps its section (and can explain an empty one).
  uqState: { type: String, default: 'idle' },
  // qname -> plotting name, shared with the Analysis panel's posteriors.
  paramLabels: { type: Object, default: () => ({}) },
  // CA's progress files (CA #702) of the last run of each analysis that writes one, as its
  // status poll read them: an emulator training, a parameter reduction's Sobol run, a
  // profile likelihood and a Sobol analysis. Null when there is none.
  emulatorProgress: { type: Object, default: null },
  reductionProgress: { type: Object, default: null },
  profileProgress: { type: Object, default: null },
  sensitivityProgress: { type: Object, default: null },
  // A Sobol run's `{ design, convergence }` (`/sobol-progress`), for the pairs and
  // convergence plots: the reduction's and the Sobol analysis'.
  reductionSobol: { type: Object, default: null },
  sensitivitySobol: { type: Object, default: null },
  // The last workflow run (WorkflowRunProgress): its steps, state and error; and the step
  // whose calibration the Calibration section is showing, while one runs.
  workflowRun: { type: Object, default: null },
  workflowStep: { type: String, default: null },
})

// Clicking a point sets the sliders to that point's parameters (#272):
// { labels, values (real units), source } for App to resolve onto the sliders.
const emit = defineEmits(['set-params'])

const hasIdentifiability = computed(() => !!(props.reductionProgress || props.profileProgress))
const hasAnything = computed(
  () =>
    hasData.value ||
    hasMCMC.value ||
    !!props.emulatorProgress ||
    !!props.workflowRun?.steps?.length ||
    hasIdentifiability.value ||
    !!props.sensitivityProgress,
)

// Something to draw on the cost chart. Bayesian optimisation records no cost per generation
// (libcuflynx writes only its best parameters as they improve), nor does CMA-ES in a
// libcuflynx before CA #736, so such a run has a parameter history and no cost one.
const hasCost = computed(
  () => props.costHistory.length > 0 || multiStart.value || hasGradient.value,
)
const hasData = computed(
  () => hasCost.value || hasStartParams.value || props.paramHistory.length > 0,
)

// An MCMC run produces no cost history, so the calibration charts above stay empty for it --
// the chain is its progress, and it is what should be on screen while it samples.
const uqFinished = computed(() => ['done', 'error', 'cancelled'].includes(props.uqState))
const hasMCMC = computed(
  () => props.uqRunning || uqFinished.value || (props.uqProgress?.steps ?? 0) > 0,
)
// Multi-start when CA emitted per-start cost curves with more than one start.
const multiStart = computed(
  () => props.startCosts.length > 0 && props.startCosts.some((c) => c && c.length),
)
const generations = computed(() => props.costHistory.map((_, i) => i))

// Multi-start: one cost-vs-iteration line per start. Single-start / GA: the
// best-cost line plus a shaded band over each generation's top-10 spread.
const costData = computed(() => {
  if (multiStart.value) {
    const n = props.startCosts.length
    const maxLen = Math.max(...props.startCosts.map((c) => (c ? c.length : 0)))
    // One line per start, all shades of a single base colour (start 0 darkest),
    // to match the per-parameter multi-start plot below.
    return {
      labels: Array.from({ length: maxLen }, (_, i) => i),
      datasets: props.startCosts.map((curve, i) => ({
        label: `start ${i}`,
        data: curve ?? [],
        borderColor: shadeForStart(PALETTE[0], i, n),
        backgroundColor: shadeForStart(PALETTE[0], i, n),
        borderWidth: 2,
        pointRadius: 0,
      })),
    }
  }
  const best = props.costHistory.map((row) => row[0])
  const worst = props.costHistory.map((row) => Math.max(...row))
  return {
    labels: generations.value,
    datasets: [
      {
        label: 'best cost',
        data: best,
        borderColor: PALETTE[0],
        backgroundColor: PALETTE[0],
        borderWidth: 2,
        pointRadius: 0,
        order: 0,
      },
      // Band: draw the worst (top-10 max) then fill down to the best line.
      {
        label: 'top-10 best',
        data: worst,
        borderColor: 'transparent',
        backgroundColor: 'rgba(91, 155, 213, 0.15)',
        pointRadius: 0,
        fill: '-1',
        order: 1,
      },
    ],
  }
})

// --- Cost gradient (issue #86) ---------------------------------------------
// Gradient-based (L-BFGS-B) runs stream dJ/dp per iteration (CA #296). The
// gradient is a vector, so to plot it "just like the cost" (one scalar curve per
// start, or a single line) reduce each iterate's vector to its infinity norm
// (max |component|) — the same measure CA prints as |grad|_inf and which decays
// to 0 as the descent reaches a stationary point.
function infNorm(vec) {
  if (!Array.isArray(vec)) return undefined
  let m = 0
  for (const v of vec) {
    const a = Math.abs(v)
    if (a > m) m = a
  }
  return m
}

// Single-start |grad|_inf per iteration.
const gradMagHistory = computed(() => (props.gradHistory ?? []).map(infNorm))
// Multi-start |grad|_inf per iteration, one curve per start (mirrors startCosts).
const startGradCurves = computed(() =>
  (props.startGrads?.starts ?? []).map((start) => (start ?? []).map(infNorm)),
)
// Gradient data is present only for gradient-based runs; the toggle hides otherwise.
const hasGradient = computed(
  () => gradMagHistory.value.length > 0 || startGradCurves.value.some((c) => c && c.length),
)

// Plotted quantity: 'cost' (default) or 'gradient'. Force cost when no gradient.
const metric = ref('cost')
const activeMetric = computed(() => (hasGradient.value ? metric.value : 'cost'))
function setMetric(m) {
  metric.value = m
}

// Top-chart y-axis scale, user-toggleable. Cost spans orders of magnitude, so log
// is the default; the gradient magnitude decays toward 0 (which a log scale drops),
// so switch the default to linear when the gradient is shown. An explicit user
// choice sticks until they change it.
const yScaleChoice = ref(null) // null = follow the per-metric default; else 'log' | 'linear'
const yScale = computed(
  () => yScaleChoice.value ?? (activeMetric.value === 'gradient' ? 'linear' : 'log'),
)
function setYScale(s) {
  yScaleChoice.value = s
}

// Gradient magnitude plotted exactly like the cost: one line per start for
// multi-start, a single line for single-start (no top-10 band — L-BFGS-B has a
// single trajectory).
const gradData = computed(() => {
  if (multiStart.value) {
    const curves = startGradCurves.value
    const n = curves.length
    const maxLen = Math.max(0, ...curves.map((c) => (c ? c.length : 0)))
    return {
      labels: Array.from({ length: maxLen }, (_, i) => i),
      datasets: curves.map((curve, i) => ({
        label: `start ${i}`,
        data: curve ?? [],
        borderColor: shadeForStart(PALETTE[0], i, n),
        backgroundColor: shadeForStart(PALETTE[0], i, n),
        borderWidth: 2,
        pointRadius: 0,
      })),
    }
  }
  return {
    labels: gradMagHistory.value.map((_, i) => i),
    datasets: [
      {
        label: '|gradient|',
        data: gradMagHistory.value,
        borderColor: PALETTE[0],
        backgroundColor: PALETTE[0],
        borderWidth: 2,
        pointRadius: 0,
      },
    ],
  }
})

// The series the top chart draws, switched by the cost/gradient toggle.
const displayData = computed(() =>
  activeMetric.value === 'gradient' ? gradData.value : costData.value,
)

// Multi-start parameter trajectories: each parameter a distinct colour, each
// start a distinct shade of that colour (start 0 darkest). P×S lines total.
const hasStartParams = computed(
  () =>
    (props.startParams?.param_names ?? []).length > 0 &&
    (props.startParams?.starts ?? []).some((c) => c && c.length),
)

// CA labels the streamed params `vessel param` (its qname with '/' -> ' '), so
// index the params_for_id ranges by that same form to look up each param's
// allowable [min, max].
const rangesByLabel = computed(() => {
  const out = {}
  for (const [qname, spec] of Object.entries(props.paramSpecs ?? {})) {
    if (spec && Number.isFinite(spec.min) && Number.isFinite(spec.max)) {
      out[String(qname).replaceAll('/', ' ')] = spec
    }
  }
  return out
})

// Normalise a value to [0, 1] against its param range (0 = min, 1 = max). Falls
// back to the raw value when the range is unknown or degenerate.
function normToRange(v, range) {
  if (v == null || !range) return v
  const span = range.max - range.min
  if (!(span > 0)) return v
  return (v - range.min) / span
}

const startParamData = computed(() => {
  const names = props.startParams?.param_names ?? []
  const starts = props.startParams?.starts ?? []
  const ranges = rangesByLabel.value
  const n = starts.length
  const maxLen = Math.max(0, ...starts.map((c) => (c ? c.length : 0)))
  const datasets = []
  names.forEach((name, p) => {
    const base = PALETTE[p % PALETTE.length]
    const range = ranges[name]
    starts.forEach((curve, s) => {
      datasets.push({
        label: name,
        data: (curve ?? []).map((row) =>
          Array.isArray(row) ? normToRange(row[p], range) : undefined,
        ),
        borderColor: shadeForStart(base, s, n),
        backgroundColor: shadeForStart(base, s, n),
        borderWidth: 2,
        pointRadius: 0,
        // Legend shows one entry per parameter (its start-0 base colour).
        _legend: s === 0,
      })
    })
  })
  return { labels: Array.from({ length: maxLen }, (_, i) => i), datasets }
})

// The actual parameter value behind a normalised one. CA normalises linearly
// (utility_funcs.Normalise_class: y = x*(max-min) + min), so this inverts it;
// without a known range there is nothing to invert and the normalised value is
// all we can honestly show.
function actualValue(norm, range) {
  if (norm == null || !Number.isFinite(norm) || !range) return null
  const span = range.max - range.min
  if (!(span > 0)) return null
  return range.min + norm * span
}

// "name: 1.234e-3 (0.42 of range)" -- the exact value the user asked for, with
// the normalised one kept because that is what the y axis shows.
function paramReadout(name, norm, ranges) {
  const actual = actualValue(norm, ranges[name])
  if (actual == null) return `${name}: ${exact(norm)}`
  return `${name}: ${exact(actual)} (${Number(norm).toFixed(3)} of range)`
}

// CA writes best_param_vals_history.csv normalised, with its qname '/' replaced
// by a space, so index the ranges the same way the multi-start plot does.
const rangesByGaLabel = computed(() => {
  const out = {}
  for (const [qname, spec] of Object.entries(props.paramSpecs ?? {})) {
    if (spec && Number.isFinite(spec.min) && Number.isFinite(spec.max)) {
      out[String(qname).replaceAll('/', ' ')] = spec
      out[String(qname)] = spec
    }
  }
  return out
})

const paramData = computed(() => ({
  labels: props.paramHistory.map((_, i) => i),
  datasets: props.paramNames.map((name, i) => ({
    label: name,
    data: props.paramHistory.map((row) => row[i]),
    borderColor: PALETTE[i % PALETTE.length],
    backgroundColor: PALETTE[i % PALETTE.length],
    borderWidth: 2,
    pointRadius: 0,
  })),
}))

// ---- Click a point to set the parameters to it (#272) ----------------------
// A single-start run has one parameter set per generation, so the click's
// generation decides it. With several starts the line nearest the click picks
// the start; the per-start parameter chart orders its lines parameter-major.
function emitGeneration(gen) {
  const row = props.paramHistory[gen]
  if (!Array.isArray(row)) return
  const ranges = rangesByGaLabel.value
  emit('set-params', {
    labels: props.paramNames,
    values: props.paramNames.map((n, i) => actualValue(row[i], ranges[n])),
    source: `generation ${gen}`,
  })
}

function emitStart(start, iteration) {
  const row = props.startParams?.starts?.[start]?.[iteration]
  if (!Array.isArray(row)) return
  emit('set-params', {
    labels: props.startParams.param_names,
    values: row,
    source: `start ${start}, iteration ${iteration}`,
  })
}

function nearest(evt, chart) {
  return chart.getElementsAtEventForMode(evt, 'nearest', { intersect: false }, false)[0]
}

function onCostClick(evt, elements, chart) {
  if (!multiStart.value) {
    if (elements[0]) emitGeneration(elements[0].index)
    return
  }
  const hit = nearest(evt, chart)
  if (hit) emitStart(hit.datasetIndex, hit.index)
}

function onStartParamClick(evt, _elements, chart) {
  const hit = nearest(evt, chart)
  const n = props.startParams?.starts?.length ?? 0
  if (hit && n) emitStart(hit.datasetIndex % n, hit.index)
}

function onGenerationClick(_evt, elements) {
  if (elements[0]) emitGeneration(elements[0].index)
}

// X axis is "iteration" for multi-start gradient descent, "generation" for GA.
const xLabel = computed(() => (multiStart.value ? 'iteration' : 'generation'))
const costOptions = computed(() => ({
  responsive: true,
  maintainAspectRatio: false,
  animation: false,
  scales: {
    x: {
      type: 'linear',
      title: { display: true, text: xLabel.value },
      // Iterations/generations are whole numbers — no fractional ticks.
      ticks: { stepSize: 1, precision: 0 },
    },
    // Log or linear per the user's y-axis toggle (default: log for cost, linear
    // for the gradient magnitude, which decays toward 0 a log scale can't render).
    y: {
      type: yScale.value === 'log' ? 'logarithmic' : 'linear',
      title: {
        display: true,
        text: activeMetric.value === 'gradient' ? 'cost gradient (|grad|∞)' : 'cost',
      },
    },
  },
  interaction: CURSOR_INTERACTION,
  onClick: onCostClick,
  plugins: {
    legend: { display: true, position: 'bottom' },
    tooltip: {
      callbacks: {
        title: (items) => `${xLabel.value} ${items[0]?.label ?? ''}`,
        label: (item) => `${item.dataset.label}: ${exact(item.parsed.y)}`,
        // Issue #179: the parameters that produced this cost, at the point the
        // cursor is on. Only for a single-start run -- with several starts a
        // generation does not identify one parameter set, and the per-start
        // parameter chart below answers it without guessing.
        afterBody: (items) => {
          if (multiStart.value) return []
          const gen = items[0]?.dataIndex
          const row = props.paramHistory[gen]
          if (!Array.isArray(row)) return []
          const ranges = rangesByGaLabel.value
          return ['', ...props.paramNames.map((n, i) => paramReadout(n, row[i], ranges))]
        },
      },
    },
  },
}))

// Heading + axis wording for the top chart, tracking the cost/gradient toggle.
const metricLabel = computed(() => (activeMetric.value === 'gradient' ? 'cost gradient' : 'cost'))

// Parameter values vs iteration, normalised to each param's params_for_id range
// (0 = min, 1 = max). Legend lists each parameter once, via its start-0 dataset,
// so P×S lines don't flood it.
const startParamOptions = {
  responsive: true,
  maintainAspectRatio: false,
  animation: false,
  scales: {
    x: {
      type: 'linear',
      title: { display: true, text: 'iteration' },
      ticks: { stepSize: 1, precision: 0 },
    },
    y: {
      type: 'linear',
      min: 0,
      max: 1,
      title: { display: true, text: 'normalised value' },
    },
  },
  interaction: CURSOR_INTERACTION,
  onClick: onStartParamClick,
  plugins: {
    legend: {
      display: true,
      position: 'bottom',
      labels: { filter: (item, data) => data.datasets[item.datasetIndex]?._legend !== false },
    },
    tooltip: {
      callbacks: {
        title: (items) => `iteration ${items[0]?.label ?? ''}`,
        // The axis is normalised, so the raw y is 0..1; the value the user
        // wants to read is the parameter's own.
        label: (item) =>
          paramReadout(item.dataset.label, item.parsed.y, rangesByLabel.value),
      },
    },
  },
}

const paramOptions = {
  responsive: true,
  maintainAspectRatio: false,
  animation: false,
  scales: {
    x: {
      type: 'linear',
      title: { display: true, text: 'generation' },
      // Generations are whole numbers — no fractional ticks on the x axis.
      ticks: { stepSize: 1, precision: 0 },
    },
    y: {
      type: 'linear',
      min: 0,
      max: 1,
      title: { display: true, text: 'normalised value' },
    },
  },
  interaction: CURSOR_INTERACTION,
  onClick: onGenerationClick,
  plugins: {
    legend: { display: true, position: 'bottom' },
    tooltip: {
      callbacks: {
        title: (items) => `generation ${items[0]?.label ?? ''}`,
        label: (item) =>
          paramReadout(item.dataset.label, item.parsed.y, rangesByGaLabel.value),
      },
    },
  },
}
</script>

<template>
  <div class="progress-panel" data-testid="progress-panel">
    <p v-if="!hasAnything" class="empty-hint">
      Run an analysis to see how far it is: emulator training, parameter reduction, profile
      likelihood, sensitivity, calibration or UQ.
    </p>

    <WorkflowRunProgress
      v-if="workflowRun"
      :steps="workflowRun.steps"
      :state="workflowRun.state"
      :error="workflowRun.error"
    />

    <!-- The sections follow the Analysis tab's headings, in the order of the left-hand tabs. -->
    <section v-if="emulatorProgress" v-fold class="progress-section" data-testid="progress-emulator">
      <h2>Emulator</h2>
      <RunPhases :progress="emulatorProgress" />
    </section>

    <section v-if="hasIdentifiability" v-fold class="progress-section"
             data-testid="progress-identifiability">
      <h2>Identifiability</h2>
      <template v-if="reductionProgress">
        <h3>Parameter reduction: Sobol run</h3>
        <RunPhases :progress="reductionProgress" />
        <SobolPairs v-if="reductionSobol?.design" :design="reductionSobol.design"
                    :labels="paramLabels" />
        <SobolConvergence v-if="reductionSobol?.convergence"
                          :convergence="reductionSobol.convergence" :labels="paramLabels" />
      </template>
      <template v-if="profileProgress">
        <h3>Profile likelihood: points per parameter</h3>
        <RunPhases :progress="profileProgress" :labels="paramLabels" />
      </template>
    </section>

    <section v-if="sensitivityProgress" v-fold class="progress-section"
             data-testid="progress-sensitivity">
      <h2>Sensitivity</h2>
      <RunPhases :progress="sensitivityProgress" />
      <template v-if="sensitivitySobol?.design">
        <h3>Samples, one parameter against another</h3>
        <SobolPairs :design="sensitivitySobol.design" :labels="paramLabels" />
      </template>
      <template v-if="sensitivitySobol?.convergence">
        <h3>Convergence of the indices</h3>
        <SobolConvergence :convergence="sensitivitySobol.convergence" :labels="paramLabels" />
      </template>
    </section>

    <section v-if="hasData" v-fold class="progress-section" data-testid="progress-calibration">
      <h2>Calibration<template v-if="workflowStep">: workflow step {{ workflowStep }}</template></h2>
      <p v-if="!hasCost" class="empty-hint" data-testid="progress-no-cost">
        This method records no cost per generation, only its best parameter values as they
        improve (below). The best cost is under Analysis when the run ends.
      </p>
      <p class="click-hint" data-testid="progress-click-hint">
        Click a point on these plots to set the parameters to it.
      </p>
      <section v-if="hasCost" class="progress-chart">
        <div class="chart-head">
          <h3>{{ metricLabel === 'cost' ? 'Cost' : 'Cost gradient' }} vs {{ xLabel }}</h3>
          <!-- Gradient-based runs stream the cost gradient too (CA #296); let the
               user toggle the plotted quantity. Hidden for GA / population runs. -->
          <div v-if="hasGradient" class="metric-toggle" data-testid="metric-toggle">
            <button
              type="button"
              data-testid="metric-cost"
              :class="{ active: activeMetric === 'cost' }"
              @click="setMetric('cost')"
            >
              Cost
            </button>
            <button
              type="button"
              data-testid="metric-gradient"
              :class="{ active: activeMetric === 'gradient' }"
              @click="setMetric('gradient')"
            >
              Gradient
            </button>
          </div>
          <!-- Y-axis scale: log (default for cost) or linear. -->
          <div class="metric-toggle" data-testid="yscale-toggle">
            <button
              type="button"
              data-testid="yscale-log"
              :class="{ active: yScale === 'log' }"
              @click="setYScale('log')"
            >
              Log
            </button>
            <button
              type="button"
              data-testid="yscale-linear"
              :class="{ active: yScale === 'linear' }"
              @click="setYScale('linear')"
            >
              Linear
            </button>
          </div>
        </div>
        <div class="chart-box">
          <Line :data="displayData" :options="costOptions" :plugins="[crosshair]" />
        </div>
      </section>
      <section v-if="hasStartParams" class="progress-chart">
        <h3>Normalised parameter values vs iteration (per start)</h3>
        <div class="chart-box">
          <Line :data="startParamData" :options="startParamOptions" :plugins="[crosshair]" />
        </div>
      </section>
      <section v-if="paramHistory.length" class="progress-chart">
        <h3>Best parameter values vs generation</h3>
        <div class="chart-box">
          <Line :data="paramData" :options="paramOptions" :plugins="[crosshair]" />
        </div>
      </section>
    </section>

    <section v-if="hasMCMC" v-fold class="progress-section" data-testid="progress-uq">
      <h2>UQ</h2>
      <MCMCProgress
        :progress="uqProgress"
        :running="uqRunning"
        :finished="uqFinished"
        :param-labels="paramLabels"
      />
    </section>
  </div>
</template>

<style scoped>
/* v-fold: a heading folds its section; a folded section shows its heading alone */
.fold-head {
  cursor: pointer;
  user-select: none;
}
.fold-head::before {
  content: '▾ ';
  opacity: 0.6;
}
[data-folded] > .fold-head::before {
  content: '▸ ';
}
[data-folded] > :not(.fold-head) {
  display: none !important;
}
.progress-section {
  display: flex;
  flex-direction: column;
  gap: 0.6rem;
}
.progress-section > h2 {
  margin: 0;
  font-size: 1.05rem;
  font-weight: 600;
  border-bottom: 1px solid var(--p-content-border-color, #333);
  padding-bottom: 0.25rem;
}
.progress-section > h3 {
  margin: 0.4rem 0 0;
  font-size: 0.95rem;
  font-weight: 600;
}
.progress-panel {
  display: flex;
  flex-direction: column;
  gap: 1rem;
  padding: 0.5rem;
}
.progress-chart h3 {
  margin: 0 0 0.5rem;
  font-size: 0.95rem;
  font-weight: 600;
}
.chart-head {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
/* Push the toggles to the right; the heading takes the remaining space. */
.chart-head h3 {
  margin-right: auto;
}
.metric-toggle {
  display: inline-flex;
  margin-bottom: 0.5rem;
  border: 1px solid var(--p-content-border-color, #333);
  border-radius: 6px;
  overflow: hidden;
}
.metric-toggle button {
  border: none;
  background: transparent;
  color: inherit;
  padding: 0.2rem 0.6rem;
  font-size: 0.8rem;
  cursor: pointer;
}
.metric-toggle button.active {
  background: var(--p-primary-color, #5b9bd5);
  color: #fff;
}
.chart-box {
  height: 300px;
  border: 1px solid var(--p-content-border-color, #333);
  border-radius: 6px;
  padding: 0.5rem;
}
.empty-hint {
  opacity: 0.6;
  padding: 1rem;
}
.progress-chart .chart-box {
  cursor: pointer;
}
.click-hint {
  margin: 0;
  font-size: 0.85rem;
  opacity: 0.7;
}
</style>
