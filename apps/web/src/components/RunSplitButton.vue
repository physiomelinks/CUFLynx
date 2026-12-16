<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import Button from 'primevue/button'

/**
 * A left panel's Run button. With no workflow step open (`step` null) it is the panel's
 * own Run: a click emits `run(null)`. With a step open ("Editing") it is a split button like
 * the Workflow view's Run: "Run only <step>", and in its menu Run what's left / Run from
 * here / Run up to here and Write calibrated values. A click emits `run(which)`, `which` as
 * the Workflow view's run takes it ({only | fromStep | toStep | staleOnly, writeCalibrated});
 * the caller writes the panel's settings to the step first, so the run is what the panel
 * shows.
 */
const props = defineProps({
  label: { type: String, default: 'Run' },
  icon: { type: String, default: 'pi pi-play' },
  // the main button's data-testid; the menu's are `<testid>-more`, `-menu`, `-left`, ...
  testid: { type: String, required: true },
  disabled: { type: Boolean, default: false },
  // the id of the workflow step this panel's settings are of, or null
  step: { type: String, default: null },
  // whether a complete run writes the calibrated values, until the menu's box is changed
  writeCalibratedDefault: { type: Boolean, default: false },
})
const emit = defineEmits(['run'])

const menu = ref(false)
const split = ref(null)
const writeChoice = ref(null)
function onOutside(event) {
  if (menu.value && !split.value?.contains(event.target)) menu.value = false
}
onMounted(() => document.addEventListener('pointerdown', onOutside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onOutside))

function run(which) {
  menu.value = false
  if (!props.step) return emit('run', null)
  emit('run', { ...which, writeCalibrated: writeChoice.value ?? props.writeCalibratedDefault })
}
</script>

<template>
  <Button
    v-if="!step"
    :label="label"
    :icon="icon"
    size="small"
    :data-testid="testid"
    :disabled="disabled"
    @click="run()"
  />
  <div v-else ref="split" class="run-split">
    <Button
      :label="`Run only ${step}`"
      :icon="icon"
      size="small"
      class="run-split-main"
      :title="`Write these settings to ${step}, then run ${step} alone, from the results it takes`"
      :data-testid="testid"
      :disabled="disabled"
      @click="run({ only: step })"
    />
    <Button
      icon="pi pi-chevron-down"
      size="small"
      class="run-split-more"
      aria-label="More ways to run"
      :title="`Other runs of the workflow with these settings written to ${step}`"
      aria-haspopup="menu"
      :aria-expanded="menu"
      :data-testid="`${testid}-more`"
      :disabled="disabled"
      @click="menu = !menu"
    />
    <div v-if="menu" class="run-split-menu" :data-testid="`${testid}-menu`">
      <label class="run-split-check">
        <input
          type="checkbox"
          :checked="writeChoice ?? writeCalibratedDefault"
          :data-testid="`${testid}-write-calibrated`"
          @change="writeChoice = $event.target.checked"
        />
        Write calibrated values
      </label>
      <div class="run-split-sep" role="separator" />
      <div class="run-split-head">{{ step }}, with these settings</div>
      <Button label="Run what's left" icon="pi pi-forward" size="small" text class="run-split-item"
              title="The steps not run yet, or whose inputs changed since; the rest keep their results"
              :data-testid="`${testid}-left`" @click="run({ staleOnly: true })" />
      <Button label="Run from here" size="small" text class="run-split-item"
              :title="`Run ${step} and every step after it`"
              :data-testid="`${testid}-from`" @click="run({ fromStep: step })" />
      <Button label="Run up to here" size="small" text class="run-split-item"
              :title="`Every step ${step} takes from, then ${step}`"
              :data-testid="`${testid}-to`" @click="run({ toStep: step })" />
      <Button label="Run only this" size="small" text class="run-split-item"
              :title="`Run ${step} alone, from the results it takes`"
              :data-testid="`${testid}-only`" @click="run({ only: step })" />
    </div>
  </div>
</template>

<style scoped>
.run-split {
  position: relative;
  display: inline-flex;
}
.run-split .run-split-main {
  border-top-right-radius: 0;
  border-bottom-right-radius: 0;
}
.run-split .run-split-more {
  width: auto;
  padding-left: 0.45rem;
  padding-right: 0.45rem;
  border-top-left-radius: 0;
  border-bottom-left-radius: 0;
  border-left: 1px solid color-mix(in srgb, var(--p-primary-contrast-color, #fff) 35%, transparent);
}
.run-split-menu {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  z-index: 20;
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
  min-width: 13rem;
  padding: 0.5rem;
  border: 1px solid var(--p-content-border-color, #444);
  border-radius: 6px;
  background: var(--p-content-background, #1e1e1e);
  box-shadow: 0 4px 14px rgb(0 0 0 / 25%);
  white-space: nowrap;
}
.run-split-check {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  font-size: 0.8rem;
}
.run-split-menu .run-split-item {
  justify-content: flex-start;
}
.run-split-sep {
  border-top: 1px solid var(--p-content-border-color, #444);
  margin: 0.1rem 0;
}
.run-split-head {
  margin-top: 0.2rem;
  font-size: 0.72rem;
  font-weight: 600;
  opacity: 0.7;
}
</style>
