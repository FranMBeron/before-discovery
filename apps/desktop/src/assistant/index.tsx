import { useEffect, useReducer, useRef, useState } from 'react'
import {
  Activity, ArrowUp, ArrowUpRight, ChevronsRight, CircleAlert, Crosshair,
  History, LoaderCircle, MessageSquareText, Orbit, RotateCcw, Search, Square, X,
} from 'lucide-react'
import { points, type EventItem, type Link, type PointId, type View } from '../model.ts'
import {
  eventFor, marker, netFlux, pending, promptLimit, replyFor, retryable,
  timeline, transition, views, type Turn
} from './script.ts'
import './assistant.css'

type Props = Link & {
  choose: (index:number) => void
  events: EventItem[]
  record: (text: string, point?: PointId, view?: View) => void
}
type Jump = (point: PointId, view: View, file?:number) => void

function Timeline({ events, jump }: { events: EventItem[], jump: Jump }) {
  const [query, setQuery] = useState('')
  const matching = timeline(events, query)
  return <>
    <label className="bd-a-search">
      <Search size={14} />
      <input type="search" aria-label="Filter timeline" placeholder="Filter events, views or markers"
        value={query} onChange={event => setQuery(event.target.value)} />
    </label>
    <ol className="bd-a-feed" aria-label="Workspace events, newest first">
      {matching.map(event =>
        <li key={event.id}>
          <button onClick={() => jump(event.point, event.view, event.file)}>
            <span className="bd-a-event-meta">
              <span>#{String(event.id).padStart(3, '0')}</span>
              <span>{views[event.view]} · {event.point}</span>
              <ArrowUpRight size={13} />
            </span>
            {event.text}
          </button>
        </li>
      )}
    </ol>
    {!matching.length && <div className="bd-a-empty" role="status">
      <History size={20} />
      {query ? 'No events match this filter.' : 'Workspace events will appear here.'}
      {query && <button onClick={() => setQuery('')}><X size={13} /> Clear filter</button>}
    </div>}
  </>
}

function Exchange({ turn, jump, retry }: { turn: Turn, jump: Jump, retry?: () => void }) {
  const answer = turn.phase === 'ready' ? replyFor(turn) : null
  return <article className="bd-a-turn">
    <div className="bd-a-meta">You · {turn.point}
      <span>#{turn.id}{turn.retryOf && ' · retry of #' + turn.retryOf}</span>
    </div>
    <p className="bd-a-question" dir="auto">{turn.text}</p>
    {answer && <>
      <div className="bd-a-speaker"><Orbit size={16} /> Assistant</div>
      <p>{answer.body}</p>
      <div className="bd-a-links">
        {answer.links.map(link =>
          <button key={link.label} onClick={() => jump(link.point, link.view)}>
            {link.label}<ArrowUpRight size={13} />
          </button>
        )}
      </div>
    </>}
    {pending(turn) && <div className="bd-a-progress">
      <LoaderCircle size={16} />
      {turn.phase === 'reading' ? 'Reading selection' : 'Checking marker'} · {eventFor(turn).point}
    </div>}
    {turn.phase === 'failed' && <p className="bd-a-error"><CircleAlert size={16} />
      Simulated lookup failed.{retry && ' Retry to restore the local fixture.'}
    </p>}
    {turn.phase === 'cancelled' && <p className="bd-a-muted">Lookup cancelled.</p>}
    {retry && <button className="bd-a-retry" onClick={retry}><RotateCcw size={13} /> Retry</button>}
  </article>
}

