<script setup>
/**
 * The search box over a window's list of parameters, as the params_for_id window has:
 * v-model is the text typed. `matchesSearch(text, ...names)` (from ../lib/paramSearch)
 * says whether a row is shown.
 */
const search = defineModel({ type: String, default: '' })
defineProps({ testid: { type: String, required: true } })
</script>

<template>
  <input v-model="search" type="search" class="param-search" placeholder="Search parameters…" :data-testid="testid" />
</template>

<style scoped>
.param-search {
  width: 100%;
  box-sizing: border-box;
  margin-bottom: 0.5rem;
  padding: 0.35rem 0.5rem;
  font-size: 0.82rem;
}
</style>
