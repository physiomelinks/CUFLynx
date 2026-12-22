import { describe, expect, it } from 'vitest'
import { renderLabel } from './math'

describe('renderLabel', () => {
  it('keeps an operation such as ratio_to as plain text after a LaTeX subject (#602)', () => {
    const html = renderLabel('u_{AR} (ratio_to)')
    expect(html).toContain('<span class="op-label">(ratio_to)</span>')
    expect(html).toContain('katex')
    // The operation is not typeset: no subscript "to".
    expect(html.split('op-label')[0]).not.toContain('ratio')
  })

  it('renders a title without an operation as before', () => {
    expect(renderLabel('aortic_root/v')).toBe('aortic_root/v')
    expect(renderLabel('u_{AR}')).toContain('katex')
    expect(renderLabel('')).toBe('')
  })

  it('keeps every trailing group plain, in order: operation, then experiment', () => {
    const html = renderLabel('q_{lv} (max_minus_min) (Exp0, Sub0)')
    const [subject, op, exp] = html.split('<span class="op-label">')
    expect(subject).toContain('katex')
    expect(subject).not.toContain('minus')
    expect(op).toContain('(max_minus_min)</span>')
    expect(exp).toContain('(Exp0, Sub0)</span>')
  })

  it('keeps a bracketed operation plain and escapes it', () => {
    expect(renderLabel('x [a<b]')).toBe('x <span class="op-label">[a&lt;b]</span>')
  })
})