export default function Assistant({ point, select, open, record, events, choose }: Props) {
  const [turns, dispatch] = useReducer(transition, [])
  const [draft, setDraft] = useState('')
  const [tab, setTab] = useState<'chat' | 'timeline'>('chat')
  const input = useRef<HTMLTextAreaElement>(null)
  const feed = useRef<HTMLDivElement>(null)
  const recorded = useRef<Turn | undefined>(undefined)
  const last = turns.at(-1)
  const busy = pending(last)
  const chat = tab === 'chat'
  const selected = marker(point)

  useEffect(() => {
    if (!last || recorded.current === last) return
    recorded.current = last
    const event = eventFor(last)
    record(event.text, event.point, event.view)
  }, [last, record])

  useEffect(() => {
    if (!last || !busy) return
    const timer = window.setTimeout(() => dispatch({ type: 'tick', id: last.id }), 1200)
    return () => window.clearTimeout(timer)
  }, [busy, last])

  useEffect(() => {
    if (last && chat && feed.current) feed.current.scrollTop = feed.current.scrollHeight
  }, [last, chat])

  function jump(id: PointId, view: View, file?:number) {
    if (file !== undefined) choose(file)
    select(id)
    open(view)
  }

  function send(text: string, fault = false) {
    if (!text.trim() || busy || text.length > promptLimit) return
    dispatch({ type: 'send', text, point, fault })
    input.current?.focus()
  }

  function submit() {
    if (!draft.trim() || busy) return
    send(draft)
    setDraft('')
  }

  function cancel() {
    if (last && busy) dispatch({ type: 'cancel', id: last.id })
  }

  return <section className="bd-assistant" aria-label="Simulation assistant"
    onKeyDown={event => {
      if (event.key === 'Escape' && busy && !event.nativeEvent.isComposing) {
        event.stopPropagation()
        cancel()
      }
    }}>
    <div className="bd-a-tabs" role="tablist" aria-label="Assistant panels"
      onKeyDown={event => {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
        event.preventDefault()
        const first = event.key === 'Home' || (event.key !== 'End' && !chat)
        setTab(first ? 'chat' : 'timeline')
        event.currentTarget.querySelectorAll('button')[first ? 0 : 1]?.focus()
      }}>
      <button id="bd-a-chat-tab" role="tab" aria-controls="bd-a-chat" aria-selected={chat}
        tabIndex={chat ? 0 : -1} onClick={() => setTab('chat')}>
        <MessageSquareText size={15} /> Assistant
      </button>
      <button id="bd-a-events-tab" role="tab" aria-controls="bd-a-events" aria-selected={!chat}
        tabIndex={chat ? -1 : 0} onClick={() => setTab('timeline')}>
        <Activity size={15} /> Timeline <span>{events.length}</span>
      </button>
    </div>
    <div id="bd-a-chat" role="tabpanel" aria-labelledby="bd-a-chat-tab" hidden={!chat}>
      <div className="bd-a-chat-scroll" role="log" aria-label="Scripted conversation"
        tabIndex={0} ref={feed}>
        <div className="bd-a-speaker">
          <Orbit size={17} /> Assistant <span>Local script</span>
        </div>
        <p>Field 07 has three synthetic markers. Select one to inspect its aperture in the viewer.</p>
        <div className="bd-a-markers" role="group" aria-label="Synthetic aperture measurements">
          <div><span>Marker</span><span>Net flux · ADU</span></div>
          {points.map(target =>
            <button key={target.id} aria-pressed={point === target.id}
              onClick={() => jump(target.id, 'viewer')}>
              <span>{target.id}</span>{target.label}<span>{netFlux(target.id)}</span>
            </button>
          )}
        </div>
        <div className="bd-a-prompts">
          {['Measure ' + selected.id + ' · ' + selected.label,
            point === 'E3' ? 'Compare with candidate' : 'Compare with control',
            'Trace evidence'].map(prompt =>
            <button key={prompt} disabled={busy} onClick={() => send(prompt)}>
              <ChevronsRight size={14} /> {prompt}
            </button>
          )}
        </div>
        {turns.map(turn => <Exchange key={turn.id} turn={turn} jump={jump}
          retry={last === turn && retryable(turn) ? () => {
            dispatch({ type: 'retry', id: turn.id })
            input.current?.focus()
          } : undefined} />)}
      </div>
      <div className="bd-a-compose">
        <div className="bd-a-context">
          <button onClick={() => jump(point, 'viewer')} title="Open selection in viewer">
            <Crosshair size={14} /> {point} · {selected.label}
          </button>
          <button disabled={busy} onClick={() => send('Inspect ' + point + ' with a simulated failure', true)}>
            Test failure
          </button>
        </div>
        <div className="bd-a-box">
          <textarea ref={input} rows={2} maxLength={promptLimit} placeholder="Ask about Field 07…"
            aria-label="Ask local assistant" value={draft} onChange={event => setDraft(event.target.value)}
            onKeyDown={event => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault()
                submit()
              }
            }} />
          <div>
            <span>{busy ? 'Esc to cancel' : draft.length > promptLimit - 80
              ? draft.length + ' / ' + promptLimit : 'Shift + Enter for a new line'}</span>
            {!busy && <button aria-label="Send message" disabled={!draft.trim()} onClick={submit}>
              <ArrowUp size={17} />
            </button>}
          </div>
        </div>
      </div>
    </div>
    <div id="bd-a-events" role="tabpanel" aria-labelledby="bd-a-events-tab" hidden={chat}
      className={busy ? 'bd-a-reserve' : undefined}>
      <Timeline events={events} jump={jump} />
    </div>
    {busy && <button className="bd-a-stop" onClick={cancel}><Square size={12} /> Cancel</button>}
  </section>
}
