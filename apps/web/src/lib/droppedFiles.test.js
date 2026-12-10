import { describe, it, expect } from 'vitest'
import { droppedFiles, folderName, fromFolder, relativePath } from './droppedFiles.js'

/** A FileSystemEntry tree like the one a dropped folder gives, `readEntries` in batches. */
function fileEntry(fullPath) {
  const name = fullPath.split('/').pop()
  return { isFile: true, isDirectory: false, fullPath, file: (ok) => ok(new File(['x'], name)) }
}
function dirEntry(fullPath, children, batch = 1) {
  return {
    isFile: false,
    isDirectory: true,
    fullPath,
    createReader() {
      let left = [...children]
      return { readEntries: (ok) => ok(left.splice(0, batch)) }
    },
  }
}
const item = (entry) => ({ webkitGetAsEntry: () => entry })

describe('droppedFiles', () => {
  it('walks a dropped folder and keeps each file\'s path in it', async () => {
    const tree = dirEntry('/decay_study', [
      fileEntry('/decay_study/model.cellml'),
      fileEntry('/decay_study/decay.cellml'),
      dirEntry('/decay_study/units', [fileEntry('/decay_study/units/ticks.cellml')]),
    ])
    const files = await droppedFiles({ dataTransfer: { items: [item(tree)], files: [] } })
    expect(files.map(relativePath)).toEqual([
      'decay_study/model.cellml',
      'decay_study/decay.cellml',
      'decay_study/units/ticks.cellml',
    ])
    expect(fromFolder(files)).toBe(true)
    expect(folderName(files)).toBe('decay_study')
  })

  it('gives dropped loose files as they are', async () => {
    const a = new File(['x'], 'a.cellml')
    const files = await droppedFiles({
      dataTransfer: { items: [item(fileEntry('/a.cellml'))], files: [a] },
    })
    expect(files).toEqual([a])
    expect(fromFolder(files)).toBe(false)
    expect(folderName(files)).toBe('')
  })

  it('reads a folder picker\'s webkitRelativePath', async () => {
    const f = new File(['x'], 'ticks.cellml')
    Object.defineProperty(f, 'webkitRelativePath', { value: 'decay_study/units/ticks.cellml' })
    const files = await droppedFiles({ target: { files: [f] } })
    expect(relativePath(files[0])).toBe('decay_study/units/ticks.cellml')
    expect(folderName(files)).toBe('decay_study')
  })
})
