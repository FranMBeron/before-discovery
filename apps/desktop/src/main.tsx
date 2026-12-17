import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Aperture, ChevronRight, CircleCheck, Columns3, Crosshair, FileText, FlaskConical,
  HardDrive, MessageSquareText, Network, PanelLeft, PanelRight, Save, Search,
  Server, UsersRound, X,
} from 'lucide-react'
import './shell/shell.css'
import { type EventItem, type View, type PointId, type Snapshot, points } from './model'
import { load, save, smoke } from './shell/bridge'
import { panes, replaceNote, type Workspace } from './shell/state'
import { Palette, Splitter } from './shell/controls'
import { Tree, Editor } from './files'
import { documents, inspectNote } from './files/notes'
import Assistant from './assistant'
import Viewer from './viewer'
import Graph from './graph'
import Agents from './agents'
import Compute from './compute'

const views = [
  { id:'viewer', label:'Field viewer', icon:Aperture },
  { id:'graph', label:'Evidence graph', icon:Network },
  { id:'files', label:'Notebook', icon:FileText },
  { id:'agents', label:'Agents & costs', icon:UsersRound },
  { id:'compute', label:'Compute', icon:Server },
] as const

function Studio({ snapshot, limits, smoke: testing }: Workspace) {
  const [saved, setSaved] = useState(snapshot)
  const [notes, setNotes] = useState(snapshot.notes)
  const [file, choose] = useState(0)
  const [view, setView] = useState<View>('viewer')
  const [point, setPoint] = useState<PointId>('E1')
  const selected = useRef(point)
  const [reveal, setReveal] = useState(0)
  const [events, setEvents] = useState<EventItem[]>([
    { id:1, text:'Generated Field 07', view:'viewer', point:'E1' }
  ])
  const [palette, showPalette] = useState(false)
  const [width, setWidth] = useState(window.innerWidth)
  const [left, setLeft] = useState(213)
  const [right, setRight] = useState(348)
  const [sidebar, showSidebar] = useState(true)
  const [assistant, showAssistant] = useState(window.innerWidth >= 1050)
  const [warning, warn] = useState('')
  const [saving, setSaving] = useState(false)
  const busy = useRef(false)
  const main = useRef<HTMLElement>(null)
  const dirty = notes.map((note, i) => saved.notes[i] !== note)
  const [profileCount, setProfileCount] = useState(0)
  const count = dirty.filter(Boolean).length + profileCount
  const narrow = width < 1050
  const { side, chat } = panes(width, left, right, sidebar && !(assistant && narrow), assistant)
  const active = views.find(v => v.id === view)!

  function record(text: string, ref = selected.current, destination = view) {
    setEvents(prev => [...prev.slice(-99), { id:prev.at(-1)!.id + 1, text, view:destination, point:ref,
      file:destination === 'files' ? file : undefined }])
  }
  function open(next: View) {
    setView(next)
    if (narrow) showAssistant(false)
    if (next === 'viewer' && view !== 'viewer') setReveal(n => n + 1)
    record('Opened ' + views.find(v => v.id === next)!.label, selected.current, next)
    requestAnimationFrame(() => main.current?.focus({ preventScroll:true }))
  }
  function select(id: PointId) {
    selected.current = id
    setReveal(n => n + 1)
    setPoint(id)
    record('Selected ' + points.find(p => p.id === id)!.label, id)
  }
  async function commit(input: Snapshot, message: string, destination: View) {
    if (busy.current) throw new Error('A save is in progress. Try again shortly.')
    busy.current = true
    setSaving(true)
    warn('')
    try {
      const result = await save(input)
      setSaved(result)
      record(message, point, destination)
    } catch (error) {
      warn(String(error))
      throw error
    } finally {
      busy.current = false
      setSaving(false)
    }
  }
  async function saveFile() {
    const error = inspectNote(notes[file]).error
    if (error) { warn(error); throw new Error(error) }
    if (!dirty[file]) return
    await commit({ ...saved, notes: replaceNote(saved.notes, file, notes[file]) },
      'Saved ' + documents[file].name, 'files')
  }
  function toggleLeft() {
    if (narrow) showAssistant(false)
    showSidebar(!side)
  }
  function toggleRight() { showAssistant(!chat) }
  const link = { point, select, open }
  const files = { ...link, file, choose, notes, dirty, save:saveFile,
    edit:(value:string) => setNotes(prev => replaceNote(prev, file, value)) }
  const commands = [
    ...views.map(({id,label,icon}, i) => ({ label, icon, hint:'⌘' + (i+1), run:() => open(id) })),
    ...documents.map(({name}, i) => ({ label:name, icon:FileText, run:() => { choose(i); open('files') } })),
    ...points.map(p => ({ label:p.id + ' · ' + p.label, icon:Crosshair, run:() => { select(p.id); open('viewer') } })),
    { label:'Save note · ' + documents[file].name, icon:Save, hint:'⌘S', run:() => void saveFile().catch(() => {}) },
    { label:'Toggle sidebar', icon:PanelLeft, hint:'⌘B', run:toggleLeft },
    { label:'Toggle assistant', icon:MessageSquareText, hint:'⌘J', run:toggleRight },
    { label:'Reset layout', icon:Columns3, run:() => {
      showSidebar(true); showAssistant(!narrow); setLeft(213); setRight(348)
    } },
  ]
  useEffect(() => {
    if (testing) requestAnimationFrame(() => requestAnimationFrame(() => {
      smoke(snapshot).then(() => { document.title = 'Smoke passed' }, () => { document.title = 'Smoke failed' })
    }))
    const resize = () => setWidth(window.innerWidth)
    window.addEventListener('resize', resize)
    return () => window.removeEventListener('resize', resize)
  }, [testing, snapshot])
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (!(e.metaKey || e.ctrlKey) || e.altKey || e.isComposing || e.shiftKey) return
      const k = e.key.toLowerCase()
      if (k === 'k') showPalette(!palette)
      else if (palette) return
      else if (k === 'b') toggleLeft()
      else if (k === 'j') toggleRight()
      else if (k === 's') {
        if (view === 'files') void saveFile().catch(() => {})
        if (view === 'compute') document.querySelector<HTMLFormElement>('#compute-form')?.requestSubmit()
      }
      else if (/^[1-5]$/.test(k)) open(views[Number(k)-1].id)
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })
  return <div className="studio">
    <header className="topbar">
      <div className="identity">
        <svg viewBox="0 0 32 32" width="28" height="28" fill="none" aria-hidden="true">
          <circle cx="16" cy="16" r="11.5" stroke="currentColor" strokeWidth="1.4"/>
          <path d="M16 5Q16 16 27 16Q16 16 16 27Q16 16 5 16Q16 16 16 5" fill="currentColor"/>
          <circle cx="24.1" cy="7.9" r="3" fill="currentColor"/>
        </svg>
        Before Discovery
      </div>
      <button className="find" onClick={() => showPalette(true)}><Search size={15}/> Search or run command <kbd>⌘ K</kbd></button>
      <div className="tools">
        <span className="simulation"><FlaskConical size={14}/>Simulation</span>
        <button title="Toggle sidebar (⌘B)" aria-label="Toggle sidebar" aria-pressed={!!side} onClick={toggleLeft}><PanelLeft size={17}/></button>
        <button title="Toggle assistant (⌘J)" aria-label="Toggle assistant" aria-pressed={!!chat} onClick={toggleRight}><PanelRight size={17}/></button>
      </div>
    </header>
    <div className="workarea">
      <aside className="sidebar" hidden={!side} style={{width:side}}>
        <div className="side-scroll">
          <div className="eyebrow">Workspace</div>
          <nav aria-label="Workspace">{views.map(({ id, label, icon: Icon },i) =>
            <button key={id} onClick={() => open(id)} aria-current={view === id ? 'page' : undefined}
              title={label + ' (⌘' + (i+1) + ')'}><Icon size={16}/>{label}</button>)}</nav>
          <Tree {...files}/>
        </div>
        <Splitter size={side} max={270} change={setLeft}/>
      </aside>
      <main ref={main} tabIndex={-1} aria-label={active.label}>
        <div className="trail"><span>Field 07</span><ChevronRight size={13}/><strong>{active.label}</strong>
          <span className="focus-ref"><Crosshair size={13}/>{point} · {points.find(p=>p.id===point)!.label}</span>
        </div>
        {warning && <div role="alert" className="warning">{warning}<button aria-label="Dismiss" onClick={() => warn('')}><X size={14}/></button></div>}
        <div className="instrument" hidden={view!=='viewer'}><Viewer {...link} reveal={reveal}/></div>
        <div className="instrument" hidden={view!=='graph'}><Graph {...link}/></div>
        <div className="instrument" hidden={view!=='files'}><Editor {...files}/></div>
        <div className="instrument" hidden={view!=='agents'}><Agents {...link} record={text => record(text, point, 'agents')} limits={limits}/></div>
        <div className="instrument" hidden={view!=='compute'}><Compute {...link} reportDirty={setProfileCount} record={text => record(text, point, 'compute')} profiles={saved.profiles}
          save={profiles => commit({ ...saved, profiles }, 'Saved compute profiles', 'compute')}/></div>
      </main>
      <aside aria-label="Local assistant" hidden={!chat} className="assistant-pane" style={{width:chat}}>
        <Splitter right size={chat} max={Math.min(480,width-side-480)} change={setRight}/>
        <Assistant {...link} choose={choose} record={record} events={events}/>
      </aside>
    </div>
    <footer className="statusbar">
      <HardDrive size={13}/> Local only <i/> Field 07 <i/> Synthetic data
      <span role="status" className={count ? 'changed' : ''}>
        {saving ? 'Saving…' : count ? count + ' unsaved' : <><CircleCheck size={13}/> All changes saved</>}
      </span><i/> Rev {saved.revision}
    </footer>
    {palette && <Palette commands={commands} close={() => showPalette(false)}/>}
  </div>
}

const root = createRoot(document.getElementById('root')!)
function start() {
  load().then(data => root.render(<Studio {...data}/>), () => {
    root.render(<div className="unavailable" role="alert">
      <h1>Workspace unavailable</h1>
      <p>Local data could not be verified. No files were overwritten.</p>
      <button onClick={start}>Retry opening</button>
    </div>)
  })
}
start()
