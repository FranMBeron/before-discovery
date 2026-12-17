import test from 'node:test'
import assert from 'node:assert/strict'
import { points } from '../model.ts'
import { sample, readout, renderPixels, width, height } from './field.ts'
import { fitted, maxZoom, viewport } from './viewport.ts'

test('the graph and viewer use the same invented detector pixels', () => {
  assert.deepEqual(points.map(p => readout(p).peak), [1260, 2308, 31])
  for (const point of points) {
    const { profile, background, peak } = readout(point)
    assert.equal(profile.length, 25)
    assert.equal(profile[12], sample(point))
    assert.ok(point.id === 'E3' ? peak - background < 100 : peak - background > 200)
  }
})

test('net flux subtracts the unrounded mean over the full annulus', () => {
  const p = points[0]
  const inner = [], outer = []
  for (let x = p.x - 12; x <= p.x + 12; x++) {
    for (let y = p.y - 12; y <= p.y + 12; y++) {
      const r = Math.hypot(x - p.x, y - p.y)
      if (r <= 5) inner.push(sample({ x, y })!)
      if (r >= 8 && r <= 12) outer.push(sample({ x, y })!)
    }
  }
  assert.equal(inner.length, 81)
  const sky = outer.reduce((a, b) => a + b) / outer.length
  const measured = readout(p)
  assert.equal(measured.net, Math.round(inner.reduce((sum, n) => sum + n - sky, 0)))
  assert.equal(measured.background, Math.round(sky))
})

test('sampling rejects fractional, missing and out-of-bounds pixels without wrapping rows', () => {
  for (const [x, y] of [[-1, 1], [width, 1], [1, height], [1, -1], [NaN, 0], [0.5, 1], [0, Infinity]]) {
    assert.equal(sample({ x, y }), null)
    assert.throws(() => readout({ x, y }), RangeError)
  }
  assert.equal(typeof sample({ x: 0, y: 0 }), 'number')
  assert.equal(typeof sample({ x: width - 1, y: height - 1 }), 'number')
  assert.throws(() => readout({ x: width - 12, y: 100 }), RangeError)
  assert.throws(() => readout({ x: 60, y: 11 }), RangeError)
  assert.doesNotThrow(() => readout({ x: 12, y: 12 }))
})

test('display controls affect raster colors and preserve detector readouts', () => {
  const before = points.map(readout)
  const composite = renderPixels('Composite', 0)
  const mono = renderPixels('Mono', 0)
  const bright = renderPixels('Mono', 1)
  const thermal = renderPixels('Thermal', 0)
  assert.equal(composite.length, 4 * width * height)
  assert.notDeepEqual(composite, mono)
  assert.notDeepEqual(thermal, mono)
  assert.notDeepEqual(thermal, composite)
  assert.notDeepEqual(bright, mono)
  for (let i = 0; i < mono.length; i += 4) {
    assert.equal(mono[i], mono[i + 1])
    assert.equal(mono[i + 1], mono[i + 2])
    assert.ok(bright[i] >= mono[i])
    assert.equal(composite[i + 3], 255)
  }
  assert.deepEqual(points.map(readout), before)
  assert.deepEqual(renderPixels('Composite', 0), composite)
})

test('fit never distorts pixels and never reads the padded margins', () => {
  for (const size of [{ width: 640, height: 640 }, { width: 900, height: 400 }]) {
    const view = viewport(size, fitted)
    assert.equal(view.scale, 1)
    assert.equal(view.pixelAt({ x: 0, y: 0 }), null)
    assert.equal(view.pixelAt({ x: view.left + width, y: view.top }), null)
    for (const p of points) assert.deepEqual(view.pixelAt(view.project(p)), { x: p.x, y: p.y })
  }
})

test('cursor-anchored zoom round trips across noninteger scales', () => {
  const size = { width: 777, height: 533 }
  const view = viewport(size, fitted)
  const anchor = view.project(points[1])
  const enlarged = viewport(size, view.zoomAt(1.8, anchor))
  const restored = viewport(size, enlarged.zoomAt(1 / 1.8, anchor))
  assert.deepEqual(view.pixelAt(anchor), enlarged.pixelAt(anchor))
  assert.deepEqual(restored.center, fitted.center)
  assert.equal(restored.scale, view.scale)
})

test('zoom and pan clamp on both axes and recalculate the bounds after resize', () => {
  const size = { width, height }
  const view = viewport(size, { zoom: 40, center: { x: -500, y: 900 } })
  assert.equal(view.zoom, maxZoom)
  assert.equal(view.left, 0)
  assert.equal(view.top + view.scale * height, size.height)
  assert.equal(view.zoomAt(0.001).zoom, 1)
  const wide = viewport({ width: 1600, height: 400 }, { zoom: 2, center: view.center })
  assert.equal(wide.center.x, width / 2)
  assert.equal(wide.center.y, 3 * height / 4)
})
