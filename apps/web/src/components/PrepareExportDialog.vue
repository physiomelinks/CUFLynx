<script setup>
/**
 * Prepare the working dir for export (#399): choose the runs to keep, delete the rest and the
 * input versions only they used, then zip the working dir to share it.
 *
 * libcuflynx decides what a run needs (`working_dir_runs`): a run a workflow builds on, or the
 * run folder a workflow keeps its results in, is locked, shown ticked with its reason. A run
 * inside a workflow run goes with it, so it can be chosen only while that run is kept.
 */
import { computed, ref, watch } from 'vue'
import { useLate } from '../lib/late'
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import RadioButton from 'primevue/radiobutton'
import { errorMessage, getExportPlan, prepareExport, revealFile } from '../lib/api.js'

const props = defineProps({
  visible: { type: Boolean, default: false },
  workingDir: { type: String, default: '' },
})
const emit = defineEmits(['update:visible'])

const plan = ref(null)
const kept = ref(new Set())
const zipPath = ref('')
const leaveOut = ref('traces')

// What the zip holds: the choices for what it leaves out (libcuflynx's LEAVE_OUT).
const CONTENTS = [
  { value: 'nothing', label: 'Every result', note: 'all kept runs, sweep traces included' },
  { value: 'traces', label: 'Results without sweep traces',
    note: 'calibrations, figures and step results; sweep and simulate steps read as not run until rerun' },
  { value: 'results', label: 'Inputs only', note: 'models, data and workflow; the recipient reruns everything' },
]
const doomed = ref(null)
const loading = ref(false)
const working = ref(false)
const showWorking = useLate(working)
const error = ref('')
const done = ref(null)
const revealNote = ref('')

/**
 * A byte count in words.
 *
 * @param {number} bytes - The count.
 * @returns {string} It in B, kB, MB or GB.
 */
function sized(bytes) {
  const units = ['B', 'kB', 'MB', 'GB']
  let n = bytes || 0
  let i = 0
  while (n >= 1000 && i < units.length - 1) {
    n /= 1000
    i += 1
  }
  return `${i ? n.toFixed(1) : n} ${units[i]}`
}

/**
 * When a run was last written, in local words.
 *
 * @param {string|null} iso - Its ISO time.
 * @returns {string} The date and time, or nothing.
 */
function when(iso) {
  return iso ? String(iso).replace('T', ' ').slice(0, 16) : ''
}

const runs = computed(() => plan.value?.runs ?? [])
const top = computed(() => runs.value.filter((r) => !r.within))
const inside = (id) => runs.value.filter((r) => r.within === id)

/**
 * Whether the run `run` goes with its workflow run, which is not kept.
 *
 * @param {Object} run - The run.
 * @returns {boolean} True when its holder is unticked.
 */
function goesWithHolder(run) {
  return !!run.within && !kept.value.has(run.within)
}

/**
 * Tick or untick a run.
 *
 * @param {Object} run - The run.
 * @param {boolean} on - Keep it.
 */
function toggle(run, on) {
  const next = new Set(kept.value)
  if (on) next.add(run.id)
  else next.delete(run.id)
  kept.value = next
}

const keep = computed(() => runs.value.filter((r) => kept.value.has(r.id)).map((r) => r.id))
const busy = computed(() => plan.value?.busy ?? [])
const deletes = computed(() => (doomed.value?.runs?.length ?? 0) + (doomed.value?.inputs?.length ?? 0))

async function load() {
  loading.value = true
  error.value = ''
  done.value = null
  revealNote.value = ''
  plan.value = null
  try {
    const answer = await getExportPlan(props.workingDir)
    plan.value = answer
    kept.value = new Set(answer.keep)
    zipPath.value = answer.zip_path
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    loading.value = false
  }
}

let asked = 0
async function preview() {
  if (!plan.value) return
  const mine = ++asked
  try {
    const answer = await prepareExport(props.workingDir, keep.value, { dryRun: true })
    if (mine === asked) doomed.value = answer.deleted
  } catch (e) {
    if (mine === asked) error.value = errorMessage(e)
  }
}

async function prepare() {
  working.value = true
  error.value = ''
  try {
    done.value = await prepareExport(props.workingDir, keep.value, { zipPath: zipPath.value, leaveOut: leaveOut.value })
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    working.value = false
  }
}

async function reveal() {
  try {
    const answer = await revealFile(done.value.zip)
    revealNote.value = answer.opened ? '' : `Could not show it: ${answer.reason}`
  } catch (e) {
    revealNote.value = errorMessage(e)
  }
}

watch(() => props.visible, (open) => open && props.workingDir && load(), { immediate: true })
watch(keep, preview)
</script>

