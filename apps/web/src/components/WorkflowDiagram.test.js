import { beforeEach, describe, expect, it, vi } from 'vitest'
import fs from 'node:fs'
import { mount } from '@vue/test-utils'
import WorkflowDiagram from './WorkflowDiagram.vue'
import { edgesOf, layoutSteps, stepsAfterTarget } from '../lib/workflowTarget'

const steps = [
  { id: 'sliders-1', kind: 'set', point: true, set: [{ parameter: 'm/alpha', value: 2 }] },
  { id: 'calibration-1', start_from: 'sliders-1', settings: { param_id_method: 'CMA-ES' } },
  { id: 'sobol-1', kind: 'sensitivity', settings: { sa_options: { method: 'sobol' } } },
  { id: 'mcmc-1', kind: 'uq', result_from: 'calibration-1', fixed_from: ['sliders-1'] },
]

describe('edgesOf / layoutSteps', () => {
  it('draws an arrow from each step to every step that takes from it', () => {
    expect(edgesOf(steps)).toEqual([
      { from: 0, to: 1, key: 'start_from' },
      { from: 1, to: 3, key: 'result_from' },
      { from: 0, to: 3, key: 'fixed_from' },
    ])
  })

  it('puts a step one column right of the furthest step it takes from', () => {
    expect(layoutSteps(steps)).toEqual({
      'sliders-1': { col: 0, row: 0, key: 0, raw: 0 },
      'calibration-1': { col: 1, row: 0, key: 1, raw: 1 },
      'sobol-1': { col: 0, row: 1, key: 2, raw: 0 },
      'mcmc-1': { col: 2, row: 0, key: 3, raw: 2 },
    })
  })

  it('puts a box where it was moved, never left of what it takes from', () => {
    const placed = layoutSteps(steps, {
      'sobol-1': { col: 3, row: 0 },
      // above sliders-1 in its column
      'calibration-1': { col: 0, row: -1 },
    })
    expect(placed['sobol-1']).toMatchObject({ col: 3, row: 0 })
    // calibration-1 takes from sliders-1, so it stays right of it
    expect(placed['calibration-1'].col).toBe(1)
    expect(placed['mcmc-1'].col).toBe(2)
  })

  it('leaves no empty column: one a box was moved out of closes up', () => {
    // sobol-1 pushed to column 5, past the empty 3 and 4; mcmc-1 alone in column 2
    const placed = layoutSteps(steps, { 'sobol-1': { col: 5, row: 0 } })
    expect(Object.fromEntries(Object.entries(placed).map(([id, p]) => [id, p.col]))).toEqual(
      { 'sliders-1': 0, 'calibration-1': 1, 'mcmc-1': 2, 'sobol-1': 3 })
    // a column emptied by a move: calibration-1 moved right of mcmc-1's column is still right
    // of sliders-1, and nothing is left in column 1
    const moved = layoutSteps(steps, { 'calibration-1': { col: 4, row: 0 } })
    const cols = Object.values(moved).map((p) => p.col)
    expect([...new Set(cols)].sort()).toEqual([0, 1, 2])
    expect(moved['calibration-1'].col).toBeGreaterThan(moved['sliders-1'].col)
    expect(moved['mcmc-1'].col).toBeGreaterThan(moved['calibration-1'].col)
  })

  it('places a new step after what its waiting arrows come from', () => {
    const drafts = [...steps, { id: 'new-1', draft: true }]
    const placed = layoutSteps(drafts, {}, [{ source: 'mcmc-1', target: 'new-1', key: 'fixed_from' }])
    expect(placed['new-1'].col).toBe(3)
  })
})

