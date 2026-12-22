<script setup>
import { ref, computed, watch } from 'vue'
import { useLate } from '../lib/late'
import Dialog from 'primevue/dialog'
import Button from 'primevue/button'
import Message from 'primevue/message'
import { getUserFuncs, saveUserFunc, deleteUserFunc } from '../lib/api'
import { readStoredWorkingDir } from '../lib/workingDir'

// Author custom observable "operations" (obs_funcs) AND custom "cost functions"
// without opening circulatory_autogen (issues #58 / #104). CUFLynx saves each
// func to a file in the user's output directory and points CA at it via config
// keys (CA #303); the funcs become selectable in the obs_data editor's operation
// / cost_type lists.
const props = defineProps({
  visible: { type: Boolean, default: false },
})
const emit = defineEmits(['update:visible', 'saved'])

const KINDS = [
  { key: 'operation', label: 'Operation', noun: 'operation' },
  { key: 'cost', label: 'Cost function', noun: 'cost function' },
]
// Human labels for the template tabs (backend keys -> display text).
const TEMPLATE_LABELS = {
  basic: 'Basic',
  multi_operand: 'Multi-operand',
  kwargs: 'With kwargs',
  robust: 'Robust loss (Barron)',
  differentiable: 'Differentiable (AD/FSA)',
  MLE: 'MLE (Bayesian)',
}

const kind = ref('operation')
const functions = ref([])
const templates = ref({})
const available = ref(true)
const source = ref('')
const activeTemplate = ref(null)
// The name currently being edited (an existing func) vs a brand-new one.
const editingName = ref(null)
const loading = ref(false)
const saving = ref(false)
const showSaving = useLate(saving)
const error = ref('')
const notice = ref('')

// The working dir (App.vue persists it); funcs are stored under its inputs/funcs/<date>/.
const workingDir = () => readStoredWorkingDir()