<template>
  <Dialog
    :visible="visible"
    modal
    header="Prepare working dir for export"
    :style="{ width: '44rem' }"
    data-testid="prepare-export"
    @update:visible="emit('update:visible', $event)"
  >
    <p v-if="loading">Reading the working dir's runs...</p>

    <template v-else-if="done">
      <p data-testid="prepare-export-done">
        Saved <code>{{ done.zip }}</code>. It opens in CUFLynx wherever it is unzipped.
      </p>
      <p v-if="done.deleted.runs.length || done.deleted.inputs.length" class="pe-note">
        Deleted {{ done.deleted.runs.length }} run(s) and {{ done.deleted.inputs.length }} input
        version(s), freeing {{ sized(done.deleted.bytes) }}.
      </p>
      <Message v-if="revealNote" severity="warn" :closable="false">{{ revealNote }}</Message>
    </template>

    <template v-else-if="plan">
      <p>
        Tick the runs to keep in <code>{{ plan.dir }}</code>. The newest is ticked. Runs a workflow
        needs are always kept.
      </p>
      <Message v-if="busy.length" severity="warn" :closable="false" data-testid="prepare-export-busy">
        A {{ busy[0] }} run is going. Prepare the export once it has finished.
      </Message>
      <p v-if="!runs.length" class="pe-note">This working dir holds no runs yet: the zip holds its inputs.</p>
      <ul class="pe-runs">
        <template v-for="run in top" :key="run.id">
          <li :data-testid="`prepare-export-run-${run.id}`">
            <label class="pe-run">
              <Checkbox
                :model-value="run.locked || kept.has(run.id)"
                binary
                :disabled="run.locked"
                @update:model-value="toggle(run, $event)"
              />
              <span class="pe-label">{{ run.label }}</span>
              <span class="pe-meta">{{ when(run.updated) }} · {{ sized(run.bytes) }}</span>
            </label>
            <div v-if="run.locked" class="pe-reason">kept: {{ run.reason }}</div>
            <ul v-if="inside(run.id).length" class="pe-runs pe-inside">
              <li v-for="step in inside(run.id)" :key="step.id"
                  :data-testid="`prepare-export-run-${step.id}`">
                <label class="pe-run">
                  <Checkbox
                    :model-value="!goesWithHolder(step) && (step.locked || kept.has(step.id))"
                    binary
                    :disabled="step.locked || goesWithHolder(step)"
                    @update:model-value="toggle(step, $event)"
                  />
                  <span class="pe-label">{{ step.label }}</span>
                  <span class="pe-meta">{{ when(step.updated) }} · {{ sized(step.bytes) }}</span>
                </label>
                <div v-if="goesWithHolder(step)" class="pe-reason">goes with its workflow run</div>
                <div v-else-if="step.locked" class="pe-reason">kept: {{ step.reason }}</div>
              </li>
            </ul>
          </li>
        </template>
      </ul>

      <Message v-if="deletes" severity="warn" :closable="false" data-testid="prepare-export-warning">
        {{ doomed.runs.length }} run(s) and {{ doomed.inputs.length }} input version(s) only they
        used will be <strong>permanently deleted</strong> from the working dir, freeing
        {{ sized(doomed.bytes) }}.
      </Message>

      <fieldset class="pe-contents" data-testid="prepare-export-contents">
        <legend>The zip holds</legend>
        <label v-for="c in CONTENTS" :key="c.value" class="pe-content">
          <RadioButton v-model="leaveOut" :value="c.value" :data-testid="`prepare-export-leave-out-${c.value}`" />
          <span>{{ c.label }} <span class="pe-note">({{ c.note }})</span></span>
        </label>
        <div class="pe-note">Left-out results stay in the working dir; only the zip goes without them.</div>
      </fieldset>

      <label class="pe-zip">
        <span>Save the zip as</span>
        <InputText v-model="zipPath" size="small" data-testid="prepare-export-zip-path" />
      </label>
    </template>

    <Message v-if="error" severity="error" :closable="false" data-testid="prepare-export-error">
      {{ error }}
    </Message>

    <template #footer>
      <template v-if="done">
        <Button label="Show in folder" icon="pi pi-folder-open" size="small" text
                data-testid="prepare-export-reveal" @click="reveal" />
        <Button label="Done" size="small" data-testid="prepare-export-close"
                @click="emit('update:visible', false)" />
      </template>
      <template v-else>
        <Button label="Cancel" size="small" text @click="emit('update:visible', false)" />
        <Button
          :label="deletes ? 'Delete and zip' : 'Zip'"
          :severity="deletes ? 'danger' : undefined"
          size="small"
          :loading="showWorking"
          :disabled="!plan || working || busy.length > 0 || !zipPath"
          data-testid="prepare-export-confirm"
          @click="prepare"
        />
      </template>
    </template>
  </Dialog>
</template>

<style scoped>
.pe-runs {
  list-style: none;
  margin: 0.4rem 0;
  padding: 0;
  max-height: 22rem;
  overflow: auto;
}
.pe-inside {
  margin: 0.2rem 0 0.4rem 1.6rem;
  max-height: none;
}
.pe-run {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.15rem 0;
}
.pe-label {
  flex: 1;
  overflow-wrap: anywhere;
}
.pe-meta,
.pe-reason,
.pe-note {
  font-size: 0.8rem;
  opacity: 0.7;
}
.pe-reason {
  margin-left: 1.9rem;
}
.pe-contents {
  border: none;
  margin: 0.6rem 0 0;
  padding: 0;
}
.pe-contents legend {
  padding: 0;
  margin-bottom: 0.2rem;
}
.pe-content {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.1rem 0;
}
.pe-zip {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-top: 0.6rem;
}
.pe-zip .p-inputtext {
  flex: 1;
}
</style>
