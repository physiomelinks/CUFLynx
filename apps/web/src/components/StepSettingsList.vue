<script setup>
// The settings of each step of the open workflow, under the global ones in Settings: the open
// step's shown, the others' folded. Read only: a step's settings are changed in its panel.
import { FROM_LABELS, settingText } from '../lib/stepSettings'

defineProps({
  steps: { type: Array, required: true }, // the workflow file's steps
  settings: { type: Object, default: () => ({}) }, // {step id: rows}
  openStep: { type: String, default: null },
})
const label = (row) => (row.block && row.block !== 'solver_info' ? `${row.block}: ${row.key}` : row.key)
</script>

<template>
  <!-- keyed by the open step, so opening another one folds and unfolds them again -->
  <details
    v-for="s in steps"
    :key="`${s.id}:${s.id === openStep}`"
    class="step-settings"
    :open="s.id === openStep"
    :data-testid="`step-settings-${s.id}`"
  >
    <summary>
      <strong>{{ s.id }}</strong> <span class="quiet">{{ s.kind ?? 'calibration' }}{{ s.id === openStep ? ', open' : '' }}</span>
    </summary>
    <table v-if="settings[s.id]?.length">
      <tbody>
        <tr v-for="row in settings[s.id]" :key="label(row)" :class="{ own: row.from === 'step' }">
          <td>{{ label(row) }}</td>
          <td class="value">{{ settingText(row.value) }}</td>
          <td class="quiet">{{ FROM_LABELS[row.from] }}</td>
        </tr>
      </tbody>
    </table>
    <p v-else class="quiet">No settings of its own, and it runs no model.</p>
  </details>
</template>

<style scoped>
.step-settings {
  border: 1px solid var(--p-content-border-color, #333);
  border-radius: 4px;
  padding: 0.4rem 0.6rem;
  font-size: 0.85rem;
}
summary {
  cursor: pointer;
}
table {
  width: 100%;
  margin-top: 0.4rem;
  border-collapse: collapse;
}
td {
  padding: 0.15rem 0.6rem 0.15rem 0;
  vertical-align: top;
}
.value {
  overflow-wrap: anywhere;
}
.own .value {
  font-weight: 600;
}
.quiet {
  opacity: 0.65;
}
</style>