const currentKind = computed(() => KINDS.find((k) => k.key === kind.value) || KINDS[0])
const templateKeys = computed(() => Object.keys(templates.value))
// The func's name is whatever its `def` says — there is no separate field to
// disagree with. Mirrors the backend's derivation (user_funcs.func_name_from_source)
// closely enough to label the button and catch an empty/malformed def early; the
// backend stays authoritative and its message is what gets shown on save.
const derivedName = computed(() => {
  const match = source.value.match(/^[ \t]*def[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]*\(/m)
  return match ? match[1] : ''
})
const nameValid = computed(() => /^[A-Za-z][A-Za-z0-9_]*$/.test(derivedName.value))
const canSave = computed(() => nameValid.value && source.value.trim().length > 0 && !saving.value)

function templateLabel(key) {
  return TEMPLATE_LABELS[key] || key
}

async function refresh() {
  loading.value = true
  error.value = ''
  try {
    const data = await getUserFuncs(kind.value, workingDir())
    functions.value = data.functions ?? []
    templates.value = data.templates ?? (data.template ? { basic: data.template } : {})
    available.value = data.available !== false
  } catch {
    error.value = `Could not load custom ${currentKind.value.noun}s.`
  } finally {
    loading.value = false
  }
}

function startNew() {
  editingName.value = null
  const first = templateKeys.value[0]
  activeTemplate.value = first ?? null
  source.value = first ? templates.value[first] : ''
  error.value = ''
  notice.value = ''
}

function applyTemplate(key) {
  editingName.value = null
  activeTemplate.value = key
  source.value = templates.value[key] || ''
  error.value = ''
  notice.value = ''
}

function editFunc(fn) {
  editingName.value = fn.name
  source.value = fn.source
  activeTemplate.value = null
  error.value = ''
  notice.value = ''
}

async function setKind(k) {
  if (k === kind.value) return
  kind.value = k
  await refresh()
  startNew()
}

watch(
  () => props.visible,
  async (v) => {
    if (!v) return
    await refresh()
    startNew()
  },
  { immediate: true },
)

async function onSave() {
  if (!canSave.value) return
  saving.value = true
  error.value = ''
  notice.value = ''
  try {
    // `editingName` is the entry being replaced, so renaming the `def` renames
    // the func instead of leaving the old one behind.
    const saved = derivedName.value
    const data = await saveUserFunc(kind.value, editingName.value ?? '', source.value, workingDir())
    functions.value = data.functions ?? []
    editingName.value = saved
    activeTemplate.value = null
    notice.value = `Saved "${saved}".`
    emit('saved', { kind: kind.value, functions: functions.value })
  } catch (e) {
    error.value = e?.response?.data?.detail ?? 'Save failed.'
  } finally {
    saving.value = false
  }
}

async function onDelete(fn) {
  saving.value = true
  error.value = ''
  notice.value = ''
  try {
    const data = await deleteUserFunc(kind.value, fn.name, workingDir())
    functions.value = data.functions ?? []
    if (editingName.value === fn.name) startNew()
    emit('saved', { kind: kind.value, functions: functions.value })
  } catch (e) {
    error.value = e?.response?.data?.detail ?? 'Delete failed.'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog
    :visible="visible"
    modal
    header="Custom funcs"
    :style="{ width: '48rem' }"
    data-testid="edit-op-funcs"
    @update:visible="emit('update:visible', $event)"
  >
    <div class="of-kinds" data-testid="of-kinds">
      <Button
        v-for="k in KINDS"
        :key="k.key"
        :label="k.label"
        size="small"
        :outlined="kind !== k.key"
        :data-testid="`of-kind-${k.key}`"
        @click="setKind(k.key)"
      />
    </div>

    <p class="of-hint">
      <template v-if="kind === 'operation'">
        Write your own observable <strong>operation</strong> — the reduction applied
        to a data_item's operand series to produce the scalar a cost function
        compares.
      </template>
      <template v-else>
        Write your own <strong>cost function</strong> — it compares a model output
        to its target and returns a scalar cost (lower = better fit), selectable as
        a data_item's <code>cost_type</code>. Give it keyword arguments and each
        data_item can set them through <code>cost_kwargs</code> in the obs_data
        editor.
      </template>
      Saved funcs are stored in your output directory and loaded by
      circulatory_autogen at run time.
    </p>

    <Message
      v-if="!available"
      severity="warn"
      :closable="false"
      data-testid="of-unavailable"
    >
      circulatory_autogen is not configured — set the CA dir in Settings first.
    </Message>
    <Message v-if="error" severity="error" data-testid="of-error" :closable="false">
      {{ error }}
    </Message>
    <Message v-if="notice && !error" severity="success" data-testid="of-notice" :closable="false">
      {{ notice }}
    </Message>

    <div class="of-body">
      <div class="of-list">
        <div class="of-list-head">
          <span>Your {{ currentKind.noun }}s</span>
          <Button
            label="New"
            icon="pi pi-plus"
            size="small"
            text
            data-testid="of-new"
            @click="startNew"
          />
        </div>
        <p v-if="!functions.length" class="of-empty">
          No custom {{ currentKind.noun }}s yet.
        </p>
        <ul v-else>
          <li
            v-for="fn in functions"
            :key="fn.name"
            :class="{ active: fn.name === editingName }"
          >
            <button type="button" class="of-name" data-testid="of-item" @click="editFunc(fn)">
              {{ fn.name }}
            </button>
            <Button
              icon="pi pi-trash"
              size="small"
              text
              severity="danger"
              :title="`Delete ${fn.name}`"
              data-testid="of-delete"
              @click="onDelete(fn)"
            />
          </li>
        </ul>
      </div>

      <div class="of-editor">
        <div v-if="templateKeys.length" class="of-templates" data-testid="of-templates">
          <span class="of-templates-label">Template:</span>
          <Button
            v-for="key in templateKeys"
            :key="key"
            :label="templateLabel(key)"
            size="small"
            text
            :class="{ 'of-tab-active': activeTemplate === key }"
            :data-testid="`of-template-${key}`"
            @click="applyTemplate(key)"
          />
        </div>
        <div class="of-field">
          <span>{{ currentKind.label }} name</span>
          <output class="of-derived-name" data-testid="of-derived-name">
            {{ derivedName || '—' }}
          </output>
        </div>
        <small class="of-name-hint">
          Taken from the <code>def</code> line below — rename it there and this
          follows.
        </small>
        <label class="of-field of-code-field">
          <span>Python code</span>
          <textarea
            v-model="source"
            class="of-code"
            spellcheck="false"
            rows="14"
            data-testid="of-source"
          />
        </label>
      </div>
    </div>

    <template #footer>
      <Button label="Close" text data-testid="of-close" @click="emit('update:visible', false)" />
      <Button
        :label="`Save ${currentKind.noun}`"
        icon="pi pi-save"
        :disabled="!canSave"
        :loading="showSaving"
        data-testid="of-save"
        @click="onSave"
      />
    </template>
  </Dialog>
</template>

<style scoped>
.of-kinds {
  display: flex;
  gap: 0.4rem;
  margin-bottom: 0.6rem;
}
.of-hint {
  font-size: 0.85rem;
  margin: 0 0 0.5rem;
}
.of-body {
  display: flex;
  gap: 1rem;
}
.of-list {
  flex: 0 0 12rem;
}
.of-list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-weight: 600;
  font-size: 0.85rem;
}
.of-empty {
  font-size: 0.8rem;
  opacity: 0.7;
}
.of-list ul {
  list-style: none;
  margin: 0.25rem 0 0;
  padding: 0;
}
.of-list li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-radius: 4px;
}
.of-list li.active {
  background: var(--p-highlight-background, rgba(91, 155, 213, 0.2));
}
.of-name {
  flex: 1;
  text-align: left;
  background: none;
  border: none;
  color: inherit;
  cursor: pointer;
  padding: 0.3rem 0.4rem;
  font-family: monospace;
  font-size: 0.85rem;
}
.of-editor {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
}
.of-templates {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.2rem;
}
.of-templates-label {
  font-size: 0.8rem;
  opacity: 0.75;
  margin-right: 0.2rem;
}
.of-tab-active {
  font-weight: 700;
  text-decoration: underline;
}
.of-field {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  font-size: 0.85rem;
}
.of-code-field {
  flex: 1;
}
.of-name-err {
  color: var(--p-red-400, #e57373);
  font-size: 0.75rem;
}
/* Reads as a value, not a field: nothing here is typeable, because the `def`
   line below is the only place the name is entered. */
.of-derived-name {
  font-family: monospace;
  font-size: 0.9rem;
  padding: 0.3rem 0.5rem;
  border-radius: 4px;
  background: var(--p-content-hover-background, rgba(255, 255, 255, 0.06));
  border: 1px dashed var(--p-content-border-color, rgba(255, 255, 255, 0.18));
  color: var(--p-text-color, inherit);
}
.of-name-hint {
  color: var(--p-text-muted-color, #9e9e9e);
  font-size: 0.75rem;
}
.of-code {
  width: 100%;
  min-height: 16rem;
  font-family: monospace;
  font-size: 0.8rem;
  line-height: 1.4;
  tab-size: 4;
  padding: 0.5rem;
  border-radius: 4px;
  border: 1px solid var(--p-content-border-color, #555);
  background: var(--p-content-background, #1e1e1e);
  color: inherit;
  resize: vertical;
  white-space: pre;
  overflow: auto;
}
</style>
