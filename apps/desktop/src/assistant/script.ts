import { points, type EventItem, type PointId, type View } from '../model.ts'
import { readout } from '../viewer/field.ts'

export const promptLimit = 800
export const historyLimit = 24
export const views: Record<View, string> = {
  viewer: 'Viewer', graph: 'Graph', files: 'Notebook', agents: 'Agents', compute: 'Compute', papers: 'Papers'
}

type Citation = { point: PointId, view: View, label: string }
type Reply = { body: string, links: Citation[] }
type Phase = 'reading' | 'checking' | 'failed' | 'cancelled' | 'ready'
export type Turn = {
  id: number
  text: string
  point: PointId
  fault: boolean
  retryOf?: number
  phase: Phase
}
export type Action =
  | { type: 'send', text: string, point: PointId, fault?: boolean }
  | { type: 'tick' | 'cancel' | 'retry', id: number }

export function marker(id: PointId) {
  return points.find(point => point.id === id)!
}

export function netFlux(id: PointId) {
  return readout(marker(id)).net.toLocaleString('en-US')
}

export function pending(turn?: Turn) {
  return turn?.phase === 'reading' || turn?.phase === 'checking'
}

export function retryable(turn: Turn) {
  return turn.retryOf === undefined && (turn.phase === 'failed' || turn.phase === 'cancelled')
}

// The most recent attempt owns the timer. A late callback for a previous attempt
// cannot advance its replacement, even if the user retried the same question.
export function transition(history: Turn[], action: Action): Turn[] {
  const last = history.at(-1)
  if (action.type === 'send') {
    const text = action.text.trim()
    if (pending(last) || !text || action.text.length > promptLimit) return history
    const turn: Turn = {
      id: (last?.id ?? 0) + 1, point: action.point, text,
      phase: 'reading', fault: action.fault ?? false
    }
    return [...history, turn].slice(-historyLimit)
  }
  if (!last || last.id !== action.id) return history
  if (action.type === 'retry') {
    if (!retryable(last)) return history
    const retry: Turn = {
      ...last, id: last.id + 1, retryOf: last.id, phase: 'reading', fault: false
    }
    return [...history, retry].slice(-historyLimit)
  }
  if (!pending(last)) return history
  const phase = action.type === 'cancel' ? 'cancelled'
    : last.phase === 'reading' ? 'checking'
    : last.fault ? 'failed' : 'ready'
  return [...history.slice(0, -1), { ...last, phase }]
}

export function replyFor({ point: selected, text }: Turn): Reply {
  const refs = new Set<PointId>()
  for (const [token] of text.matchAll(/\b(?:e\d+|candidate|reference|control)\b/gi)) {
    const found = points.find(p => p.id === token.toUpperCase() || p.label.toLowerCase() === token.toLowerCase())
    if (!found) return {
      body: 'Field 07 only contains E1, E2 and E3. Choose a marker in the viewer.',
      links: [{ point: selected, view: 'viewer', label: 'Open viewer' }]
    }
    refs.add(found.id)
  }
  const [first, second] = refs
  const compare = /\b(compare|comparison|distance|separation|offset)\b/i.test(text)
  const point = compare && !second ? selected : first ?? selected
  const { label, x, y } = marker(point)
  const image: Citation = { point, view: 'viewer', label: point + ' in viewer' }
  const graph: Citation = { point, view: 'graph', label: 'Open evidence graph' }
  if (/\b(budgets?|costs?|usage|agents?|arms?|tokens?|a\/b\/c)\b/i.test(text)) {
    return {
      body: 'A has raw access. B and C share the same tools. Only C has the runtime. The inspector shows simulated limits and leaves missing usage unknown.',
      links: [{ point, view: 'agents', label: 'Inspect A/B/C' }]
    }
  }
  if (/\b(compute|profiles?|vps|tailscale|connection)\b/i.test(text)) {
    return {
      body: 'Compute checks use local fixtures. You can edit profile metadata and simulate checks. No connection is made.',
      links: [{ point, view: 'compute', label: 'Compute Manager' }]
    }
  }
  if (/\b(notes?|files?|save|write)\b/i.test(text)) {
    return {
      body: 'To record this selection, open the notebook and use “Cite ' + point +
        '” in a note. This chat cannot edit your files.',
      links: [{ point, view: 'files', label: 'Open notebook' }, image]
    }
  }
  if (compare) {
    if (refs.size > 2) return {
      body: 'Pick two markers for a distance comparison, for example E1 and E2.',
      links: [image]
    }
    const fallback = point === 'E3' ? 'E1' : 'E3'
    const other = marker(second ?? (first && first !== point ? first : fallback))
    const distance = Math.hypot(other.x - x, other.y - y).toFixed(1)
    return {
      body: point + ' and ' + other.id + ' are ' + distance +
        ' pixels apart. Their synthetic net fluxes at a 5 px radius are ' +
        netFlux(point) + ' and ' + netFlux(other.id) + ' ADU, respectively.',
      links: [image, { ...image, point: other.id, label: other.id + ' in viewer' }]
    }
  }
  if (/\b(flux|adu|measure|measurements?|aperture|background|peak)\b/i.test(text)) {
    const { peak, background } = readout({ x, y })
    return {
      body: point + ' has a synthetic peak of ' + peak + ' ADU. The background averages ' +
        background + ' ADU per pixel in the 8–12 px annulus. The net flux within 5 px is ' +
        netFlux(point) + ' ADU.',
      links: [image, graph]
    }
  }
  if (/\b(trace|graph|provenance|hypothes[ei]s|evidence)\b/i.test(text)) {
    return {
      body: 'Start at ' + point + ' (' + label + ') in the graph. Follow its links to inspect provenance, then match the marker to pixel (' + x + ', ' + y + ') in Field 07.',
      links: [graph, image]
    }
  }
  if (first || /\b(marker|point|explain|selection|coordinates?|inspect|field|where|pixel|viewer)\b/i.test(text)) {
    return {
      body: point + ' marks ' + label + ' at pixel (' + x + ', ' + y +
        ') in Field 07. Use the viewer overlays to inspect its surroundings. This position comes from a generated fixture.',
      links: [image, graph]
    }
  }
  return {
    body: 'I use local scripts for the selected marker. Ask about its coordinates, compare positions, trace evidence or check the arm budgets.',
    links: [image, graph]
  }
}

// Timeline entries contain only controlled labels. Free text stays in this tab.
export function eventFor(turn: Turn): Omit<EventItem, 'id'> {
  const status = {
    reading: turn.retryOf ? 'Retry of #' + turn.retryOf + ' started' : 'Lookup started',
    checking: 'Checking marker',
    failed: 'Simulated lookup failed',
    cancelled: 'Lookup cancelled',
    ready: 'Reply ready'
  }[turn.phase]
  const { point, view } = replyFor(turn).links[0]!
  return {
    text: 'Assistant #' + turn.id + ' · ' + status,
    point, view
  }
}

export function timeline(events: EventItem[], filter: string) {
  const query = filter.trim().toLowerCase()
  return events.filter(event =>
    [event.text, event.view, views[event.view], event.point, marker(event.point).label]
      .some(field => field.toLowerCase().includes(query))
  ).sort((a, b) => b.id - a.id)
}