describe('WorkflowDiagram', () => {
  function chart(props = {}) {
    return mount(WorkflowDiagram, {
      props: {
        steps,
        states: { 'calibration-1': 'done', 'mcmc-1': 'stale' },
        results: { 'calibration-1': { best_cost: 0.0123456, duration_s: 9.4 } },
        details: { 'calibration-1': { detail: 'LV.cellml', calibrates: [{ model_name: 'a' }, { model_name: 'b' }] } },
        target: { cellml_model_path: '../inputs/LV.cellml' },
        ...props,
      },
    })
  }

  it('has the model, a box per step in columns by dependency, and the target', () => {
    const c = chart()
    expect(c.findAll('.wf-node').map((n) => n.attributes('data-testid'))).toEqual(
      steps.map((s) => `workflow-node-${s.id}`),
    )
    expect(c.find('[data-testid="workflow-node-model"]').text()).toContain('LV.cellml')
    // only the calibration is merged into the target; the slider point is not
    expect(c.find('[data-testid="workflow-node-target"]').text()).toContain('from calibration-1')
    const left = (id) => parseFloat(c.find(`[data-testid="workflow-node-${id}"]`).attributes('style').match(/left: ([\d.]+)px/)[1])
    expect(left('sliders-1')).toBeLessThan(left('calibration-1'))
    expect(left('calibration-1')).toBeLessThan(left('mcmc-1'))
    expect(left('sobol-1')).toBe(left('sliders-1'))
    // 3 between steps, 2 from the model (to the steps that take from no step), 1 to the target
    expect(c.findAll('.wf-edge.step')).toHaveLength(3)
    expect(c.findAll('.wf-edge.model')).toHaveLength(2)
    expect(c.findAll('.wf-edge.target')).toHaveLength(1)
  })

  it('marks a run on the boxes: the running one outlined and spinning, ticks and crosses', () => {
    const c = chart({ states: { 'sliders-1': 'done', 'calibration-1': 'running',
                                'mcmc-1': 'queued', 'sobol-1': 'failed' } })
    const mark = (id) => c.find(`[data-testid="workflow-mark-${id}"]`).classes()
    expect(c.find('[data-testid="workflow-node-calibration-1"]').classes()).toContain('running')
    expect(c.find('[data-testid="workflow-node-mcmc-1"]').classes()).not.toContain('running')
    expect(mark('calibration-1')).toEqual(expect.arrayContaining(['pi-spin', 'pi-spinner']))
    expect(mark('sliders-1')).toContain('pi-check')
    expect(mark('sobol-1')).toContain('pi-times')
    expect(mark('mcmc-1')).toContain('pi-clock')
  })

  it('keeps the plain dot for a step not run or stale', () => {
    const c = chart()
    expect(c.find('[data-testid="workflow-mark-mcmc-1"]').exists()).toBe(false)
    expect(c.find('[data-testid="workflow-node-mcmc-1"] .wf-dot').attributes('data-state')).toBe('stale')
  })

  it('says in each box what set its values, its cost, time and state', () => {
    const c = chart()
    const cal = c.find('[data-testid="workflow-node-calibration-1"]')
    expect(cal.classes()).toContain('cal')
    expect(cal.text()).toContain('cost 0.0123')
    expect(cal.text()).toContain('9.4 s')
    expect(cal.find('.wf-detail').text()).toBe('CMA-ES')
    expect(cal.find('.wf-tag').text()).toContain('2 parameters')
    expect(c.find('[data-testid="workflow-node-sliders-1"]').classes()).toContain('hand')
    expect(c.find('[data-testid="workflow-node-sliders-1"] .wf-tag').text()).toContain('point only')
    expect(c.find('[data-testid="workflow-node-sobol-1"]').classes()).toContain('analysis')
    expect(c.find('[data-testid="workflow-node-mcmc-1"] .wf-dot').attributes('data-state')).toBe('stale')
  })

  it('marks a failed step red with its error, and a step with solver failures (#465)', () => {
    const long = `the solver refused: ${'x'.repeat(100)}\ntraceback ...`
    const c = chart({
      states: { 'calibration-1': 'failed' },
      results: { 'calibration-1': { error: long },
        'mcmc-1': { status: 'done', warning: '12 simulations failed' } },
    })
    const cal = c.find('[data-testid="workflow-node-calibration-1"]')
    expect(cal.classes()).toContain('failed')
    const error = cal.find('[data-testid="workflow-step-error-calibration-1"]')
    expect(error.text()).toMatch(/^the solver refused: x+\.\.\.$/)
    expect(error.text().length).toBeLessThanOrEqual(60)
    expect(error.attributes('title')).toBe(long)
    expect(cal.attributes('title')).toContain('failed: the solver refused')
    const mcmc = c.find('[data-testid="workflow-node-mcmc-1"]')
    expect(mcmc.classes()).not.toContain('failed')
    const warn = mcmc.find('[data-testid="workflow-step-warning-mcmc-1"]')
    expect(warn.text()).toContain('12')
    expect(warn.attributes('title')).toBe('12 simulations failed')
    expect(c.find('[data-testid="workflow-step-error-mcmc-1"]').exists()).toBe(false)
  })

  it('marks a step whose values a later step replaces, and steps on one path that differ', () => {
    const c = chart({ valueNotes: {
      'sliders-1': { replaced: ['m/alpha: replaced by calibration-1'], differs: [] },
      'mcmc-1': { replaced: [], differs: ['m/beta: 1 here, but calibrated in calibration-1 (before it)'] },
    } })
    const replaced = c.find('[data-testid="workflow-step-replaced-sliders-1"]')
    expect(replaced.text()).toBe('↻ 1 replaced later')
    // not in the box's tag line, which is clipped to the box's width
    expect(c.find('.wf-tag [data-testid="workflow-step-replaced-sliders-1"]').exists()).toBe(false)
    expect(c.find('.wf-notes [data-testid="workflow-step-differs-mcmc-1"]').exists()).toBe(true)
    expect(replaced.attributes('title')).toContain('m/alpha: replaced by calibration-1')
    const differs = c.find('[data-testid="workflow-step-differs-mcmc-1"]')
    expect(differs.text()).toBe('≠ 1 value differs')
    expect(c.find('[data-testid="workflow-node-mcmc-1"]').attributes('title'))
      .toContain('m/beta: 1 here, but calibrated in calibration-1 (before it)')
    expect(c.find('[data-testid="workflow-step-replaced-calibration-1"]').exists()).toBe(false)
    expect(c.find('[data-testid="workflow-step-differs-sliders-1"]').exists()).toBe(false)
  })

  it('marks a failed step with a red ! on its corner, not a red border (set by hand is red)', () => {
    const c = chart({
      states: { 'calibration-1': 'failed' },
      results: { 'calibration-1': { error: 'the solver refused' }, 'mcmc-1': { status: 'done' } },
    })
    const badge = c.find('[data-testid="workflow-failed-calibration-1"]')
    expect(badge.text()).toBe('!')
    expect(badge.attributes('title')).toBe('the solver refused')
    expect(c.find('[data-testid="workflow-failed-mcmc-1"]').exists()).toBe(false)
    // an error kept from an earlier run marks a step too, whatever its state now
    const kept = chart({ states: {}, results: { 'mcmc-1': { status: 'done', error: 'old' } } })
    expect(kept.find('[data-testid="workflow-failed-mcmc-1"]').exists()).toBe(true)
    // no rule paints a failure's border: a red border means set by hand
    const src = fs.readFileSync('src/components/WorkflowDiagram.vue', 'utf8')
    expect(src).not.toMatch(/\.failed\s*\{[^}]*border-color/)
    expect(src).not.toMatch(/worst-failed\s*\{[^}]*border-color/)
  })

  it('click only picks (outlined, `pick`), double-click opens once', async () => {
    const c = chart()
    const node = c.find('[data-testid="workflow-node-calibration-1"]')
    // a double-click is two clicks and a dblclick: only the dblclick asks for anything
    await node.trigger('click')
    await node.trigger('click')
    expect(node.classes()).toContain('picked')
    expect(c.emitted('select')).toBeUndefined()
    expect(c.emitted('open')).toBeUndefined()
    await node.trigger('dblclick')
    expect(c.emitted('open')).toEqual([['calibration-1']])
    expect(c.emitted('inspect')).toBeUndefined()
    // another box clicked moves the outline
    await c.find('[data-testid="workflow-node-sobol-1"]').trigger('click')
    expect(node.classes()).not.toContain('picked')
    // the help behind "?" and the tooltips say so
    expect(c.find('[data-testid="workflow-help"]').exists()).toBe(false)
    await c.find('[data-testid="workflow-help-toggle"]').trigger('click')
    const help = c.find('[data-testid="workflow-help"]').text().replace(/\s+/g, ' ')
    expect(help).toContain('Click a step to select it')
    expect(help).not.toContain('change its settings ·')
    expect(node.attributes('title')).toContain('Click: select it. Double-click: open it')
  })

  function pointers(c) {
    const pan = c.find('[data-testid="workflow-pan"]')
    pan.element.setPointerCapture = () => {}
    pan.element.releasePointerCapture = () => {}
    return pan
  }

  it('a box dragged elsewhere asks to go to that column and row; a click still selects', async () => {
    const c = chart()
    const pan = pointers(c)
    const node = c.find('[data-testid="workflow-node-sobol-1"]')
    await node.trigger('pointerdown', { button: 0, clientX: 10, clientY: 10, pointerId: 3 })
    // jsdom has no layout: the chart is at (0, 0), so a move is chart coordinates; two
    // columns right
    await pan.trigger('pointermove', { clientX: 10 + 2 * (250 + 96), clientY: 10, pointerId: 3 })
    expect(node.classes()).toContain('moving')
    await pan.trigger('pointerup', { clientX: 10 + 2 * (250 + 96), clientY: 10, pointerId: 3 })
    const [[placed]] = c.emitted('place')
    expect(placed.node).toBe('sobol-1')
    expect(placed.col).toBe(2)
    expect(typeof placed.row).toBe('number')
    // the click that ends a move does not select; the next one does
    await node.trigger('click')
    expect(node.classes()).not.toContain('picked')
    await node.trigger('click')
    expect(node.classes()).toContain('picked')
  })

  it('draws a box where it was moved to in its column, not in file order', () => {
    const top = (c, id) => parseFloat(c.find(`[data-testid="workflow-node-${id}"]`).attributes('style').match(/top: ([\d.]+)px/)[1])
    const before = chart()
    expect(top(before, 'sliders-1')).toBeLessThan(top(before, 'sobol-1'))
    const moved = chart({ layout: { positions: { 'sobol-1': { col: 0, row: -1 } }, drafts: [], links: [] } })
    expect(top(moved, 'sobol-1')).toBeLessThan(top(moved, 'sliders-1'))
  })

  it('draws an arrow from a box\'s handle to the box it is dropped on', async () => {
    const c = chart()
    const pan = pointers(c)
    const target = c.find('[data-testid="workflow-node-mcmc-1"]').element
    document.elementFromPoint = () => target
    await c.find('[data-testid="workflow-port-calibration-1"]').trigger('pointerdown',
      { button: 0, clientX: 5, clientY: 5, pointerId: 4 })
    await pan.trigger('pointermove', { clientX: 900, clientY: 40, pointerId: 4 })
    expect(c.find('[data-testid="workflow-drawing"]').exists()).toBe(true)
    expect(c.find('[data-testid="workflow-node-mcmc-1"]').classes()).toContain('over')
    await pan.trigger('pointerup', { clientX: 900, clientY: 40, pointerId: 4 })
    expect(c.emitted('connect')).toEqual([[{ source: 'calibration-1', target: 'mcmc-1' }]])
    expect(c.find('[data-testid="workflow-drawing"]').exists()).toBe(false)
    delete document.elementFromPoint
  })

  it('centres a box\'s handle on its right edge, where an arrow drawn from it starts', async () => {
    const px = (style, key) => parseFloat(style.match(new RegExp(`${key}: (-?[\\d.]+)px`))[1])
    const c = chart()
    const node = c.find('[data-testid="workflow-node-calibration-1"]')
    const port = c.find('[data-testid="workflow-port-calibration-1"]')
    // the box clips its text (overflow: hidden), so a handle inside it can never sit on the
    // edge: it is drawn beside the box instead (#462)
    expect(node.element.contains(port.element)).toBe(false)
    const box = node.attributes('style')
    const dot = port.attributes('style')
    const size = px(dot, 'width')
    const edge = px(box, 'left') + px(box, 'width')
    const middle = px(box, 'top') + px(box, 'height') / 2
    expect(px(dot, 'left') + size / 2).toBe(edge)
    expect(px(dot, 'top') + size / 2).toBe(middle)
    // and the line being drawn starts at the handle's centre
    pointers(c)
    await port.trigger('pointerdown', { button: 0, clientX: 5, clientY: 5, pointerId: 6 })
    const d = c.find('[data-testid="workflow-drawing"]').attributes('d')
    expect(d.startsWith(`M${edge},${middle} `)).toBe(true)
    // a drop on the handle of another box is a drop on that box
    expect(c.find('[data-testid="workflow-port-mcmc-1"]').attributes('data-node')).toBe('mcmc-1')
  })

  describe('zoom (#458)', () => {
    const px = (style, key) => parseFloat(style.match(new RegExp(`${key}: (-?[\\d.]+)px`))[1])
    const scaleOf = (c) => parseFloat(c.find('[data-testid="workflow-chart"]').attributes('style').match(/scale\(([\d.]+)\)/)[1])
    /** jsdom lays nothing out: give the pane the size a browser would. */
    function sized(c, w, h) {
      const el = c.find('[data-testid="workflow-pan"]').element
      Object.defineProperty(el, 'clientWidth', { configurable: true, value: w })
      Object.defineProperty(el, 'clientHeight', { configurable: true, value: h })
      return el
    }

    it('Fit shows the whole chart in the pane, as large as the pane allows', async () => {
      const c = chart()
      const style = c.find('[data-testid="workflow-chart"]').attributes('style')
      const [w, h] = [px(style, 'width'), px(style, 'height')]
      sized(c, w / 2, h * 4)
      await c.find('[data-testid="workflow-zoom-fit"]').trigger('click')
      expect(scaleOf(c)).toBeCloseTo(0.5)
      expect(c.find('[data-testid="workflow-zoom-reset"]').text()).toBe('50%')
      // the scrolled area is the drawn size, so the pane scrolls over exactly the chart
      const sizer = c.find('.wf-sizer').attributes('style')
      expect(px(sizer, 'width')).toBeCloseTo(w / 2)
      // the height counts too: a tall chart fits to the pane's height, not its width
      sized(c, w * 3, h / 4)
      await c.find('[data-testid="workflow-zoom-fit"]').trigger('click')
      expect(scaleOf(c)).toBeCloseTo(0.3)
      // a pane larger than the chart: Fit zooms in to fill it, whatever the zoom was
      sized(c, w * 1.5, h * 3)
      await c.find('[data-testid="workflow-zoom-fit"]').trigger('click')
      expect(scaleOf(c)).toBeCloseTo(1.5)
      await c.find('[data-testid="workflow-zoom-out"]').trigger('click')
      await c.find('[data-testid="workflow-zoom-fit"]').trigger('click')
      expect(scaleOf(c)).toBeCloseTo(1.5)
      // and no further than the zoom's limit
      sized(c, w * 5, h * 5)
      await c.find('[data-testid="workflow-zoom-fit"]').trigger('click')
      expect(scaleOf(c)).toBe(2)
    })

    it('zooming keeps the point under the pointer still, from a chart centred in the pane', async () => {
      const c = chart()
      const style = c.find('[data-testid="workflow-chart"]').attributes('style')
      const [w, h] = [px(style, 'width'), px(style, 'height')]
      const el = sized(c, w / 2, h / 2)
      const pinch = async (factor, x, y) => {
        el.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true, ctrlKey: true,
          deltaY: -Math.log(factor) / 0.002, clientX: x, clientY: y }))
        await c.vm.$nextTick()
      }
      // let the fit on opening settle, then start from actual size
      await c.vm.$nextTick()
      await c.find('[data-testid="workflow-zoom-reset"]').trigger('click')
      await pinch(0.4, 0, 0)
      expect(scaleOf(c)).toBeCloseTo(0.4)
      // drawn at 0.4 the chart is smaller than the pane, so it is centred and not scrolled
      el.scrollLeft = 0
      el.scrollTop = 0
      // 0.3 of the pane in is 0.25 of it into the chart, (0.3 - 0.05) / 0.4 = 0.625 of the chart
      await pinch(2, 0.3 * w, 0.3 * h)
      expect(scaleOf(c)).toBeCloseTo(0.8)
      expect(el.scrollLeft).toBeCloseTo(0.625 * w * 0.8 - 0.3 * w)
      expect(el.scrollTop).toBeCloseTo(0.625 * h * 0.8 - 0.3 * h)
    })

    it('the buttons zoom in, out and back to actual size, within limits', async () => {
      const c = chart()
      await c.find('[data-testid="workflow-zoom-in"]').trigger('click')
      expect(scaleOf(c)).toBeCloseTo(1.2)
      await c.find('[data-testid="workflow-zoom-reset"]').trigger('click')
      expect(scaleOf(c)).toBe(1)
      for (let i = 0; i < 20; i++) await c.find('[data-testid="workflow-zoom-out"]').trigger('click')
      expect(scaleOf(c)).toBe(0.3)
    })

    it('Ctrl/⌘ + wheel zooms; a plain wheel or trackpad pans the chart, both ways', async () => {
      const c = chart()
      const el = c.find('[data-testid="workflow-pan"]').element
      const wheel = async (init) => {
        const e = new WheelEvent('wheel', { bubbles: true, cancelable: true, ...init })
        el.dispatchEvent(e)
        await c.vm.$nextTick()
        return e
      }
      el.scrollLeft = 200
      el.scrollTop = 200
      // the chart's, not the page's: jsdom has no layout, so the scroll takes what it is set to
      expect((await wheel({ deltaX: 30, deltaY: -100 })).defaultPrevented).toBe(true)
      expect(scaleOf(c)).toBe(1)
      expect([el.scrollLeft, el.scrollTop]).toEqual([230, 100])
      await wheel({ deltaY: 50, shiftKey: true }) // a mouse wheel with Shift goes sideways
      expect([el.scrollLeft, el.scrollTop]).toEqual([280, 100])
      await wheel({ deltaY: 2, deltaMode: 1 }) // lines, as Firefox gives for a mouse wheel
      expect(el.scrollTop).toBe(132)
      expect((await wheel({ deltaY: -100, ctrlKey: true })).defaultPrevented).toBe(true)
      expect(scaleOf(c)).toBeGreaterThan(1)
      await wheel({ deltaY: 400, metaKey: true })
      expect(scaleOf(c)).toBeLessThan(1)
    })

    it('the toolbar sits in its own row above the chart, with real icons (user testing)', () => {
      const c = chart()
      const pan = c.find('[data-testid="workflow-pan"]')
      const bar = c.find('[role="toolbar"]')
      expect(pan.find('[role="toolbar"]').exists()).toBe(false)
      expect(bar.element.compareDocumentPosition(pan.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
      // an icon class on the button itself is broken by the button's `font: inherit`
      for (const [id, icon] of [['out', 'pi-minus'], ['in', 'pi-plus']]) {
        const b = c.find(`[data-testid="workflow-zoom-${id}"]`)
        expect(b.classes()).not.toContain('pi')
        expect(b.find(`i.pi.${icon}`).exists()).toBe(true)
      }
      const fitBtn = c.find('[data-testid="workflow-zoom-fit"]')
      expect(fitBtn.find('svg path').exists()).toBe(true)
      expect(fitBtn.find('svg').attributes('stroke')).toBe('currentColor')
      expect(fitBtn.text()).toBe('Fit')
    })

    it('zoomed far out, boxes show their names only, and --wf-scale is set for counter-scaling', async () => {
      const c = chart()
      const el = () => c.find('[data-testid="workflow-chart"]')
      expect(el().classes()).not.toContain('wf-far')
      expect(el().attributes('style')).toMatch(/--wf-scale: 1/)
      for (let i = 0; i < 3; i++) await c.find('[data-testid="workflow-zoom-out"]').trigger('click')
      expect(scaleOf(c)).toBeLessThan(0.6)
      expect(el().classes()).toContain('wf-far')
      expect(parseFloat(el().attributes('style').match(/--wf-scale: ([\d.]+)/)[1])).toBeCloseTo(scaleOf(c))
      // the far-mode CSS hides these under the class (jsdom applies no CSS)
      const node = el().find('[data-testid="workflow-node-sobol-1"]')
      expect(node.find('.wf-row2').exists()).toBe(true)
      expect(node.find('.wf-tag').exists()).toBe(true)
      expect(node.find('.wf-id').text()).toBe('sobol-1')
      await c.find('[data-testid="workflow-zoom-reset"]').trigger('click')
      expect(el().classes()).not.toContain('wf-far')
    })

    it('a box dragged while zoomed out lands in the column under the pointer', async () => {
      const c = chart()
      const style = c.find('[data-testid="workflow-chart"]').attributes('style')
      sized(c, px(style, 'width') / 2, px(style, 'height') * 4)
      await c.find('[data-testid="workflow-zoom-fit"]').trigger('click')
      const s = scaleOf(c)
      const pan = pointers(c)
      const node = c.find('[data-testid="workflow-node-sobol-1"]')
      // two columns right, in screen pixels at this zoom
      const dx = 2 * (250 + 96) * s
      await node.trigger('pointerdown', { button: 0, clientX: 10, clientY: 10, pointerId: 7 })
      await pan.trigger('pointermove', { clientX: 10 + dx, clientY: 10, pointerId: 7 })
      await pan.trigger('pointerup', { clientX: 10 + dx, clientY: 10, pointerId: 7 })
      expect(c.emitted('place')[0][0]).toMatchObject({ node: 'sobol-1', col: 2 })
    })
  })

  it('shows new steps and the arrows waiting for them dashed; double-click edits an arrow', async () => {
    const c = chart({ layout: { positions: {}, drafts: [{ id: 'new-1' }],
      links: [{ source: 'calibration-1', target: 'new-1', key: 'fixed_from' }] }, editing: 'new-1',
      runTab: 'Sensitivity' })
    const draft = c.find('[data-testid="workflow-node-new-1"]')
    expect(draft.classes()).toContain('draft')
    expect(draft.text()).toContain('run a panel to make it')
    // the new step the open tab's run makes is that box: no second placeholder
    const label = c.find('[data-testid="workflow-next-run-label"]')
    expect(label.text()).toBe('+')
    expect(label.attributes('title')).toBe('Running from the Sensitivity tab makes this new step.')
    expect(c.find('[data-testid="workflow-node-__next_run__"]').exists()).toBe(false)
    expect(c.findAll('.wf-edge.pending')).toHaveLength(1)
    await draft.trigger('click')
    expect(c.emitted('select-draft')).toEqual([['new-1']])
    await c.find('[data-testid="workflow-delete-new-1"]').trigger('click')
    expect(c.emitted('delete-draft')).toEqual([['new-1']])
    await c.find('[data-testid="workflow-edge-calibration-1-new-1"]').trigger('dblclick')
    await c.find('[data-testid="workflow-edge-calibration-1-mcmc-1"]').trigger('dblclick')
    expect(c.emitted('edit-edge')).toEqual([
      [{ source: 'calibration-1', target: 'new-1', key: 'fixed_from', pending: true }],
      [{ source: 'calibration-1', target: 'mcmc-1', key: 'result_from', pending: false }],
    ])
  })

  it('pans when the chart is dragged by its background, not by a step box', async () => {
    const c = chart()
    const pan = c.find('[data-testid="workflow-pan"]')
    pan.element.setPointerCapture = () => {}
    pan.element.releasePointerCapture = () => {}
    pan.element.scrollLeft = 100
    await pan.trigger('pointerdown', { button: 0, clientX: 300, clientY: 50, pointerId: 1 })
    await pan.trigger('pointermove', { clientX: 240, clientY: 50, pointerId: 1 })
    // jsdom has no layout, so scrollLeft takes whatever it is set to
    expect(pan.element.scrollLeft).toBe(160)
    await pan.trigger('pointerup', { pointerId: 1 })
    // a press on a step box is that box's (click, or drag to reorder): no pan
    pan.element.scrollLeft = 0
    await c.find('[data-testid="workflow-node-sobol-1"]').trigger('pointerdown', {
      button: 0, clientX: 300, clientY: 50, pointerId: 2 })
    await pan.trigger('pointermove', { clientX: 200, clientY: 50, pointerId: 2 })
    expect(pan.element.scrollLeft).toBe(0)
  })

  it('draws no colour key itself; the host\'s (WorkflowKey) goes in a corner overlay beside the pane', () => {
    expect(chart().find('.wf-overlay').exists()).toBe(false)
    const c = mount(WorkflowDiagram, { props: { steps },
      slots: { overlay: '<div data-testid="the-key">key</div>' } })
    const overlay = c.find('.wf-overlay')
    expect(overlay.find('[data-testid="the-key"]').exists()).toBe(true)
    // not in the scrolled pane, so it neither pans nor starts a pan
    expect(c.find('[data-testid="workflow-pan"]').find('[data-testid="the-key"]').exists()).toBe(false)
    expect(overlay.element.parentElement).toBe(c.find('[data-testid="workflow-pan"]').element.parentElement)
  })

  it('tells the key which categories it draws, failed among them', async () => {
    const c = chart()
    const last = () => c.emitted('key').at(-1)[0]
    expect(last()).toContain('cal')
    expect(last()).toContain('inherited')
    expect(last()).not.toContain('failed')
    expect(last()).not.toContain('surrogate')
    await c.setProps({ states: { 'calibration-1': 'failed' } })
    expect(last()).toContain('failed')
  })

  it('clicking the target opens it', async () => {
    const c = chart()
    await c.find('[data-testid="workflow-node-target"]').trigger('click')
    expect(c.emitted('open-target')).toHaveLength(1)
  })

  it('runs a step on_target from the target, not the model, and figures after what they read', () => {
    // the enterocyte workflow's shape: calibrations merged, sweeps on the merged target,
    // and external figures reading a sweep's results and another figure's output
    const c = chart({
      steps: [
        { id: 'kir', settings: {} },
        { id: 'whole_cell', fixed_from: ['kir'], settings: {} },
        { id: 'energy_cost', kind: 'sweep', on_target: true },
      ],
      figures: [
        { id: 'paper_plots', from: 'target', reads: ['workflow_result.json'], writes: ['pp/figures.json'] },
        { id: 'paper_figures', from: 'target',
          reads: ['pp/figures.json', 'energy_cost/sweep/sweep_results.npz', 'workflow_result.json'], writes: [] },
      ],
    })
    const left = (id) => parseFloat(c.find(`[data-testid="${id}"]`).attributes('style').match(/left: ([\d.]+)px/)[1])
    expect(left('workflow-node-target')).toBeGreaterThan(left('workflow-node-whole_cell'))
    expect(left('workflow-node-energy_cost')).toBeGreaterThan(left('workflow-node-target'))
    expect(left('workflow-figure-paper_figures')).toBeGreaterThan(left('workflow-node-energy_cost'))
    // the sweep takes the merged target, not the model
    expect(c.find('[data-testid="workflow-edge-target-energy_cost"]').exists()).toBe(true)
    expect(c.find('[data-testid="workflow-edge-model-energy_cost"]').exists()).toBe(false)
    expect(c.find('[data-testid="workflow-edge-energy_cost-figure:paper_figures"]').exists()).toBe(true)
    expect(c.find('[data-testid="workflow-edge-figure:paper_plots-figure:paper_figures"]').exists()).toBe(true)
  })

  it('draws a figure step after the steps it reads, after the target when one runs on it', () => {
    const c = chart({
      steps: [
        { id: 'fit', settings: {} },
        { id: 'run', kind: 'simulate', fixed_from: ['fit'] },
        { id: 'scan', kind: 'sweep', on_target: true },
        { id: 'traces', kind: 'figure', function: 'figures/standard_figures.py:sweep_traces',
          inputs: { sweep: { sweep: 'run' } } },
        { id: 'both', kind: 'figure', function: 'figures/mine.py:draw',
          inputs: { curves: { sweep: 'scan' }, fit: { values: 'fit' } } },
      ],
      results: { traces: { figures: ['figure/a.png', 'figure/b.png'] } },
    })
    const left = (id) => parseFloat(c.find(`[data-testid="${id}"]`).attributes('style').match(/left: ([\d.]+)px/)[1])
    expect(left('workflow-node-traces')).toBeGreaterThan(left('workflow-node-run'))
    // reads a sweep on the merged target, so sits right of it, and of the target
    expect(left('workflow-node-both')).toBeGreaterThan(left('workflow-node-scan'))
    expect(left('workflow-node-scan')).toBeGreaterThan(left('workflow-node-target'))
    for (const id of ['run-traces', 'scan-both', 'fit-both']) {
      expect(c.find(`[data-testid="workflow-edge-${id}"]`).exists(), id).toBe(true)
    }
    // a figure step takes nothing from the model, and is never merged into the target
    expect(c.find('[data-testid="workflow-edge-model-traces"]').exists()).toBe(false)
    expect(c.find('[data-testid="workflow-edge-traces-target"]').exists()).toBe(false)
    const box = c.find('[data-testid="workflow-node-traces"]').text()
    expect(box).toContain('figures · 2 files · sweep_traces')
    expect(box).toContain('sweep ← run')
    expect(c.find('[data-testid="workflow-node-run"]').text()).toContain('simulation')
  })

  it('puts sweeps, simulations and figures not merged into the target right of it', () => {
    // the enterocyte workflow: a sweep at a calibration's result and a figure reading it are
    // run after the fit, not merged into the target, so they sit right of the target box
    const c = chart({
      steps: [
        { id: 'sliders', kind: 'set', point: true, set: [{ parameter: 'm/a', value: 1 }] },
        { id: 'kir', start_from: 'sliders', settings: {} },
        { id: 'whole_cell', fixed_from: ['kir'], settings: {} },
        { id: 'dose', kind: 'set', point: true, set: [{ parameter: 'm/d', value: 2 }] },
        { id: 'scan', kind: 'sweep', result_from: 'kir', start_from: 'dose' },
        { id: 'run', kind: 'simulate', result_from: 'whole_cell' },
        { id: 'traces', kind: 'figure', function: 'figures/standard_figures.py:sweep_traces',
          inputs: { sweep: { sweep: 'scan' } } },
        { id: 'sobol', kind: 'sensitivity', settings: { sa_options: { method: 'sobol' } } },
      ],
    })
    const left = (id) => parseFloat(c.find(`[data-testid="${id}"]`).attributes('style').match(/left: ([\d.]+)px/)[1])
    const target = left('workflow-node-target')
    for (const id of ['scan', 'run', 'traces', 'dose']) {
      expect(left(`workflow-node-${id}`), id).toBeGreaterThan(target)
    }
    // what is merged into the target, what it takes from, and the analyses stay left of it
    for (const id of ['sliders', 'kir', 'whole_cell', 'sobol']) {
      expect(left(`workflow-node-${id}`), id).toBeLessThan(target)
    }
    // every arrow still points right
    expect(left('workflow-node-scan')).toBeGreaterThan(left('workflow-node-dose'))
    expect(left('workflow-node-traces')).toBeGreaterThan(left('workflow-node-scan'))
    expect(c.find('[data-testid="workflow-edge-kir-scan"]').exists()).toBe(true)
  })

  it('keeps a sweep left when a calibration takes from it, and lays out no target for sweeps alone', () => {
    expect([...stepsAfterTarget([
      { id: 'scan', kind: 'sweep' },
      { id: 'fit', start_from: 'scan', settings: {} },
    ])]).toEqual([])
    expect([...stepsAfterTarget([{ id: 'scan', kind: 'sweep' }])]).toEqual([])
    // and whatever takes from a step right of the target goes right of it too
    expect([...stepsAfterTarget([
      { id: 'fit', settings: {} },
      { id: 'scan', kind: 'sweep', result_from: 'fit' },
      { id: 'mcmc', kind: 'uq', result_from: 'scan' },
    ])].sort()).toEqual(['mcmc', 'scan'])
  })

  it('arrows into or out of one box run side by side, and the whole of one lights up', async () => {
    const c = chart({
      steps: [
        { id: 'kir', settings: {} },
        { id: 'sglt1', settings: {} },
        { id: 'whole_cell', fixed_from: ['kir', 'sglt1'], settings: {} },
        { id: 'sweep_a', kind: 'sweep', on_target: true },
        { id: 'sweep_b', kind: 'sweep', on_target: true },
      ],
    })
    const path = (id) => c.find(`[data-testid="workflow-edge-${id}"]`).attributes('d')
    // no two arrows share a line: each has its own route
    expect(path('kir-whole_cell')).not.toBe(path('sglt1-whole_cell'))
    const end = (d) => d.trim().split(/\s+/).slice(-1)[0]
    expect(end(path('kir-whole_cell'))).not.toBe(end(path('sglt1-whole_cell')))
    expect(path('target-sweep_a')).not.toBe(path('target-sweep_b'))
    // hovering an arrow lights all of it (the drawn path, not a piece) and labels it
    await c.find('[data-testid="workflow-edge-kir-whole_cell"]').trigger('mouseenter')
    const lit = c.findAll('.wf-edge.lit')
    expect(lit).toHaveLength(1)
    expect(lit[0].attributes('d')).toBe(path('kir-whole_cell'))
    expect(c.find('.wf-edge-label.lit').text()).toBe('fixed')
    await c.find('[data-testid="workflow-edge-kir-whole_cell"]').trigger('mouseleave')
    expect(c.findAll('.wf-edge.lit')).toHaveLength(0)
    // the arrow whose detail is open stays lit
    await c.setProps({ active: { source: 'target', target: 'sweep_b', key: 'on_target' } })
    expect(c.find('.wf-edge.lit').attributes('d')).toBe(path('target-sweep_b'))
  })

  it('clicking an arrow says which it is, and does not pan', async () => {
    const c = chart()
    const pan = c.find('[data-testid="workflow-pan"]')
    pan.element.setPointerCapture = () => { throw new Error('should not pan') }
    const hit = c.find('[data-testid="workflow-edge-calibration-1-mcmc-1"]')
    await hit.trigger('pointerdown', { button: 0, pointerId: 1 })
    // an arrow between steps: a click selects it (lit); a double-click opens the arrow
    // dialog (what passes, change it, pass more)
    await hit.trigger('click')
    expect(c.emitted('edit-edge')).toBeUndefined()
    expect(c.find('.wf-edge.lit').exists()).toBe(true)
    await hit.trigger('dblclick')
    expect(c.emitted('edit-edge')).toEqual([
      [{ source: 'calibration-1', target: 'mcmc-1', key: 'result_from', pending: false }],
    ])
    // one from the model shows what passes, with nothing to change
    await c.find('[data-testid="workflow-edge-model-sliders-1"]').trigger('click')
    expect(c.emitted('edge')).toEqual([[{ source: 'model', target: 'sliders-1', key: 'model', files: null }]])
  })

  it('a press on the Target box is a click on it, not a pan', async () => {
    // a captured pointer sends the browser's click to the chart, so the box never gets it
    const c = chart()
    const captured = []
    const pan = c.find('[data-testid="workflow-pan"]')
    pan.element.setPointerCapture = (id) => captured.push(id)
    const target = c.find('[data-testid="workflow-node-target"]')
    await target.find('.wf-id').trigger('pointerdown', { button: 0, pointerId: 1 })
    expect(captured).toEqual([])
    await pan.trigger('pointerdown', { button: 0, pointerId: 2 })
    expect(captured).toEqual([2])
  })

  it('shows where a dragged new step can go, and drops it there', async () => {
    const c = chart()
    const pan = c.find('[data-testid="workflow-pan"]')
    const types = ['application/x-cuflynx-new-step']
    // jsdom has no layout: the chart is at (0, 0). The gap between the first and second
    // columns of steps (x of step column 1, less the space between columns)
    const gapX = 8 + 2 * (250 + 96) - 96 / 2
    await pan.trigger('dragover', { clientX: gapX, clientY: 60, dataTransfer: { types } })
    expect(c.find('[data-testid="workflow-drop-gap-1"]').classes()).toContain('on')
    expect(c.find('[data-testid="workflow-drop-gap-0"]').classes()).not.toContain('on')
    await pan.trigger('drop', { clientX: gapX, clientY: 60, dataTransfer: { types } })
    const [[gap]] = c.emitted('add-draft')
    // a new column of steps at 1: the boxes in it and right of it move one on
    expect(gap).toMatchObject({ col: 1, row: 0 })
    expect(gap.shift).toEqual({ 'calibration-1': { col: 2, row: 1 }, 'mcmc-1': { col: 3, row: 3 } })

    // in a column: a bar where it would sit
    const colX = 8 + 1 * (250 + 96) + 100
    await pan.trigger('dragover', { clientX: colX, clientY: 5, dataTransfer: { types } })
    expect(c.find('[data-testid="workflow-drop-cell"]').exists()).toBe(true)
    await pan.trigger('drop', { clientX: colX, clientY: 5, dataTransfer: { types } })
    expect(c.emitted('add-draft')[1][0]).toMatchObject({ col: 0 })

    // after the target: a simulation
    await pan.trigger('dragover', { clientX: 5000, clientY: 60, dataTransfer: { types } })
    expect(c.find('[data-testid="workflow-drop-after"]').classes()).toContain('on')
    await pan.trigger('drop', { clientX: 5000, clientY: 60, dataTransfer: { types } })
    expect(c.emitted('add-draft')[2]).toEqual([{ onTarget: true }])
    // something else dragged over the chart is not ours
    await pan.trigger('dragover', { clientX: gapX, clientY: 60, dataTransfer: { types: ['Files'] } })
    expect(c.find('[data-testid="workflow-drop-gap-1"]').exists()).toBe(false)
  })

  it('an arrow goes left to right only: a box in the same column or left of it is refused', async () => {
    const c = chart()
    const pan = pointers(c)
    // sobol-1 is in the same column as sliders-1; calibration-1 is right of sliders-1
    const left = c.find('[data-testid="workflow-node-sliders-1"]').element
    document.elementFromPoint = () => left
    await c.find('[data-testid="workflow-port-calibration-1"]').trigger('pointerdown',
      { button: 0, clientX: 5, clientY: 5, pointerId: 6 })
    await pan.trigger('pointermove', { clientX: 20, clientY: 40, pointerId: 6 })
    expect(c.find('[data-testid="workflow-node-sliders-1"]').classes()).toContain('blocked')
    await pan.trigger('pointerup', { clientX: 20, clientY: 40, pointerId: 6 })
    expect(c.emitted('connect')).toBeUndefined()
    expect(c.emitted('refused')[0][0]).toContain('left to right')
    const same = c.find('[data-testid="workflow-node-sobol-1"]').element
    document.elementFromPoint = () => same
    await c.find('[data-testid="workflow-port-sliders-1"]').trigger('pointerdown',
      { button: 0, clientX: 5, clientY: 5, pointerId: 7 })
    await pan.trigger('pointerup', { clientX: 20, clientY: 40, pointerId: 7 })
    expect(c.emitted('connect')).toBeUndefined()
    delete document.elementFromPoint
  })

  it('a model or action box dropped from the step prep box carries what it is', async () => {
    const c = chart()
    const pan = c.find('[data-testid="workflow-pan"]')
    const model = { module_type: 'i_K1', parameterisation: 'k1998' }
    const types = ['application/x-cuflynx-new-step']
    const colX = 8 + 1 * (250 + 96) + 100
    await pan.trigger('drop', { clientX: colX, clientY: 5, dataTransfer: { types,
      getData: () => JSON.stringify({ model }) } })
    expect(c.emitted('add-draft')[0][0]).toMatchObject({ col: 0, model })
    // after the target is only a simulation of the merged target
    await pan.trigger('drop', { clientX: 5000, clientY: 60, dataTransfer: { types,
      getData: () => JSON.stringify({ action: 'set' }) } })
    expect(c.emitted('add-draft')).toHaveLength(1)
    expect(c.emitted('refused')[0][0]).toContain('After the target')
  })

  it('a press on a box captures the pointer only once it moves, so a click reaches the box', async () => {
    // captured at once, the browser sends the click to the chart, and the box never hears it
    const c = chart()
    const pan = c.find('[data-testid="workflow-pan"]')
    const captured = []
    pan.element.setPointerCapture = (id) => captured.push(id)
    pan.element.releasePointerCapture = () => {}
    const node = c.find('[data-testid="workflow-node-sobol-1"]')
    await node.trigger('pointerdown', { button: 0, clientX: 10, clientY: 10, pointerId: 9 })
    await pan.trigger('pointermove', { clientX: 11, clientY: 10, pointerId: 9 })
    expect(captured).toEqual([])
    await pan.trigger('pointermove', { clientX: 40, clientY: 10, pointerId: 9 })
    expect(captured).toEqual([9])
    await pan.trigger('pointerup', { clientX: 40, clientY: 10, pointerId: 9 })
  })

  it('a move that pushes the steps taking from the box on says so', async () => {
    const c = chart()
    const pan = pointers(c)
    const node = c.find('[data-testid="workflow-node-sliders-1"]')
    // into calibration-1's column, which takes from sliders-1 (start_from)
    await node.trigger('pointerdown', { button: 0, clientX: 10, clientY: 10, pointerId: 11 })
    await pan.trigger('pointermove', { clientX: 10 + (250 + 96), clientY: 10, pointerId: 11 })
    await pan.trigger('pointerup', { clientX: 10 + (250 + 96), clientY: 10, pointerId: 11 })
    expect(c.emitted('place')[0][0]).toMatchObject({ node: 'sliders-1', col: 1 })
    expect(c.emitted('notice')[0][0]).toContain('calibration-1 takes from sliders-1')
    expect(c.emitted('notice')[0][0]).toContain('left to right')
  })

  it('says in every zone what a drop there does while a box is moved (#482)', async () => {
    const c = chart()
    const pan = pointers(c)
    await c.find('[data-testid="workflow-node-sobol-1"]').trigger('pointerdown',
      { button: 0, clientX: 10, clientY: 10, pointerId: 12 })
    // into the column of mcmc-1, the third stage
    await pan.trigger('pointermove', { clientX: 10 + 2 * (250 + 96), clientY: 10, pointerId: 12 })
    const gap = c.find('[data-testid="workflow-drop-gap-1"]')
    expect(gap.text()).toContain('New stage here')
    expect(gap.text()).toContain('later stages shift right')
    expect(c.find('[data-testid="workflow-drop-after"]').text())
      .toBe('After the target: simulations and figures only')
    expect(c.find('[data-testid="workflow-drop-col"]').text()).toBe('Stage 3')
    // beside mcmc-1, a bar; in the empty column after the last stage, a ghost box
    expect(c.find('[data-testid="workflow-drop-cell"]').classes()).toContain('wf-drop-bar')
    await pan.trigger('pointermove', { clientX: 10 + 3 * (250 + 96), clientY: 10, pointerId: 12 })
    expect(c.find('[data-testid="workflow-drop-col"]').text()).toBe('Stage 4')
    expect(c.find('[data-testid="workflow-drop-cell"]').classes()).toContain('wf-drop-ghost')
    await pan.trigger('pointerup', { clientX: 10 + 3 * (250 + 96), clientY: 10, pointerId: 12 })
    expect(c.find('[data-testid="workflow-drop-col"]').exists()).toBe(false)
  })

  it('an accepted drop says nothing at the pointer, and the release does it (#482)', async () => {
    const c = chart()
    const pan = pointers(c)
    await c.find('[data-testid="workflow-node-sliders-1"]').trigger('pointerdown',
      { button: 0, clientX: 10, clientY: 10, pointerId: 13 })
    await pan.trigger('pointermove', { clientX: 10 + (250 + 96), clientY: 10, pointerId: 13 })
    // the lit column says where it lands; no second box follows the pointer
    expect(c.find('[data-testid="workflow-drop-label"]').exists()).toBe(false)
    expect(c.find('[data-testid="workflow-drop-col"]').exists()).toBe(true)
    await pan.trigger('pointerup', { clientX: 10 + (250 + 96), clientY: 10, pointerId: 13 })
    expect(c.emitted('place')[0][0]).toMatchObject({ node: 'sliders-1', col: 1 })
    expect(c.emitted('notice')[0][0]).toContain('calibration-1 takes from sliders-1')
    expect(c.find('[data-testid="workflow-drop-label"]').exists()).toBe(false)
  })

  it('a zone where a drop is refused is red before release, saying why (#482)', async () => {
    const c = chart()
    const pan = pointers(c)
    await c.find('[data-testid="workflow-node-sobol-1"]').trigger('pointerdown',
      { button: 0, clientX: 10, clientY: 10, pointerId: 14 })
    // after the target, where only a simulation of the merged target goes
    await pan.trigger('pointermove', { clientX: 1400, clientY: 10, pointerId: 14 })
    const after = c.find('[data-testid="workflow-drop-after"]')
    expect(after.classes()).toContain('on')
    expect(after.classes()).toContain('refused')
    const label = c.find('[data-testid="workflow-drop-label"]')
    expect(label.classes()).toContain('refused')
    await pan.trigger('pointerup', { clientX: 1400, clientY: 10, pointerId: 14 })
    expect(c.emitted('place')).toBeUndefined()
    const [[why]] = c.emitted('refused')
    expect(label.text()).toBe(`Can't drop here: ${why}`)
    // a model box dragged in over it is refused too; a plain new step is not
    const types = ['application/x-cuflynx-new-step', 'application/x-cuflynx-new-step-kind-model']
    await pan.trigger('dragover', { clientX: 5000, clientY: 60, dataTransfer: { types } })
    expect(c.find('[data-testid="workflow-drop-after"]').classes()).toContain('refused')
    expect(c.find('[data-testid="workflow-drop-label"]').text()).toContain("Can't drop here")
    await pan.trigger('dragover', { clientX: 5000, clientY: 60,
      dataTransfer: { types: ['application/x-cuflynx-new-step'] } })
    expect(c.find('[data-testid="workflow-drop-after"]').classes()).not.toContain('refused')
    expect(c.find('[data-testid="workflow-drop-label"]').exists()).toBe(false)
  })

  it('a model box and an action box say what they are', () => {
    const c = chart({ layout: { positions: {}, links: [], drafts: [
      { id: 'new-1', model: { module_type: 'i_K1', parameterisation: 'k1998' } },
      { id: 'new-2', action: 'set' }] } })
    expect(c.find('[data-testid="workflow-node-new-1"]').text()).toContain('click: choose what it does')
    const set = c.find('[data-testid="workflow-node-new-2"]')
    expect(set.text()).toContain('Set values by hand')
    expect(set.classes()).toContain('set-action')
  })

  it("a drop writes the layout's own column, not the drawn one, where a column was closed up", async () => {
    // as in the enterocyte layout: the first column was saved as 1 (column 0 emptied), so the
    // chart draws it as 0; a drop in calibration-1's drawn column 1 is its saved column 2
    const c = chart({ layout: { positions: { 'sliders-1': { col: 1, row: 0 }, 'sobol-1': { col: 1, row: 1 } },
      drafts: [], links: [] } })
    const pan = c.find('[data-testid="workflow-pan"]')
    const types = ['application/x-cuflynx-new-step']
    const colX = 8 + 2 * (250 + 96) + 100
    await pan.trigger('drop', { clientX: colX, clientY: 5, dataTransfer: { types, getData: () => '{}' } })
    expect(c.emitted('add-draft')[0][0]).toMatchObject({ col: 2 })
    // a new stage in the gap before it: it takes column 2, and calibration-1 and mcmc-1 move on
    const gapX = 8 + 2 * (250 + 96) - 96 / 2
    await pan.trigger('drop', { clientX: gapX, clientY: 5, dataTransfer: { types, getData: () => '{}' } })
    const gap = c.emitted('add-draft')[1][0]
    expect(gap.col).toBe(2)
    expect(gap.shift).toMatchObject({ 'calibration-1': { col: 3 }, 'mcmc-1': { col: 4 } })
  })

  it('draws an arrow into the target only for values no later step carries on', () => {
    const kirSteps = [
      { id: 'kir' },
      { id: 'sglt1' },
      { id: 'whole_cell', fixed_from: ['kir', { step: 'sglt1', parameters: ['a_mod'] }] },
    ]
    const details = { kir: { calibrates: [{ model_name: 'k_mod' }] },
                      sglt1: { calibrates: [{ model_name: 'a_mod' }, { model_name: 'b_mod' }] } }
    const c = chart({ steps: kirSteps, details, states: {}, results: {} })
    const into = c.findAll('.wf-hit').map((h) => h.attributes('data-testid'))
      .filter((t) => t.endsWith('-target'))
    // kir's values all reach the target through whole_cell; sglt1's b_mod does not
    expect(into.sort()).toEqual(['workflow-edge-sglt1-target', 'workflow-edge-whole_cell-target'])
    // the target box still names every step whose values it merges
    expect(c.find('[data-testid="workflow-node-target"]').text()).toContain('kir')
  })

  it('a combine step takes its inputs\' place in the target, and says which it chose', () => {
    const fits = [
      { id: 'fit-a' }, { id: 'fit-b' },
      { id: 'best', kind: 'combine', combine_from: ['fit-a', 'fit-b'], combine: { method: 'best_fit' } },
    ]
    const c = chart({ steps: fits, details: {}, states: {}, results: { best: { chosen_from: 'fit-b' } } })
    const hits = c.findAll('.wf-hit').map((h) => h.attributes('data-testid'))
    expect(hits).toEqual(expect.arrayContaining(['workflow-edge-fit-a-best', 'workflow-edge-fit-b-best']))
    expect(hits.filter((t) => t.endsWith('-target'))).toEqual(['workflow-edge-best-target'])
    const box = c.find('[data-testid="workflow-node-best"]').text()
    expect(box).toContain('chosen by cost')
    expect(box).toContain('chose fit-b')
  })

  it('a shared fit step is one box with its parts inside, and reaches the target', () => {
    const fits = [
      { id: 'both', kind: 'shared_fit', tie: [['A/k', 'B/k']], settings: { param_id_method: 'CMA-ES' },
        parts: [{ id: 'part-a', obs_data: 'a_obs.json', params_for_id: 'a_params.json' },
                { id: 'part-b', obs_data: 'b_obs.json', params_for_id: 'b_params.json' }] },
    ]
    const c = chart({ steps: fits, details: {}, states: {}, results: {} })
    // the parts are not boxes of their own, and no arrow comes from them
    expect(c.findAll('.wf-node').map((n) => n.attributes('data-testid'))).toEqual(['workflow-node-both'])
    const hits = c.findAll('.wf-hit').map((h) => h.attributes('data-testid'))
    expect(hits.filter((t) => t.includes('part-'))).toEqual([])
    expect(hits).toContain('workflow-edge-both-target')
    const box = c.find('[data-testid="workflow-node-both"]')
    expect(box.classes()).toContain('cal')
    expect(box.text()).toContain('shared fit')
    expect(box.findAll('.wf-part').map((p) => p.text())).toEqual(['part-a', 'part-b'])
    expect(box.find('[data-testid="workflow-part-both-part-a"]').attributes('title')).toContain('a_obs.json')
    expect(box.find('.wf-detail').text()).toBe('1 tied · CMA-ES')
    // its stage is named by its kind in words
    expect(c.findAll('[data-testid^="workflow-col-head-"]').map((h) => h.text())).toContain('Stage 1 · shared fit')
  })

  it('a reduction chosen by hand is an orange box that names what it keeps', () => {
    const steps = [{ id: 'keep', kind: 'reduction', params_for_id: 'data/keep_params_for_id.json',
      settings: { param_reduction_options: { method: 'manual', parameters: ['m/alpha', 'm/beta'], reason: 'x' } } }]
    const c = chart({ steps, details: {}, states: {}, results: {} })
    const box = c.find('[data-testid="workflow-node-keep"]')
    expect(box.classes()).toContain('chosen')
    expect(box.text()).toContain('2 to calibrate · chosen by hand')
    expect(box.text()).toContain('alpha, beta')
  })

  it('a box with settings not in the workflow yet says unsaved, and its menu discards them (#833)', async () => {
    const c = chart({ unsaved: ['calibration-1', 'new-1'],
      layout: { positions: {}, links: [], drafts: [{ id: 'new-1' }] } })
    expect(c.findAll('[data-testid^="workflow-unsaved-"]').map((b) => b.text())).toEqual(['unsaved', 'unsaved'])
    for (const id of ['calibration-1', 'new-1']) {
      // beside the box, not in it: a box zoomed out shows only its name
      expect(c.find(`[data-testid="workflow-node-${id}"] [data-testid="workflow-unsaved-${id}"]`).exists()).toBe(false)
      expect(c.find(`[data-testid="workflow-node-${id}"]`).attributes('title')).toContain('not in the workflow yet')
      await c.find(`[data-testid="workflow-node-${id}"]`).trigger('contextmenu')
      await c.find('[data-testid="workflow-menu-discard"]').trigger('click')
    }
    expect(c.emitted('discard-kept')).toEqual([['calibration-1'], ['new-1']])
    await c.find('[data-testid="workflow-node-sobol-1"]').trigger('contextmenu')
    expect(c.find('[data-testid="workflow-menu-discard"]').exists()).toBe(false)
  })

  it('an orange box offers Calibrate these, on the box and in its right-click menu', async () => {
    const steps = [{ id: 'keep', kind: 'reduction', params_for_id: 'data/keep_params_for_id.json',
      settings: { param_reduction_options: { method: 'manual', parameters: ['m/alpha'], reason: 'x' } } },
    { id: 'calibration-1', model: { cellml_model_path: 'm.cellml' } }]
    const c = chart({ steps, details: {}, states: {}, results: {} })
    expect(c.find('[data-testid="workflow-calibrate-calibration-1"]').exists()).toBe(false)
    await c.find('[data-testid="workflow-calibrate-keep"]').trigger('click')
    expect(c.emitted('calibrate-reduction')).toEqual([['keep']])
    await c.find('[data-testid="workflow-node-keep"]').trigger('contextmenu')
    await c.find('[data-testid="workflow-menu-calibrate"]').trigger('click')
    expect(c.emitted('calibrate-reduction')).toEqual([['keep'], ['keep']])
  })

  it('a Draw figures box goes after the target; dropped in a column or a gap it is put there, saying so', async () => {
    const c = chart()
    const pan = c.find('[data-testid="workflow-pan"]')
    const dataTransfer = { types: ['application/x-cuflynx-new-step'],
      getData: () => JSON.stringify({ action: 'figure' }) }
    const afterTarget = [{ onTarget: true, action: 'figure' }]
    await pan.trigger('drop', { clientX: 5000, clientY: 60, dataTransfer })
    expect(c.emitted('add-draft')).toEqual([afterTarget])
    expect(c.emitted('notice')).toBeUndefined()
    const gapX = 8 + 2 * (250 + 96) - 96 / 2
    const colX = 8 + 1 * (250 + 96) + 100
    await pan.trigger('drop', { clientX: gapX, clientY: 60, dataTransfer })
    await pan.trigger('drop', { clientX: colX, clientY: 5, dataTransfer })
    expect(c.emitted('add-draft')).toEqual([afterTarget, afterTarget, afterTarget])
    expect(c.emitted('notice')).toHaveLength(2)
    expect(c.emitted('notice')[0][0]).toContain('Draw figures goes after the target, so it was put there')
    expect(c.emitted('refused')).toBeUndefined()
    // another action box is still refused after the target
    await pan.trigger('drop', { clientX: 5000, clientY: 60,
      dataTransfer: { ...dataTransfer, getData: () => JSON.stringify({ action: 'set' }) } })
    expect(c.emitted('add-draft')).toHaveLength(3)
    expect(c.emitted('refused')[0][0]).toContain('or Draw figures')
  })

  it('a sweep step names what it varies and its runs; a simulate step is a simulation', () => {
    const c = chart({ steps: [
      { id: 'scan', kind: 'sweep', on_target: true, sweep: { design: 'grid', parameters: {
        'global/E_lv_A': { min: 1e8, max: 5e8, points: 5 }, 'aortic_root/C': { factors: [0.5, 1, 2] } } } },
      { id: 'once', kind: 'simulate', on_target: true }], details: {}, states: {}, results: {} })
    const scan = c.find('[data-testid="workflow-node-scan"]').text()
    expect(scan).toContain('sweep · 15 runs')
    expect(scan).toContain('varies E_lv_A, C')
    expect(c.find('[data-testid="workflow-node-once"]').text()).toContain('simulation')
  })

  it("counts a sweep's zip group once in its runs", () => {
    const c = chart({ steps: [
      { id: 'scan', kind: 'sweep', on_target: true, sweep: { design: 'one_at_a_time',
        parameters: { 'm/alpha': { values: [1, 2, 3] }, 'm/beta': { factors: [0.5, 1, 2] },
          'm/gamma': { values: [1, 2] } }, zip: [['m/alpha', 'm/beta']] } }],
    details: {}, states: {}, results: {} })
    // alpha and beta as one axis of 3, then gamma's 2 (not 3 + 3 + 2)
    expect(c.find('[data-testid="workflow-node-scan"]').text()).toContain('sweep · 5 runs')
  })

  it('Simulate and Sweep boxes go after the target, saying so when dropped elsewhere', async () => {
    const c = chart()
    const pan = c.find('[data-testid="workflow-pan"]')
    const drop = (action, clientX) => pan.trigger('drop', { clientX, clientY: 60, dataTransfer: {
      types: ['application/x-cuflynx-new-step'], getData: () => JSON.stringify({ action }) } })
    await drop('simulate', 5000)
    await drop('sweep', 8 + 2 * (250 + 96) - 96 / 2)
    expect(c.emitted('add-draft')).toEqual([[{ onTarget: true, action: 'simulate' }],
      [{ onTarget: true, action: 'sweep' }]])
    expect(c.emitted('notice')).toHaveLength(1)
    expect(c.emitted('notice')[0][0]).toContain('Sweep goes after the target')
    expect(c.emitted('refused')).toBeUndefined()
  })

  it('a Simulate or Sweep box opens its own form on a click; a double-click is not a simulation', async () => {
    const c = chart({ layout: { positions: {}, links: [], drafts: [
      { id: 'new-3', on_target: true, action: 'simulate' }, { id: 'new-4', on_target: true, action: 'sweep' }] } })
    const sim = c.find('[data-testid="workflow-node-new-3"]')
    const sweep = c.find('[data-testid="workflow-node-new-4"]')
    expect(sim.text()).toContain('Simulate: click, then give its obs_data')
    expect(sweep.text()).toContain('Sweep: click to choose what varies')
    await sim.trigger('click')
    await sweep.trigger('click')
    await sweep.trigger('dblclick')
    expect(c.emitted('select-draft')).toEqual([['new-3'], ['new-4']])
    expect(c.emitted('setup-sweep')).toBeUndefined()
  })

  it('a Draw figures box after the target opens its own form, not a simulation', async () => {
    const c = chart({ layout: { positions: {},
      drafts: [{ id: 'new-3', on_target: true, action: 'figure' }], links: [] } })
    const box = c.find('[data-testid="workflow-node-new-3"]')
    expect(box.text()).toContain('Draw figures')
    expect(box.text()).not.toContain('Simulation')
    await box.trigger('click')
    expect(c.emitted('select-draft')).toEqual([['new-3']])
    expect(c.emitted('setup-sweep')).toBeUndefined()
  })

  it('a box after the target is a simulation, set up in its form', async () => {
    const c = chart({ layout: { positions: {}, drafts: [{ id: 'new-2', on_target: true }], links: [] } })
    const box = c.find('[data-testid="workflow-node-new-2"]')
    expect(box.text()).toContain('Simulation')
    await box.trigger('click')
    await box.trigger('dblclick')
    expect(c.emitted('setup-sweep')).toEqual([['new-2'], ['new-2']])
    expect(c.emitted('select-draft')).toBeUndefined()
  })

  it('draws values given to the model source into the model box, from a column before it', () => {
    // CA #692: the values are in the model source, so every step generated from it has them
    const c = chart({ origins: { boxes: [
      { id: '__set_by_hand__', title: 'Values set by hand', mark: 'set_by_hand', to: ['model'], values: [] },
    ] } })
    expect(c.find('[data-testid="workflow-edge-origin:__set_by_hand__-model"]').exists()).toBe(true)
    const left = (w) => parseFloat(w.attributes('style').match(/left: ([\d.-]+)px/)[1])
    const hand = c.find('[data-testid="workflow-origin-set_by_hand"]')
    const model = c.find('[data-testid="workflow-node-model"]')
    const firstStep = c.find('[data-testid="workflow-node-sliders-1"]')
    expect(left(hand)).toBeLessThan(left(model))
    expect(left(model)).toBeLessThan(left(firstStep))
  })

  it("shows where the model's values come from, as CA's provenance boxes them", async () => {
    const c = chart({ origins: {
      model_counts: { unclassified: 73 },
      boxes: [
        { id: '__set_by_hand__', title: 'Values set by hand', mark: 'set_by_hand', to: ['target'],
          values: [{ name: 'v_ref_Kir_Kir', value: 775.4, units: 'fmol', note: 'a normalisation' }] },
        { id: '__measured__', title: 'Measured values', mark: 'measured', to: ['calibration-1'],
          values: [{ name: 'c_K_i', value: 140, units: 'mM', note: 'Krapivinsky 1998' }] },
      ],
    } })
    const hand = c.find('[data-testid="workflow-origin-set_by_hand"]')
    const measured = c.find('[data-testid="workflow-origin-measured"]')
    expect(hand.classes()).toContain('hand')
    expect(measured.classes()).toContain('measured')
    const top = (w) => parseFloat(w.attributes('style').match(/top: ([\d.-]+)px/)[1])
    const model = c.find('[data-testid="workflow-node-model"]')
    // set by hand above the model, measured below it, in the model's column
    expect(top(hand)).toBeLessThan(top(model))
    expect(top(measured)).toBeGreaterThan(top(model))
    expect(model.text()).toContain('73 unclassified')
    expect(c.find('[data-testid="workflow-edge-origin:__set_by_hand__-target"]').exists()).toBe(true)
    expect(c.find('[data-testid="workflow-edge-origin:__measured__-calibration-1"]').exists()).toBe(true)
    await hand.trigger('click')
    await c.find('[data-testid="workflow-edge-origin:__measured__-calibration-1"]').trigger('click')
    expect(c.emitted('origin')).toEqual([['__set_by_hand__'], ['__measured__']])
  })

  it("boxes every value of the target by its origin, from CA's plan", async () => {
    const c = chart({ origins: { model_counts: {}, boxes: [
      { id: 'measured', title: 'Values from literature', mark: 'measured', to: ['model'], values: [
        { name: 'm/K', value: 1, units: 'mM', note: 'smith2001', calibrated_by: ['calibration-1'] },
        { name: 'm/V', value: 2, units: 'mM', note: 'smith2001', calibrated_by: [], estimated_by: ['uq-1'] }] },
      { id: 'to_calibrate', title: 'Values to be calibrated', mark: 'to_calibrate',
        to: ['calibration-1'], values: [{ name: 'm/k', value: 3, units: '', note: '', calibrated_by: ['calibration-1'] }] },
      { id: 'unrecorded', title: 'Origin not recorded', mark: 'unclassified', to: ['model'],
        values: [{ name: 'm/x', value: 4, units: '', note: '', calibrated_by: [] }] },
    ] } })
    const lit = c.find('[data-testid="workflow-origin-measured"]')
    expect(lit.text()).toContain('cited · 2 values · 1 calibrated · 1 estimated')
    expect(lit.attributes('title')).toContain('m/K = 1: smith2001 (calibrated in calibration-1)')
    expect(lit.attributes('title')).toContain('m/V = 2: smith2001 (estimated in uq-1)')
    const used = chart({ origins: { model_counts: {}, boxes: [
      { id: 'measured', title: 'Values from literature', mark: 'measured', to: ['model'], values: [
        { name: 'C/x', value: 1, units: '', note: '', calibrated_by: [],
          use: 'used in c-alone but replaced in the final model' }] }] } })
    expect(used.find('[data-testid="workflow-origin-measured"]').attributes('title'))
      .toBe('C/x = 1 (used in c-alone but replaced in the final model)')
    const toCal = c.find('[data-testid="workflow-origin-to_calibrate"]')
    expect(toCal.classes()).toContain('tocal')
    expect(toCal.text()).toContain('a step fits them · 1 value')
    expect(toCal.text()).not.toContain('1 calibrated')
    expect(c.find('[data-testid="workflow-origin-unclassified"]').classes()).toContain('unrecorded')
    expect(c.find('[data-testid="workflow-origin-unclassified"]').text()).toContain('not recorded · 1 value')
    // the values are in the model; those to be calibrated go to the step that fits them
    expect(c.find('[data-testid="workflow-edge-origin:measured-model"]').exists()).toBe(true)
    expect(c.find('[data-testid="workflow-edge-origin:to_calibrate-calibration-1"]').exists()).toBe(true)
  })

  it("names the open tab on the step its Run changes; the chip's menu makes a new step or opens settings", async () => {
    const c = mount(WorkflowDiagram, {
      props: { steps, editing: 'calibration-1', runTab: 'Calibration' }, attachTo: document.body })
    const chip = c.find('[data-testid="workflow-tab-chip-calibration-1"]')
    expect(chip.text()).toBe('✎')
    expect(chip.attributes('title'))
      .toBe('Running from the Calibration tab updates this step and reruns what follows it.')
    expect(c.text()).not.toContain('next run')
    expect(c.emitted('key').at(-1)[0]).toContain('tab')
    await chip.trigger('click')
    // the click opens the menu; it does not pick the box
    expect(c.emitted('pick')).toBeUndefined()
    expect(c.find('[data-testid="workflow-menu-new-step-instead"]').text()).toContain('Make a new step instead')
    await c.find('[data-testid="workflow-menu-new-step-instead"]').trigger('click')
    expect(c.emitted('new-step-instead')).toHaveLength(1)
    await c.find('[data-testid="workflow-tab-chip-calibration-1"]').trigger('click')
    await c.find('[data-testid="workflow-menu-open-settings"]').trigger('click')
    expect(c.emitted('select')).toEqual([['calibration-1']])
    c.unmount()
  })

  it("draws a dashed placeholder where the open tab's Run puts a new step", async () => {
    const c = chart({ runTab: 'Sensitivity', nextRunNew: true })
    const box = c.find('[data-testid="workflow-node-__next_run__"]')
    expect(box.classes()).toContain('draft')
    expect(c.find('[data-testid="workflow-next-run-label"]').text()).toBe('+')
    expect(box.text()).toBe('New step')
    expect(c.emitted('key').at(-1)[0]).toContain('next')
    expect(c.find('[data-testid="workflow-port-__next_run__"]').exists()).toBe(false)
    await box.trigger('click')
    expect(c.emitted('choose-step')).toHaveLength(1)
    expect(c.emitted('select-draft')).toBeUndefined()
    expect(c.find('[data-testid="workflow-tab-chip-calibration-1"]').exists()).toBe(false)
  })

  it('marks the step the next run changes and the steps a delete would take', () => {
    const c = chart({ editing: 'calibration-1', doomed: ['calibration-1', 'mcmc-1'] })
    expect(c.find('[data-testid="workflow-node-calibration-1"]').classes()).toContain('editing')
    expect(c.find('[data-testid="workflow-node-mcmc-1"]').classes()).toContain('doomed')
    expect(c.find('[data-testid="workflow-node-sobol-1"]').classes()).not.toContain('doomed')
  })

  it('a surrogate step is drawn as one, with an arrow to the step on its emulator', async () => {
    const c = chart({ steps: [
      { id: 'surrogate-1', kind: 'emulation', settings: { emulator_settings: { models: ['RBF'] } } },
      { id: 'sobol-1', kind: 'sensitivity', emulator_dir: '../../workflows/study/surrogate-1/emulator',
        settings: { sa_options: { method: 'sobol' } } },
    ] })
    expect(c.find('[data-testid="workflow-node-surrogate-1"]').classes()).toContain('surrogate')
    expect(c.find('[data-testid="workflow-node-surrogate-1"] .wf-tag').text()).toContain('RBF')
    expect(c.findAll('.wf-edge.step')).toHaveLength(1)
    await c.find('[data-testid="workflow-edge-surrogate-1-sobol-1"]').trigger('mouseenter')
    expect(c.find('.wf-edge-label').text()).toBe('emulator')
  })

  it('draws "origin not recorded" in red, dotted, in the chart and the key', () => {
    // jsdom computes no styles, so the rule is read from the stylesheet
    const src = fs.readFileSync('src/components/WorkflowDiagram.vue', 'utf8')
    expect(src).toMatch(/\.wf-box\.unrecorded \{ border: 2px dotted var\(--hand\); \}/)
    expect(src).toMatch(/\.wf-box\.unrecorded \.wf-tag \{ color: var\(--hand\); \}/)
    const key = fs.readFileSync('src/components/WorkflowKey.vue', 'utf8')
    expect(key).toMatch(/\.wf-key \.unrecorded::before \{ border: 2px dotted var\(--hand\); \}/)
  })

  it('draws "values to be calibrated" in grey, solid, not in the calibrated blue', () => {
    const src = fs.readFileSync('src/components/WorkflowDiagram.vue', 'utf8')
    expect(src).toMatch(/\.wf-box\.tocal \{ border-color: var\(--inherited\); \}/)
    expect(src).toMatch(/\.wf-box\.tocal \.wf-tag \{ color: var\(--inherited\); \}/)
    const key = fs.readFileSync('src/components/WorkflowKey.vue', 'utf8')
    expect(key).toMatch(/\.wf-key \.tocal::before \{ border-color: var\(--inherited\); \}/)
    expect(key).toContain("['tocal', 'to be calibrated']")
  })

  it('labels every column: inputs, model, each stage by its kinds, target, outputs', () => {
    const c = chart({
      steps: [
        { id: 'fit', settings: {} },
        { id: 'sobol', kind: 'sensitivity', result_from: 'fit' },
        { id: 'refit', start_from: 'fit' },
        { id: 'pics', kind: 'figure', function: 'figures/mine.py:draw', inputs: { fit: { values: 'refit' } } },
      ],
      details: {},
      origins: { boxes: [
        { id: '__set_by_hand__', title: 'Values set by hand', mark: 'set_by_hand', to: ['model'], values: [] },
      ] },
      layout: { positions: {}, drafts: [{ id: 'new-1' }], links: [{ source: 'fit', target: 'new-1', key: 'start_from' }] },
    })
    const head = (col) => c.find(`[data-testid="workflow-col-head-${col}"]`)
    expect(head(0).text()).toBe('Inputs')
    expect(head(1).text()).toBe('Model')
    expect(head(2).text()).toBe('Stage 1 · calibration')
    expect(head(3).text()).toBe('Stage 2 · sensitivity, calibration, new step')
    expect(head(3).attributes('title')).toBe(
      "Runs after the stages to its left. Steps in one stage don't depend on each other. "
      + 'Double-click to rename it.')
    expect(head(4).text()).toBe('Target')
    expect(head(5).text()).toBe('Outputs')
    expect(c.find('[data-testid="workflow-col-head-6"]').exists()).toBe(false)
    for (const col of [0, 1, 2, 4, 5]) expect(head(col).attributes('title')).toBeTruthy()
    // a header sits over its column, and above every box
    const px = (w, k) => parseFloat(w.attributes('style').match(new RegExp(`${k}: ([\\d.-]+)px`))[1])
    expect(px(head(4), 'left')).toBe(px(c.find('[data-testid="workflow-node-target"]'), 'left'))
    for (const w of c.findAll('.wf-box')) expect(px(w, 'top')).toBeGreaterThanOrEqual(24 + 28)
  })

  it('a stage column is renamed by double-clicking its header; Escape keeps the old name', async () => {
    const c = chart()
    const stage = c.findAll('.wf-col-head.nameable')[0]
    const own = stage.text()
    expect(own).toMatch(/^Stage 1/)
    await stage.trigger('dblclick')
    const input = stage.find('input')
    await input.setValue('  Fit the rates ')
    await input.trigger('keydown', { key: 'Enter' })
    expect(c.emitted('name-column')).toEqual([[{ col: 0, name: 'Fit the rates' }]])
    expect(stage.find('input').exists()).toBe(false)

    await c.setProps({ layout: { positions: {}, drafts: [], links: [], columns: { 0: 'Fit the rates' } } })
    const named = c.findAll('.wf-col-head.nameable')[0]
    expect(named.text()).toBe('Fit the rates')
    expect(named.attributes('title')).toContain(own)
    await named.trigger('dblclick')
    await named.find('input').setValue('nope')
    await named.find('input').trigger('keydown', { key: 'Escape' })
    expect(c.emitted('name-column')).toHaveLength(1)
    // an emptied name gives the column its own back
    await named.trigger('dblclick')
    await named.find('input').setValue('')
    await named.find('input').trigger('keydown', { key: 'Enter' })
    expect(c.emitted('name-column')[1]).toEqual([{ col: 0, name: '' }])
  })

  it('counter-scales the column headers against the zoom, capped at 2.5x, truncating in the column', () => {
    // jsdom computes no styles, so the rule is read from the stylesheet
    const src = fs.readFileSync('src/components/WorkflowDiagram.vue', 'utf8')
    const rule = src.match(/\.wf-col-head \{[^}]*\}/)[0]
    expect(rule).toContain('--wf-head-k: max(var(--wf-scale, 1), 0.4);')
    expect(rule).toContain('font-size: calc(0.72rem / var(--wf-head-k));')
    expect(rule).toContain('text-overflow: ellipsis;')
    const c = chart({})
    expect(c.find('[data-testid="workflow-col-head-0"]').attributes('style')).toContain('max-width: 250px')
  })

  it('the model shares its header with the origin boxes in its column', () => {
    const c = chart({ origins: { boxes: [
      { id: '__measured__', title: 'Measured values', mark: 'measured', to: ['calibration-1'], values: [] },
    ] } })
    expect(c.find('[data-testid="workflow-col-head-0"]').text()).toBe('Inputs · Model')
    expect(c.find('[data-testid="workflow-col-head-1"]').text()).toBe('Stage 1 · set, sensitivity')
  })

  describe('folding a stage', () => {
    // two fits; three steps in one stage taking from fit; then d taking from two of them, and e
    const wide = [
      { id: 'fit', settings: {} },
      { id: 'fit2', settings: {} },
      { id: 'a', kind: 'sensitivity', result_from: 'fit' },
      { id: 'b', kind: 'sensitivity', result_from: 'fit' },
      { id: 'c', kind: 'uq', result_from: 'fit' },
      { id: 'd', kind: 'uq', result_from: 'fit', fixed_from: ['a', 'b'] },
      { id: 'e', kind: 'uq', result_from: 'fit2' },
    ]
    const folds = (props = {}) => chart({
      steps: wide,
      details: {},
      results: {},
      states: { fit: 'done', a: 'done', b: 'failed', c: 'stale' },
      layout: { positions: { d: { col: 2, row: 0 }, e: { col: 2, row: 1 } }, drafts: [], links: [] },
      ...props,
    })
    const at = (c, id) => c.find(`[data-testid="${id}"]`)
    beforeEach(() => localStorage.clear())

    it('folds a column into one box with its steps counted, coloured by the worst state', async () => {
      const c = folds()
      // only stage columns fold: not the model's, nor the target's
      expect(at(c, 'workflow-col-fold-0').exists()).toBe(false)
      expect(at(c, 'workflow-col-fold-1').exists()).toBe(true)
      expect(at(c, 'workflow-col-fold-4').exists()).toBe(false)
      await at(c, 'workflow-col-fold-2').trigger('click')
      const box = at(c, 'workflow-col-summary-2')
      expect(box.exists()).toBe(true)
      expect(box.text()).toContain('Stage 2 · 3 steps')
      expect(box.text()).toContain('1 done · 1 failed · 1 stale')
      expect(box.classes()).toContain('worst-failed')
      expect(at(c, 'workflow-col-failed-2').text()).toBe('!')
      expect(box.attributes('title')).toContain('b: failed')
      expect(box.attributes('title')).toContain('a: done')
      for (const id of ['a', 'b', 'c']) expect(at(c, `workflow-node-${id}`).exists()).toBe(false)
      expect(at(c, 'workflow-node-fit').exists()).toBe(true)
      expect(at(c, 'workflow-node-d').exists()).toBe(true)
      expect(box.find('.wf-tag').text()).toBe('folded · click to show them')
      // the same size as a box, centred in the column
      expect(box.attributes('style')).toContain('width: 250px')
      expect(box.attributes('style')).toContain('height: 78px')
    })

    it('a click on the summary box shows the steps again', async () => {
      const c = folds()
      await at(c, 'workflow-col-fold-2').trigger('click')
      await at(c, 'workflow-col-summary-2').trigger('click')
      expect(at(c, 'workflow-col-summary-2').exists()).toBe(false)
      for (const id of ['a', 'b', 'c']) expect(at(c, `workflow-node-${id}`).exists()).toBe(true)
      expect(at(c, 'workflow-edge-a-d').exists()).toBe(true)
    })

    it('arrows to and from folded steps end on the summary box, one per pair of boxes', async () => {
      const c = folds()
      await at(c, 'workflow-col-fold-2').trigger('click')
      // fit -> a, b, c become one arrow; a -> d and b -> d become one
      expect(c.findAll('[data-testid="workflow-edge-fit-fold-2"]')).toHaveLength(1)
      expect(c.findAll('[data-testid="workflow-edge-fold-2-d"]')).toHaveLength(1)
      expect(at(c, 'workflow-edge-fit-a').exists()).toBe(false)
      expect(at(c, 'workflow-edge-a-d').exists()).toBe(false)
      // fit -> d skips the folded column and is drawn as it was
      expect(at(c, 'workflow-edge-fit-d').exists()).toBe(true)
      // a folded arrow stands for several: a click opens nothing
      await at(c, 'workflow-edge-fold-2-d').trigger('click')
      expect(c.emitted('edit-edge')).toBeUndefined()
      expect(c.emitted('edge')).toBeUndefined()
      // two neighbouring folded columns: the arrows between them are one; none inside one
      await at(c, 'workflow-col-fold-1').trigger('click')
      expect(c.findAll('[data-testid="workflow-edge-fold-1-fold-2"]')).toHaveLength(1)
      expect(c.findAll('[data-testid^="workflow-edge-fold-2-fold-2"]')).toHaveLength(0)
    })

    it('Collapse all folds every stage and Expand all shows them again', async () => {
      const c = folds()
      await at(c, 'workflow-fold-all').trigger('click')
      for (const col of [1, 2, 3]) expect(at(c, `workflow-col-summary-${col}`).exists()).toBe(true)
      expect(at(c, 'workflow-col-summary-4').exists()).toBe(false)
      expect(at(c, 'workflow-node-target').exists()).toBe(true)
      await at(c, 'workflow-unfold-all').trigger('click')
      expect(c.findAll('.wf-summary')).toHaveLength(0)
      expect(c.findAll('.wf-node')).toHaveLength(7)
    })

    it('the fold buttons hold their icon in an <i>, not on the button itself', async () => {
      // a pi class on a button whose font is overridden draws the wrong glyph
      const c = folds()
      const btn = at(c, 'workflow-col-fold-2')
      expect(btn.element.tagName).toBe('BUTTON')
      expect(btn.classes().some((k) => k.startsWith('pi'))).toBe(false)
      expect(btn.find('i.pi.pi-chevron-down').exists()).toBe(true)
      await btn.trigger('click')
      expect(at(c, 'workflow-col-fold-2').find('i.pi.pi-chevron-right').exists()).toBe(true)
      for (const b of c.findAll('button.wf-fold')) {
        expect(b.classes().some((k) => k.startsWith('pi'))).toBe(false)
      }
      // the chevron counter-scales with the header text
      const src = fs.readFileSync('src/components/WorkflowDiagram.vue', 'utf8')
      expect(src).toContain('.wf-fold .pi { font-size: calc(0.7rem / var(--wf-head-k, 1)); }')
    })

    it('a column of one box has no chevron, and Collapse all leaves it alone', async () => {
      const c = chart({
        steps: [
          { id: 'fit', settings: {} },
          { id: 'a', kind: 'sensitivity', result_from: 'fit' },
          { id: 'b', kind: 'sensitivity', result_from: 'fit' },
        ],
        details: {}, results: {}, states: {},
      })
      expect(at(c, 'workflow-col-fold-1').exists()).toBe(false)
      expect(at(c, 'workflow-col-fold-2').exists()).toBe(true)
      await at(c, 'workflow-fold-all').trigger('click')
      expect(at(c, 'workflow-col-summary-1').exists()).toBe(false)
      expect(at(c, 'workflow-node-fit').exists()).toBe(true)
      expect(at(c, 'workflow-col-summary-2').exists()).toBe(true)
      // the two links sit above the chart, not in its header row, where they covered the
      // last column's header (and its chevron) and were scaled with the chart
      expect(c.find('.wf-heads [data-testid="workflow-fold-all"]').exists()).toBe(false)
      expect(c.find('.wf-chart [data-testid="workflow-unfold-all"]').exists()).toBe(false)
      // nothing to fold anywhere: no Collapse all either
      const one = chart({ steps: [{ id: 'fit', settings: {} }], details: {}, results: {}, states: {} })
      expect(at(one, 'workflow-fold-all').exists()).toBe(false)
    })

    it('remembers the folds per workflow, by its column in the layout', async () => {
      const first = folds({ storageKey: '/w/one.json' })
      await at(first, 'workflow-col-fold-2').trigger('click')
      first.unmount()
      expect(at(folds({ storageKey: '/w/one.json' }), 'workflow-col-summary-2').exists()).toBe(true)
      expect(at(folds({ storageKey: '/w/two.json' }), 'workflow-col-summary-2').exists()).toBe(false)
      expect(at(folds(), 'workflow-col-summary-2').exists()).toBe(false)
      // unfolded again, the key goes
      const again = folds({ storageKey: '/w/one.json' })
      await at(again, 'workflow-col-summary-2').trigger('click')
      expect(localStorage.getItem('cuflynx-workflow-folds:/w/one.json')).toBeNull()
    })

    it('forgets a fold whose column is emptied', async () => {
      const c = folds({ storageKey: '/w/one.json' })
      await at(c, 'workflow-col-fold-3').trigger('click')
      expect(JSON.parse(localStorage.getItem('cuflynx-workflow-folds:/w/one.json'))).toEqual([2])
      await c.setProps({ steps: wide.filter((s) => !['d', 'e'].includes(s.id)) })
      expect(localStorage.getItem('cuflynx-workflow-folds:/w/one.json')).toBeNull()
    })

    it('unfolds and forgets a fold whose column drops to one box', async () => {
      const c = folds({ storageKey: '/w/one.json' })
      await at(c, 'workflow-col-fold-3').trigger('click')
      expect(at(c, 'workflow-col-summary-3').exists()).toBe(true)
      await c.setProps({ steps: wide.filter((s) => s.id !== 'e') })
      expect(at(c, 'workflow-col-summary-3').exists()).toBe(false)
      expect(at(c, 'workflow-node-d').exists()).toBe(true)
      expect(at(c, 'workflow-col-fold-3').exists()).toBe(false)
      expect(localStorage.getItem('cuflynx-workflow-folds:/w/one.json')).toBeNull()
      // and the fold does not come back if the column fills again
      await c.setProps({ steps: wide })
      expect(at(c, 'workflow-col-summary-3').exists()).toBe(false)
    })
  })

  describe('folding an outputs column', () => {
    // a fit merged into the target; two sweeps on it, then a figure step and an external figure
    const outs = (props = {}) => chart({
      steps: [
        { id: 'fit', settings: {} },
        { id: 'scan', kind: 'sweep', on_target: true },
        { id: 'once', kind: 'simulate', on_target: true },
        { id: 'pics', kind: 'figure', function: 'figures/mine.py:draw', inputs: { s: { values: 'scan' } } },
      ],
      figures: [{ id: 'paper', reads: ['scan/out.csv'], writes: ['paper.png'], command: 'python p.py' }],
      details: {},
      results: {},
      states: { fit: 'done', scan: 'done', once: 'failed' },
      ...props,
    })
    const at = (c, id) => c.find(`[data-testid="${id}"]`)
    beforeEach(() => localStorage.clear())

    it('folds the steps after the target into "Outputs · k steps", counting their states', async () => {
      const c = outs()
      // model 0, fit 1, target 2: none of them folds (one box each)
      for (const col of [0, 1, 2]) expect(at(c, `workflow-col-fold-${col}`).exists()).toBe(false)
      expect(at(c, 'workflow-col-head-3').text()).toBe('Outputs')
      await at(c, 'workflow-col-fold-3').trigger('click')
      const box = at(c, 'workflow-col-summary-3')
      expect(box.text()).toContain('Outputs · 2 steps')
      expect(box.text()).toContain('1 done · 1 failed')
      expect(box.classes()).toContain('worst-failed')
      expect(at(c, 'workflow-node-scan').exists()).toBe(false)
      expect(at(c, 'workflow-node-once').exists()).toBe(false)
      // the arrows from the target end on the summary, one of them
      expect(c.findAll('[data-testid="workflow-edge-target-fold-3"]')).toHaveLength(1)
      expect(at(c, 'workflow-edge-target-scan').exists()).toBe(false)
    })

    it('a column of a figure step and an external figure is "k items"; arrows into it attach to it', async () => {
      const c = outs()
      expect(at(c, 'workflow-figure-paper').exists()).toBe(true)
      await at(c, 'workflow-col-fold-4').trigger('click')
      const box = at(c, 'workflow-col-summary-4')
      expect(box.text()).toContain('Outputs · 2 items')
      expect(box.attributes('title')).toContain('paper: external figures')
      expect(at(c, 'workflow-figure-paper').exists()).toBe(false)
      expect(at(c, 'workflow-node-pics').exists()).toBe(false)
      expect(c.findAll('[data-testid="workflow-edge-scan-fold-4"]')).toHaveLength(1)
      // both outputs columns folded: one arrow between the summaries
      await at(c, 'workflow-col-fold-3').trigger('click')
      expect(c.findAll('[data-testid="workflow-edge-fold-3-fold-4"]')).toHaveLength(1)
    })

    it('a column of external figures only reads "k figures", with no state dot', async () => {
      const c = outs({
        steps: [{ id: 'fit', settings: {} }],
        figures: [{ id: 'f1', from: 'target', writes: [] }, { id: 'f2', from: 'target', writes: [] }],
      })
      await at(c, 'workflow-col-fold-3').trigger('click')
      const box = at(c, 'workflow-col-summary-3')
      expect(box.text()).toContain('Outputs · 2 figures')
      expect(box.find('.wf-dot').exists()).toBe(false)
    })

    it('Collapse all folds the outputs columns too; the target stays', async () => {
      const c = outs()
      await at(c, 'workflow-fold-all').trigger('click')
      expect(at(c, 'workflow-col-summary-3').exists()).toBe(true)
      expect(at(c, 'workflow-col-summary-4').exists()).toBe(true)
      expect(at(c, 'workflow-node-target').exists()).toBe(true)
      await at(c, 'workflow-unfold-all').trigger('click')
      expect(c.findAll('.wf-summary')).toHaveLength(0)
    })

    it('remembers an outputs fold as out:<n>, its place after the target', async () => {
      const first = outs({ storageKey: '/w/out.json' })
      await at(first, 'workflow-col-fold-4').trigger('click')
      expect(JSON.parse(localStorage.getItem('cuflynx-workflow-folds:/w/out.json'))).toEqual(['out:2'])
      first.unmount()
      const again = outs({ storageKey: '/w/out.json' })
      expect(at(again, 'workflow-col-summary-4').exists()).toBe(true)
      expect(at(again, 'workflow-col-summary-3').exists()).toBe(false)
    })
  })
})

