<script setup>
import { ref, watch, computed, nextTick } from 'vue'
import Dialog from 'primevue/dialog'
import Button from 'primevue/button'
import Checkbox from 'primevue/checkbox'
import InputText from 'primevue/inputtext'
import { listDir, makeDir } from '../lib/api'

const props = defineProps({
  visible: { type: Boolean, default: false },
  mode: { type: String, default: 'file' }, // 'file' picks a file, 'dir' a folder, 'any' either (a folder emits `select-dir`)
  title: { type: String, default: 'Browse' },
  // Absolute file path to open at (its folder) and pre-select in 'file' mode —
  // e.g. default "Reset to saved" to the last-saved params file (#106).
  startPath: { type: String, default: '' },
  // Absolute folder to open when there's no startPath (else the home dir).
  startDir: { type: String, default: '' },
  // 'file' mode: a box above the list for a typed or pasted path; a folder there is opened,
  // anything else is selected. A file clicked in the list fills it.
  pathBox: { type: Boolean, default: false },
})
const emit = defineEmits(['update:visible', 'select', 'select-dir'])

const path = ref('')
const parent = ref(null)
const entries = ref([])
const selectedFile = ref('')
const typed = ref('')
const error = ref('')
const loading = ref(false)
// Hide dotfiles/dot-dirs by default; the toolbar checkbox reveals them.
const showHidden = ref(false)
// Inline "new folder" creation in the current directory.
const creatingFolder = ref(false)
const newFolderName = ref('')
const newFolderInput = ref(null)

async function startCreatingFolder() {
  creatingFolder.value = true
  // Focus here rather than with the `autofocus` attribute: that one is honoured
  // only when the browser parses the page, and this input is inserted by v-if
  // long after. Without it the user has to click the box they just asked for.
  // nextTick because the element does not exist until Vue has patched the DOM.
  await nextTick()
  // PrimeVue's InputText exposes the real <input> as $el; a plain <input> ref is
  // the element itself.
  const el = newFolderInput.value?.$el ?? newFolderInput.value
  el?.focus?.()
  el?.select?.()
}

const visibleEntries = computed(() =>
  showHidden.value
    ? entries.value
    : entries.value.filter((e) => !e.name.startsWith('.')),
)

// Lists `p` (the home dir when empty); false when it can't be listed.
async function load(p) {
  loading.value = true
  error.value = ''
  try {
    // dirs_only when picking a folder: hides files to reduce clutter.
    const data = await listDir(p, props.mode === 'dir')
    path.value = data.path
    parent.value = data.parent
    entries.value = data.entries
    selectedFile.value = ''
    return true
  } catch (e) {
    error.value = e?.response?.data?.detail || String(e)
    return false
  } finally {
    loading.value = false
  }
}

// Open the folder of `startPath` (pre-selecting that file), else `startDir`, else
// the user's home dir — each time the dialog is shown. A start folder that can't be
// listed (deleted, or not created yet) falls back to the home dir.
function _dirOf(p) {
  return p.replace(/[/\\][^/\\]*$/, '') || p
}
watch(
  () => props.visible,
  async (v) => {
    if (!v) return
    creatingFolder.value = false
    newFolderName.value = ''
    typed.value = ''
    const openAt = props.startPath ? _dirOf(props.startPath) : props.startDir || null
    if (!(await load(openAt)) && openAt) await load(null)
    // load() clears selectedFile; restore the pre-selection afterwards.
    if (props.mode === 'file' && props.startPath) selectedFile.value = props.startPath
  },
  { immediate: true },
)

async function createFolder() {
  const name = newFolderName.value.trim()
  if (!name) return
  try {
    const res = await makeDir(path.value, name)
    creatingFolder.value = false
    newFolderName.value = ''
    await load(res.path) // step into the new folder so it's ready to select
  } catch (e) {
    error.value = e?.response?.data?.detail || String(e)
  }
}

function onEntryClick(entry) {
  if (entry.is_dir) load(entry.path)
  else if (props.mode !== 'dir') selectedFile.value = typed.value = entry.path
}

// The path box's Enter, or Select with a path typed: a folder opens, anything else is chosen.
async function useTyped() {
  const p = typed.value.trim()
  if (!p) return
  if (p !== selectedFile.value && (await load(p))) {
    typed.value = ''
    return
  }
  error.value = ''
  emit('select', p)
  emit('update:visible', false)
}

function confirm() {
  if (props.pathBox && typed.value.trim()) return useTyped()
  const chosen = props.mode === 'dir' ? path.value : selectedFile.value
  if (!chosen) return
  emit('select', chosen)
  emit('update:visible', false)
}

