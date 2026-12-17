import { useMemo, useState, type KeyboardEvent } from 'react'
import { Check, Crosshair, GitFork, Scan, X } from 'lucide-react'
import type { Link, PointId } from '../model.ts'
import { assess, choose, collect, context, hypotheses, move, relation, threshold,
  type Evidence, type Hypothesis, type NodeId } from './evidence.ts'
import './graph.css'

function Trace({ entry }: { entry: Evidence }) {
  const cutoff = threshold + entry.background
  const max = Math.max(entry.peak, cutoff, ...entry.profile)
  const y = (value: number) => 56 - 52 * value / max
  const profile = entry.profile.map((value, i) => (i * 10) + ',' + y(value)).join(' ')
  return <figure className="bdg-trace">
    <figcaption>Row profile <span title="Threshold including the local background">Cutoff {cutoff} ADU</span></figcaption>
    <svg viewBox="0 0 240 60" preserveAspectRatio="none" role="img"
      aria-label={`25 pixels at y = ${entry.y}, dashed threshold at ${cutoff} ADU`}>
      <line x1="120" y1="0" x2="120" y2="60" stroke="var(--line)" />
      <line x1="0" y1={y(cutoff)} x2="240" y2={y(cutoff)} stroke="var(--amber)" strokeDasharray="4 4" />
      <polyline points={profile} fill="none" stroke="var(--accent)" strokeWidth="1.75" vectorEffect="non-scaling-stroke" />
    </svg>
    <div><span>{entry.x - 12}</span><span>x {entry.x}</span><span>{entry.x + 12}</span></div>
  </figure>
}

function Verdict({ entry }: { entry: Evidence }) {
  return relation(entry.contrast) === 'supports'
    ? <Check aria-hidden size={14} /> : <X aria-hidden size={14} />
}

type Citation = { entry: Evidence, hypothesis: Hypothesis, active: boolean, inspect: () => void }

// Keep connectors in a separate, flexible column. The endpoints are the
// centers of equal-height grid rows, independent of the surrounding panes.
function Connector({ citation, from, to }: { citation: Citation, from: number, to: number }) {
  const { entry, hypothesis, active, inspect } = citation
  const outcome = relation(entry.contrast)
  const label = `${entry.id} ${outcome} ${hypothesis.id}`
  return <div className="bdg-link" data-outcome={outcome} data-active={active}>
    <svg aria-hidden viewBox="0 0 100 100" preserveAspectRatio="none">
      <path d={`M0 ${from} C44 ${from} 56 ${to} 100 ${to}`} fill="none" stroke="currentColor"
        strokeDasharray={outcome === 'contradicts' ? '5 4' : undefined} vectorEffect="non-scaling-stroke" />
    </svg>
    <button type="button" style={{ top: (from + to) / 2 + '%' }} onClick={inspect}
      title={label} aria-label={label} aria-pressed={active}><Verdict entry={entry} /></button>
  </div>
}

function Inspector({ entry, hypothesis, sources, inspect }: {
  entry: Evidence, hypothesis: Hypothesis, sources: Evidence[], inspect: (id: PointId) => void
}) {
  return <section aria-label="Path inspector" className="bdg-inspector">
    <header>
      <strong>Inspector</strong>
      <span aria-live="polite" aria-atomic="true" data-outcome={relation(entry.contrast)}>
        {entry.id} {relation(entry.contrast)} {hypothesis.id}
      </span>
    </header>
    <div className="bdg-origin">
      <h3><Crosshair size={15} aria-hidden />{entry.label}<code>{entry.id}</code></h3>
      <p>Frame 07 · x {entry.x} · y {entry.y} px</p>
      <Trace entry={entry} />
      <dl>
        <dt>Peak · 5 px radius</dt><dd>{entry.peak} ADU</dd>
        <dt>Mean · 8–12 px ring</dt><dd>{entry.background} ADU</dd>
        <dt>Contrast</dt><dd>{entry.contrast} ADU</dd>
      </dl>
    </div>
    <div className="bdg-prediction">
      <h3>{hypothesis.title}<code>{hypothesis.id}</code></h3>
      <p>{hypothesis.prediction}</p>
      <p>Peak − mean &gt; {threshold} ADU at both points.</p>
      {sources.map(source => <button key={source.id} type="button" onClick={() => inspect(source.id)}
        aria-pressed={entry.id === source.id} data-outcome={relation(source.contrast)}>
        <Verdict entry={source} />{source.id} · {source.label}<code>{source.contrast} ADU</code>
      </button>)}
    </div>
  </section>
}

