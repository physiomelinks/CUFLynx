import katex from 'katex'
import 'katex/dist/katex.min.css'

export function escapeHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

// Only treat labels with LaTeX markup (braces, backslash commands, carets) as
// math; plain qnames like "aortic_root/v" render as readable text.
export function looksLikeLatex(s) {
  return /[\\{}^]/.test(s)
}

/** Render a LaTeX label to HTML, falling back to escaped text.
 *
 * ``output: 'html'`` so KaTeX emits only its visual HTML layer — without it the
 * MathML accessibility layer renders too (browsers with native MathML show the
 * formula a second time) when the layer isn't hidden by CSS.
 */
export function renderMath(s) {
  if (!s) return ''
  if (!looksLikeLatex(s)) return escapeHtml(s)
  try {
    return katex.renderToString(String(s), { throwOnError: false, output: 'html' })
  } catch {
    return escapeHtml(s)
  }
}

/** Render a label `subject (operation) (Exp0, Sub0)` or `subject [operation]`: the
 * subject is typeset as math, each trailing group of plain words is kept as plain text
 * (its underscores, as in `max_minus_min`, are not LaTeX subscripts). */
export function renderLabel(s) {
  let subject = String(s ?? '')
  let groups = ''
  for (let m; (m = subject.match(/^(.*\S)\s+(\([\w ,]+\)|\[[^\]]*\])\s*$/)); subject = m[1]) {
    groups = ` <span class="op-label">${escapeHtml(m[2])}</span>${groups}`
  }
  return renderMath(subject) + groups
}

/** A variable's LaTeX symbol (always math, even a bare `V`), or '' when it is empty.
 * An invalid symbol renders KaTeX's own red error text rather than throwing. */
export function renderSymbol(s) {
  if (!s || !String(s).trim()) return ''
  try {
    return katex.renderToString(String(s), { throwOnError: false, output: 'html' })
  } catch {
    return escapeHtml(s)
  }
}
