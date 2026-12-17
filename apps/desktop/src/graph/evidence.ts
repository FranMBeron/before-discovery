import { points, type PointId } from '../model.ts'
import { readout } from '../viewer/field.ts'

// The two hypotheses are scripted predictions for the generated field only.
// Both require every cited aperture to exceed this contrast.
export const threshold = 200
export const hypotheses = [
  { id: 'H1', title: 'Paired peaks', prediction: 'The candidate and reference both exceed the threshold.', sources: ['E1', 'E2'] },
  { id: 'H2', title: 'Broad excess', prediction: 'The excess seen at the reference extends to the control.', sources: ['E2', 'E3'] },
] as const satisfies ReadonlyArray<{id: string, title: string, prediction: string, sources: PointId[]}>

export type Hypothesis = typeof hypotheses[number]
export type NodeId = PointId | Hypothesis['id']
export type Relation = 'supports' | 'contradicts'

export function collect() {
  return points.map(point => {
    const { peak, background, profile } = readout(point)
    return { ...point, peak, background, profile, contrast: peak - background }
  })
}
export type Evidence = ReturnType<typeof collect>[number]

export function relation(contrast: number): Relation {
  if (!Number.isFinite(contrast)) throw new RangeError('Missing aperture contrast')
  return contrast > threshold ? 'supports' : 'contradicts'
}

export function assess(hypothesis: Hypothesis, evidence: Evidence[]) {
  const sources = hypothesis.sources.map(id => {
    const matching = evidence.filter(entry => entry.id === id)
    if (matching.length !== 1) throw new RangeError('Missing or ambiguous source ' + id)
    const source = matching[0]!
    if (![source.peak, source.background].every(n => Number.isSafeInteger(n) && n >= 0)
        || source.peak - source.background !== source.contrast) {
      throw new RangeError('Inconsistent aperture reading ' + id)
    }
    return source
  })
  const outcomes = sources.map(entry => relation(entry.contrast))
  return { sources, status: outcomes.includes('contradicts') ? 'Contradicted' : 'Supported' }
}

// The shell owns the selected aperture. Only the shared E2 can have two
// contexts. Recompute when the viewer or timeline changes the selection.
export function context(point: PointId, preferred: Hypothesis) {
  if (preferred.sources.some(id => id === point)) return preferred
  return hypotheses.find(h => h.sources.some(id => id === point))!
}

export function choose(node: NodeId, point: PointId, current: Hypothesis) {
  const aperture = points.find(entry => entry.id === node)
  if (aperture) return { point: aperture.id, hypothesis: context(aperture.id, current) }
  const hypothesis = hypotheses.find(h => h.id === node)
  if (!hypothesis) throw new RangeError('Unknown graph node')
  // Preserve a connected selection, otherwise show the unshared endpoint.
  const next = hypothesis.sources.find(id => id === point)
    ?? hypothesis.sources.find(id => !current.sources.some(other => other === id))
  if (!next) throw new RangeError('Unreachable graph endpoint')
  return { point: next, hypothesis }
}

export function move(node: NodeId, key: string, point: PointId, current: Hypothesis) {
  const isEvidence = points.some(p => p.id === node)
  if (key === 'ArrowLeft' && !isEvidence) return choose(node, point, current).point
  if (key === 'ArrowRight' && isEvidence) return choose(node, point, current).hypothesis.id
  const column: NodeId[] = isEvidence ? points.map(p => p.id) : hypotheses.map(h => h.id)
  const index = column.indexOf(node)
  if (key === 'ArrowDown') return column[index + 1]
  if (key === 'ArrowUp') return column[index - 1]
  return undefined
}