export default function Graph({ point, select, open }: Link) {
  const evidence = useMemo(collect, [])
  const scale = Math.max(...evidence.map(e => e.peak), 1)
  const [preferred, setPreferred] = useState<Hypothesis>(hypotheses[0])
  const current = context(point, preferred)
  const selected = evidence.find(e => e.id === point)!
  const predictions = hypotheses.map(h => ({ hypothesis: h, ...assess(h, evidence) }))
  const active = predictions.find(p => p.hypothesis.id === current.id)!
  function inspect(next: PointId, hypothesis: Hypothesis) {
    setPreferred(hypothesis)
    if (next !== point) select(next)
  }
  function activate(node: NodeId) {
    const next = choose(node, point, current)
    inspect(next.point, next.hypothesis)
  }
  function navigate(event: KeyboardEvent<HTMLDivElement>) {
    if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
    const node = (event.target as HTMLElement).dataset.node as NodeId | undefined
    if (!node) return
    const target = move(node, event.key, point, current)
    if (target) {
      event.preventDefault()
      activate(target)
      event.currentTarget.querySelector<HTMLButtonElement>(`[data-node="${target}"]`)?.focus()
    }
  }

  return <section aria-label="Evidence graph" className="bdg">
    <header className="bdg-heading">
      <GitFork aria-hidden size={16} /><strong>Aperture contrast</strong>
      <span>Arm C · Simulation</span>
      <button type="button" onClick={() => open('viewer')}><Scan aria-hidden size={15} />Open in viewer</button>
    </header>
    <div className="bdg-workspace">
      <div className="bdg-map">
        <div className="bdg-headings"><span>Evidence · {evidence.length}</span><span>Hypotheses · {predictions.length}</span></div>
        <div className="bdg-diagram" onKeyDown={navigate} role="group" aria-label="Use arrow keys to follow connections">
          <div className="bdg-column">
            {evidence.map(e => <button key={e.id} type="button" className="bdg-node" data-node={e.id}
              aria-pressed={point === e.id} onClick={() => activate(e.id)}>
              <span><code>{e.id}</code>{e.label}</span>
              <span>Δ {e.contrast} ADU
                <svg aria-hidden viewBox="0 0 48 20">
                  <polyline fill="none" stroke="currentColor" strokeWidth="1.5"
                    points={e.profile.map((value, i) => `${i * 2},${18 - 16 * value / scale}`).join(' ')} />
                </svg>
              </span>
            </button>)}
          </div>
          <div className="bdg-links">
            {predictions.flatMap(({ hypothesis, sources }, i) => sources.map(entry =>
              <Connector key={entry.id + hypothesis.id}
                from={100 * (evidence.indexOf(entry) + 0.5) / evidence.length}
                to={100 * (i + 0.5) / predictions.length}
                citation={{entry, hypothesis, active: point === entry.id && current.id === hypothesis.id,
                  inspect: () => inspect(entry.id, hypothesis)}} />
            ))}
          </div>
          <div className="bdg-column">
            {predictions.map(({ hypothesis: h, status }) => <button key={h.id} type="button" data-node={h.id}
              className="bdg-node" aria-pressed={current.id === h.id} onClick={() => activate(h.id)}>
              <span><code>{h.id}</code>{h.title}</span>
              <span data-outcome={status === 'Supported' ? 'supports' : 'contradicts'}>{status}</span>
            </button>)}
          </div>
        </div>
        <div className="bdg-legend">
          <span><Check size={14} aria-hidden />Supports</span>
          <span><X size={14} aria-hidden />Contradicts</span>
        </div>
      </div>
      <Inspector entry={selected} hypothesis={current} sources={active.sources}
        inspect={id => inspect(id, current)} />
    </div>
  </section>
}