// Two calibration pipelines in one workflow that share no step (#405): alpha then beta (beta
// fixing alpha), and gamma then delta (delta fixing gamma), both merged into the target. The
// steps as the backend test test_two_independent_calibration_pipelines_in_one_workflow_run_by_ca
// writes them.
describe('two independent calibration pipelines (#405)', () => {
  const PARAMS = { 'calibration-1': 'alpha', 'calibration-2': 'beta', 'calibration-3': 'gamma', 'calibration-4': 'delta' }
  const pipelineSteps = [
    { id: 'calibration-1' },
    { id: 'calibration-2', fixed_from: ['calibration-1'] },
    { id: 'calibration-3' },
    { id: 'calibration-4', fixed_from: ['calibration-3'] },
  ]
  const mountPipelines = () =>
    mount(WorkflowDiagram, {
      props: {
        steps: pipelineSteps,
        states: Object.fromEntries(pipelineSteps.map((s) => [s.id, 'done'])),
        details: Object.fromEntries(Object.entries(PARAMS).map(([id, p]) =>
          [id, { calibrates: [{ model_name: `Lotka_Volterra_module/${p}` }] }])),
        target: { cellml_model_path: '../inputs/LV.cellml' },
      },
    })
  const arrows = (c) => c.findAll('[data-testid^="workflow-edge-"]')
    .map((e) => e.attributes('data-testid').slice('workflow-edge-'.length)).sort()

  it('shows every step once, with arrows only within each pipeline', () => {
    const c = mountPipelines()
    for (const id of Object.keys(PARAMS)) expect(c.findAll(`[data-testid="workflow-node-${id}"]`)).toHaveLength(1)
    expect(c.findAll('[data-testid="workflow-node-target"]')).toHaveLength(1)
    expect(arrows(c)).toEqual([
      'calibration-1-calibration-2', 'calibration-2-target',
      'calibration-3-calibration-4', 'calibration-4-target',
      'model-calibration-1', 'model-calibration-3',
    ])
  })

  it('gives a step\'s name the header: copy and delete are in its right-click menu, not on the box', () => {
    const node = mountPipelines().find('[data-testid="workflow-node-calibration-3"]')
    expect(node.find('button').exists()).toBe(false)
    expect(node.find('.wf-row1 .wf-id').text()).toBe('calibration-3')
  })

  it('lays each pipeline out in its own row', () => {
    const placed = layoutSteps(pipelineSteps)
    expect(placed['calibration-1'].col).toBe(0)
    expect(placed['calibration-3'].col).toBe(0)
    expect(placed['calibration-2'].col).toBe(1)
    expect(placed['calibration-4'].col).toBe(1)
    expect(placed['calibration-1'].row).toBe(placed['calibration-2'].row)
    expect(placed['calibration-3'].row).toBe(placed['calibration-4'].row)
    expect(placed['calibration-1'].row).not.toBe(placed['calibration-3'].row)
  })
})

