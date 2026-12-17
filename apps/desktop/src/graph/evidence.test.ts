import { test } from 'node:test'
import assert from 'node:assert/strict'
import { points, type PointId } from '../model.ts'
import { readout } from '../viewer/field.ts'
import { assess, choose, collect, context, hypotheses, move, relation, threshold, type NodeId } from './evidence.ts'

const [paired, broad] = hypotheses
const evidence = collect()

test('all citations preserve the viewer coordinates, profile and background-subtracted peak', () => {
  assert.equal(evidence.length, points.length)
  for (const point of points) {
    const { peak, background, profile } = readout(point)
    assert.deepEqual(evidence.find(e => e.id === point.id),
      { ...point, peak, background, profile, contrast: peak - background })
  }
})

test('the generated control contradicts the extended excess prediction', () => {
  assert.equal(assess(paired, evidence).status, 'Supported')
  const result = assess(broad, evidence)
  assert.equal(result.status, 'Contradicted')
  assert.deepEqual(result.sources.map(e => [e.id, relation(e.contrast)]),
    [['E2', 'supports'], ['E3', 'contradicts']])
  const changed = evidence.map(e => ({ ...e, peak: e.background + threshold + 1, contrast: threshold + 1 }))
  assert.equal(assess(broad, changed).status, 'Supported')
})

test('edited contrast and invalid ADU counts cannot change a prediction', () => {
  for (const altered of [{ contrast: threshold + 1 }, { peak: -1, background: 0, contrast: -1 },
    { background: 2.5, peak: 204, contrast: 201.5 }]) {
    const stale = evidence.map(e => e.id === 'E3' ? { ...e, ...altered } : e)
    assert.throws(() => assess(broad, stale), /Inconsistent aperture reading E3/)
  }
})

test('strict threshold and malformed apertures never produce false support', () => {
  assert.equal(relation(threshold), 'contradicts')
  assert.equal(relation(threshold + 1), 'supports')
  for (const value of [NaN, Infinity, -Infinity]) assert.throws(() => relation(value), RangeError)
  assert.throws(() => assess(paired, evidence.slice(1)), /E1/)
  assert.throws(() => assess(broad, evidence.concat(evidence)), /E2/)
})

test('a viewer change, hypothesis click or evidence click always selects a valid path', () => {
  const nodes = [...points, ...hypotheses]
  for (const { id } of points) {
    for (const prior of hypotheses) {
      const current = context(id, prior)
      assert.ok(current.sources.some(s => s === id))
      for (const node of nodes) {
        const next = choose(node.id, id, current)
        assert.ok(next.hypothesis.sources.some(s => s === next.point))
        assert.ok(next.point === node.id || next.hypothesis.id === node.id)
      }
    }
  }
  assert.deepEqual(choose('H2', 'E1', paired), {point: 'E3', hypothesis: broad})
  assert.deepEqual(choose('H1', 'E2', broad), {point: 'E2', hypothesis: paired})
  assert.throws(() => choose('E4' as NodeId, 'E1', paired), RangeError)
})

test('arrow navigation follows citations horizontally and respects column boundaries', () => {
  const next = (node: NodeId, key: string, point: PointId = 'E1') => move(node, key, point, paired)
  assert.equal(next('E1', 'ArrowUp'), undefined)
  assert.equal(next('E1', 'ArrowDown'), 'E2')
  assert.equal(next('E3', 'ArrowRight'), 'H2')
  assert.equal(next('H2', 'ArrowLeft'), 'E3')
  assert.equal(next('H2', 'ArrowLeft', 'E2'), 'E2')
  assert.equal(next('H2', 'ArrowUp'), 'H1')
  assert.equal(next('H2', 'ArrowDown'), undefined)
  assert.equal(next('E1', 'Tab'), undefined)
})
