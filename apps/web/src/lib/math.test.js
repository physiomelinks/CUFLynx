import { describe, expect, it } from 'vitest'
import { renderChartTitle } from './math'

describe('renderChartTitle', () => {
  it('keeps an operation such as ratio_to as plain text after a LaTeX subject (#602)', () => {
    const html = renderChartTitle('u_{AR} (ratio_to)')
    expect(html).toContain('<span class="op-label">(ratio_to)</span>')
    expect(html).toContain('katex')
    // The operation is not typeset: no subscript "to".
    expect(html.split('op-label')[0]).not.toContain('ratio')
  })

  it('renders a title without an operation as before', () => {
    expect(renderChartTitle('aortic_root/v')).toBe('aortic_root/v')
    expect(renderChartTitle('u_{AR}')).toContain('katex')
    expect(renderChartTitle('')).toBe('')
  })
})