describe('WorkflowDiagram: the right-click menu', () => {
  function chart(props = {}) {
    return mount(WorkflowDiagram, {
      props: {
        steps,
        target: { cellml_model_path: '../inputs/LV.cellml' },
        layout: { drafts: [{ id: 'new-1' }] },
        canRun: true,
        canRename: true,
        ...props,
      },
      attachTo: document.body,
    })
  }
  const labels = (c) => c.findAll('[data-testid="workflow-context-menu"] button').map((b) => b.text())

  it('a click only picks the box (outlined, `pick`); Edit settings in the menu selects it', async () => {
    const c = chart()
    const node = c.find('[data-testid="workflow-node-calibration-1"]')
    await node.trigger('click')
    expect(c.emitted('pick')).toEqual([['calibration-1']])
    expect(c.emitted('select')).toBeUndefined()
    expect(node.classes()).toContain('picked')
    await node.trigger('contextmenu')
    await c.find('[data-testid="workflow-menu-edit"]').trigger('click')
    expect(c.emitted('select')).toEqual([['calibration-1']])
    c.unmount()
  })

  it('on a step: its settings, a run of it alone or from it, inspect, copy, rename, delete', async () => {
    const c = chart()
    const node = c.find('[data-testid="workflow-node-calibration-1"]')
    const event = new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 5, clientY: 5 })
    node.element.dispatchEvent(event)
    await c.vm.$nextTick()
    // the browser's own menu is not shown over the chart
    expect(event.defaultPrevented).toBe(true)
    expect(labels(c)).toEqual(['Edit settings', 'Run only this step', 'Run from here', 'Inspect',
      'Copy', 'Rename', 'Delete'])
    const expected = { edit: 'select', 'run-only': 'run-only', 'run-from': 'run-from',
      inspect: 'inspect', copy: 'copy', rename: 'rename', delete: 'delete' }
    for (const [item, name] of Object.entries(expected)) {
      await node.trigger('contextmenu')
      await c.find(`[data-testid="workflow-menu-${item}"]`).trigger('click')
      expect(c.emitted(name)).toEqual([['calibration-1']])
      // a choice closes the menu
      expect(c.find('[data-testid="workflow-context-menu"]').exists()).toBe(false)
    }
    c.unmount()
  })

  it('cannot copy, rename or delete a step while busy', async () => {
    const c = chart({ busy: true })
    await c.find('[data-testid="workflow-node-sobol-1"]').trigger('contextmenu')
    for (const item of ['copy', 'rename', 'delete']) {
      expect(c.find(`[data-testid="workflow-menu-${item}"]`).attributes('disabled')).toBeDefined()
    }
    await c.find('[data-testid="workflow-menu-copy"]').trigger('click')
    expect(c.emitted('copy')).toBeUndefined()
    c.unmount()
  })

  it('cannot run a step while busy or while a run cannot start', async () => {
    for (const props of [{ busy: true }, { canRun: false }]) {
      const c = chart(props)
      await c.find('[data-testid="workflow-node-sobol-1"]').trigger('contextmenu')
      expect(c.find('[data-testid="workflow-menu-run-only"]').attributes('disabled')).toBeDefined()
      expect(c.find('[data-testid="workflow-menu-run-from"]').attributes('disabled')).toBeDefined()
      await c.find('[data-testid="workflow-menu-run-only"]').trigger('click')
      expect(c.emitted('run-only')).toBeUndefined()
      c.unmount()
    }
  })

  it('offers no Rename where steps cannot be renamed', async () => {
    const c = chart({ canRename: false })
    await c.find('[data-testid="workflow-node-sobol-1"]').trigger('contextmenu')
    expect(labels(c)).not.toContain('Rename')
    c.unmount()
  })

  it('on an arrow drawn between steps: Edit… opens its dialog, Remove asks to remove all it passes', async () => {
    const both = [...steps, { id: 'uq-2', kind: 'uq', result_from: 'calibration-1', fixed_from: ['calibration-1'] }]
    const c = chart({ steps: both, layout: { drafts: [{ id: 'new-1' }],
      links: [{ source: 'calibration-1', target: 'new-1', key: 'priors_from' }] } })
    const hit = c.find('[data-testid="workflow-edge-calibration-1-uq-2"]')
    await hit.trigger('contextmenu')
    expect(labels(c)).toEqual(['Edit…', 'Remove'])
    expect(c.find('[data-testid="workflow-menu-remove-arrow"]').classes()).toContain('danger')
    // the arrow right-clicked is lit, as a selected one is
    expect(c.findAll('.wf-edge.lit').length).toBeGreaterThan(0)
    await c.find('[data-testid="workflow-menu-edit-arrow"]').trigger('click')
    expect(c.emitted('edit-edge')).toEqual([
      [{ source: 'calibration-1', target: 'uq-2', key: expect.any(String), pending: false }],
    ])
    await hit.trigger('contextmenu')
    await c.find('[data-testid="workflow-menu-remove-arrow"]').trigger('click')
    // every key along the arrow, for the host to confirm
    const [[removed]] = c.emitted('remove-edge')
    expect(removed.source).toBe('calibration-1')
    expect(removed.target).toBe('uq-2')
    expect([...removed.keys].sort()).toEqual(['fixed_from', 'result_from'])
    // an arrow waiting for a new step is removed the same way
    await c.find('[data-testid="workflow-edge-calibration-1-new-1"]').trigger('contextmenu')
    await c.find('[data-testid="workflow-menu-remove-arrow"]').trigger('click')
    expect(c.emitted('remove-edge')[1]).toEqual([{ source: 'calibration-1', target: 'new-1', keys: ['priors_from'] }])
    c.unmount()
  })

  it('offers no menu on arrows that are not drawn links, and no Remove while busy', async () => {
    const c = chart()
    for (const id of ['model-sliders-1', 'calibration-1-target']) {
      await c.find(`[data-testid="workflow-edge-${id}"]`).trigger('contextmenu')
      expect(c.find('[data-testid="workflow-context-menu"]').exists(), id).toBe(false)
    }
    c.unmount()
    const busy = chart({ busy: true })
    await busy.find('[data-testid="workflow-edge-calibration-1-mcmc-1"]').trigger('contextmenu')
    expect(busy.find('[data-testid="workflow-menu-remove-arrow"]').attributes('disabled')).toBeDefined()
    await busy.find('[data-testid="workflow-menu-remove-arrow"]').trigger('click')
    expect(busy.emitted('remove-edge')).toBeUndefined()
    busy.unmount()
  })

  it('Delete or Backspace removes the selected arrow; a click on a box lets it go', async () => {
    const c = chart()
    const key = (k, target = document.body) => target.dispatchEvent(
      new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true }))
    // nothing selected: nothing happens
    key('Delete')
    expect(c.emitted('remove-edge')).toBeUndefined()
    await c.find('[data-testid="workflow-edge-calibration-1-mcmc-1"]').trigger('click')
    key('Delete')
    key('Backspace')
    expect(c.emitted('remove-edge')).toEqual([
      [{ source: 'calibration-1', target: 'mcmc-1', keys: ['result_from'] }],
      [{ source: 'calibration-1', target: 'mcmc-1', keys: ['result_from'] }],
    ])
    // not while typing
    const input = document.createElement('input')
    document.body.appendChild(input)
    key('Backspace', input)
    input.remove()
    expect(c.emitted('remove-edge')).toHaveLength(2)
    // a step clicked: no arrow is selected
    await c.find('[data-testid="workflow-node-sobol-1"]').trigger('click')
    key('Delete')
    expect(c.emitted('remove-edge')).toHaveLength(2)
    // an arrow that is not a drawn link is never selected
    await c.find('[data-testid="workflow-edge-model-sliders-1"]').trigger('click')
    key('Delete')
    expect(c.emitted('remove-edge')).toHaveLength(2)
    c.unmount()
  })

  it('on a new step: configure it (as a click does) or delete it', async () => {
    const c = chart()
    const node = c.find('[data-testid="workflow-node-new-1"]')
    await node.trigger('contextmenu')
    expect(labels(c)).toEqual(['Configure', 'Delete'])
    await c.find('[data-testid="workflow-menu-configure"]').trigger('click')
    expect(c.emitted('select-draft')).toEqual([['new-1']])
    await node.trigger('contextmenu')
    await c.find('[data-testid="workflow-menu-delete"]').trigger('click')
    expect(c.emitted('delete-draft')).toEqual([['new-1']])
    c.unmount()
  })

  it('on empty space in a column: a new step there, as dropping one there makes', async () => {
    const c = chart()
    const pan = c.find('[data-testid="workflow-pan"]')
    // jsdom has no layout: the chart is at (0, 0); inside step column 1 (calibration-1's)
    const colX = 8 + 2 * (250 + 96) + 100
    await pan.trigger('contextmenu', { clientX: colX, clientY: 5 })
    expect(labels(c)).toEqual(['Add a step to this column'])
    await c.find('[data-testid="workflow-menu-add"]').trigger('click')
    await pan.trigger('drop', { clientX: colX, clientY: 5,
      dataTransfer: { types: ['application/x-cuflynx-new-step'], getData: () => '' } })
    const [[menu], [drop]] = c.emitted('add-draft')
    expect(menu).toMatchObject({ col: 1 })
    expect(menu).toEqual(drop)
    c.unmount()
  })

  it('zoomed out, empty space adds the step to the column under the pointer', async () => {
    const c = chart()
    await c.find('[data-testid="workflow-zoom-out"]').trigger('click')
    // step column 1 (calibration-1's), in screen pixels at this zoom
    const colX = (8 + 2 * (250 + 96) + 100) / 1.2
    await c.find('[data-testid="workflow-pan"]').trigger('contextmenu', { clientX: colX, clientY: 5 })
    await c.find('[data-testid="workflow-menu-add"]').trigger('click')
    expect(c.emitted('add-draft')[0][0]).toMatchObject({ col: 1 })
    c.unmount()
  })

  it('closes on Escape and on a press elsewhere', async () => {
    const c = chart()
    const node = c.find('[data-testid="workflow-node-sobol-1"]')
    await node.trigger('contextmenu')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await c.vm.$nextTick()
    expect(c.find('[data-testid="workflow-context-menu"]').exists()).toBe(false)
    await node.trigger('contextmenu')
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await c.vm.$nextTick()
    expect(c.find('[data-testid="workflow-context-menu"]').exists()).toBe(false)
    expect(c.emitted('select')).toBeUndefined()
    c.unmount()
  })
})
