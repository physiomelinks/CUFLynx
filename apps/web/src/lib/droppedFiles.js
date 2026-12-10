/**
 * Files from a drop or a file picker, with a dropped folder walked into its files.
 *
 * `dataTransfer.files` gives a dropped folder as one empty entry, so a folder is read
 * through its `webkitGetAsEntry()` tree. Each file keeps its path in the folder
 * (`relativePath`), which the upload sends as its name: a modular CellML model imports
 * `units/ticks.cellml`, and a basename would break that href.
 */

const PATHS = new WeakMap()

/** A file's path in the folder it came from, else its name. */
export function relativePath(file) {
  const path = PATHS.get(file) || file.webkitRelativePath || file.name
  return String(path).replace(/^\/+/, '')
}

/** Whether any of the files came from a folder (a path with a `/`). */
export function fromFolder(files) {
  return files.some((f) => relativePath(f).includes('/'))
}

/** The folder the files share, for a label: `decay_study` for `decay_study/model.cellml`. */
export function folderName(files) {
  const tops = new Set(files.map((f) => relativePath(f).split('/')[0]))
  return tops.size === 1 && fromFolder(files) ? [...tops][0] : ''
}

function readEntries(reader) {
  return new Promise((resolve, reject) => reader.readEntries(resolve, reject))
}

async function walk(entry, out) {
  if (entry.isFile) {
    const file = await new Promise((resolve, reject) => entry.file(resolve, reject))
    PATHS.set(file, entry.fullPath || file.name)
    out.push(file)
  } else if (entry.isDirectory) {
    const reader = entry.createReader()
    // readEntries answers in batches (100 in Chrome) until it answers none.
    for (let batch = await readEntries(reader); batch.length; batch = await readEntries(reader)) {
      for (const child of batch) await walk(child, out)
    }
  }
}

/**
 * The files of a drop or picker `event`. The entries are taken before the first await:
 * a drop's `dataTransfer` is emptied once its handler returns.
 */
export async function droppedFiles(event) {
  const items = Array.from(event.dataTransfer?.items || [])
  const entries = items.map((item) => item.webkitGetAsEntry?.()).filter(Boolean)
  if (entries.some((e) => e.isDirectory)) {
    const out = []
    for (const entry of entries) await walk(entry, out)
    return out
  }
  if (event.dataTransfer?.files?.length) return Array.from(event.dataTransfer.files)
  if (event.target?.files?.length) return Array.from(event.target.files)
  return []
}