// 'any' mode's second button: the open folder, whether or not a file in it is selected.
function confirmDir() {
  emit('select-dir', path.value)
  emit('update:visible', false)
}
</script>

<template>
  <Dialog
    :visible="visible"
    modal
    :header="title"
    :style="{ width: '42rem' }"
    data-testid="file-browser"
    @update:visible="emit('update:visible', $event)"
  >
    <div class="fb-toolbar">
      <Button
        icon="pi pi-arrow-up"
        label="Up"
        size="small"
        text
        :disabled="!parent"
        @click="load(parent)"
      />
      <code class="fb-path">{{ path }}</code>
      <Button
        icon="pi pi-folder-plus"
        label="New folder"
        size="small"
        text
        data-testid="fb-new-folder"
        @click="startCreatingFolder"
      />
      <label class="fb-hidden-toggle" title="Show dotfiles and hidden folders">
        <Checkbox v-model="showHidden" :binary="true" data-testid="fb-show-hidden" />
        <span>show hidden</span>
      </label>
    </div>
    <div v-if="creatingFolder" class="fb-new-folder">
      <InputText
        ref="newFolderInput"
        v-model="newFolderName"
        placeholder="New folder name"
        size="small"
        data-testid="fb-new-folder-name"
        @keyup.enter="createFolder"
        @keyup.escape="creatingFolder = false"
      />
      <Button label="Create" size="small" data-testid="fb-new-folder-create" @click="createFolder" />
      <Button label="Cancel" size="small" text @click="creatingFolder = false" />
    </div>
    <InputText
      v-if="pathBox && mode === 'file'"
      v-model="typed"
      size="small"
      class="fb-typed"
      placeholder="Or type or paste a path, then Enter"
      data-testid="fb-typed-path"
      @keyup.enter="useTyped"
    />
    <p v-if="error" class="fb-error" data-testid="fb-error">{{ error }}</p>
    <ul class="fb-list">
      <li
        v-for="e in visibleEntries"
        :key="e.path"
        :class="{ dir: e.is_dir, selected: e.path === selectedFile }"
        @click="onEntryClick(e)"
        @dblclick="e.is_dir ? load(e.path) : confirm()"
      >
        <i :class="e.is_dir ? 'pi pi-folder' : 'pi pi-file'" />
        <span>{{ e.name }}</span>
      </li>
      <li v-if="!visibleEntries.length && !loading" class="fb-empty">(empty)</li>
    </ul>
    <template #footer>
      <Button label="Cancel" size="small" text @click="emit('update:visible', false)" />
      <Button
        v-if="mode === 'any'"
        label="Select this folder"
        size="small"
        severity="secondary"
        :disabled="!path"
        data-testid="fb-confirm-dir"
        @click="confirmDir"
      />
      <Button
        :label="mode === 'dir' ? 'Select this folder' : 'Select'"
        size="small"
        :disabled="mode !== 'dir' && !selectedFile && !(pathBox && typed.trim())"
        data-testid="fb-confirm"
        @click="confirm"
      />
    </template>
  </Dialog>
</template>

<style scoped>
.fb-typed {
  width: 100%;
  margin-bottom: 0.5rem;
}
.fb-toolbar {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.5rem;
}
.fb-path {
  font-size: 0.78rem;
  opacity: 0.8;
  word-break: break-all;
}
.fb-new-folder {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  margin-bottom: 0.5rem;
}
.fb-new-folder :deep(input) {
  flex: 1;
}
.fb-hidden-toggle {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 0.3rem;
  font-size: 0.72rem;
  opacity: 0.55;
  cursor: pointer;
  white-space: nowrap;
  flex-shrink: 0;
}
.fb-hidden-toggle:hover {
  opacity: 0.85;
}
/* shrink the checkbox so the toggle reads as a subtle control */
.fb-hidden-toggle :deep(.p-checkbox) {
  transform: scale(0.78);
}
.fb-list {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 50vh;
  overflow-y: auto;
  border: 1px solid var(--p-content-border-color, #333);
  border-radius: 6px;
}
.fb-list li {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.35rem 0.6rem;
  font-size: 0.85rem;
  cursor: pointer;
}
.fb-list li.dir {
  font-weight: 600;
}
.fb-list li:hover {
  background: var(--p-content-hover-background, rgba(127, 127, 127, 0.15));
}
.fb-list li.selected {
  background: var(--p-highlight-background, rgba(91, 155, 213, 0.25));
}
.fb-empty {
  opacity: 0.5;
  cursor: default !important;
}
.fb-error {
  color: #e84a5f;
  font-size: 0.78rem;
  margin: 0 0 0.5rem;
}
</style>
