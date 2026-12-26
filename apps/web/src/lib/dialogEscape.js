/**
 * One Escape closes one dialog.
 *
 * PrimeVue's Dialog closes on an Escape anywhere in the document, so with a dialog opened from
 * another (Add from dataset over the obs_data editor) one Escape closed both and the editor's
 * unsaved settings were lost. This listener sits on <body>: after the focused field's own key
 * handler (a picker's list closes on Escape and stops it there) and before PrimeVue's listeners
 * on document. With one dialog open it lets the Escape through; with more it stops it and
 * closes only the topmost, through its close button. A topmost dialog with no close button
 * (closable false) stays open.
 */
export function topmostDialog(root = document) {
  const dialogs = [...root.querySelectorAll('.p-dialog')]
  const z = (d) => Number(getComputedStyle(d.parentElement).zIndex) || 0
  // The highest mask; on a tie the later one in the document, which opened last.
  return dialogs.reduce((top, d) => (top === null || z(d) >= z(top) ? d : top), null)
}

export function installDialogEscape(body = document.body) {
  const onKey = (event) => {
    if (event.key !== 'Escape' || event.isComposing) return
    if (body.ownerDocument.querySelectorAll('.p-dialog').length < 2) return
    event.stopPropagation()
    topmostDialog(body.ownerDocument).querySelector('.p-dialog-close-button')?.click()
  }
  body.addEventListener('keydown', onKey)
  return () => body.removeEventListener('keydown', onKey)
}
