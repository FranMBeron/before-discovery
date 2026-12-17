import { useState } from 'react'
import { BookOpenText, Circle, Download, LockKeyhole, ShieldCheck } from 'lucide-react'
import { exportReview } from '../shell/bridge'
import { empty, prepare, venues, type Draft, type Venue } from './review'
import Lookup from './SearchPanel'
import './papers.css'

export default function Papers({notebook,active}:{notebook:string,active:boolean}) {
  const [search,setSearch] = useState(false)
  const [id, setId] = useState<Venue>('aas')
  const [draft, setDraft] = useState<Draft>(empty)
  const [reviewed, setReviewed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const venue = venues[id]
  const {error, text} = prepare(id,draft)
  function change(key:keyof Draft, value:string) {
    setDraft({...draft, [key]:value})
    setReviewed(false)
    setMessage('')
  }
  async function download() {
    if (!reviewed || !text || busy) return
    setBusy(true)
    try { setMessage('Exported to ' + await exportReview(text)) }
    catch { setMessage('Could not export. Check local storage and try again.') }
    finally { setBusy(false) }
  }
  return <div className="papers">
    <div className="paper-head"><BookOpenText size={20}/><h2>Papers</h2>
      <span>{search ? <><ShieldCheck size={14}/> Read only</> : <><LockKeyhole size={13}/> Local draft</>}</span></div>
    <div className="paper-modes">
      <button aria-pressed={!search} onClick={()=>setSearch(false)}>Manuscript</button>
      <button aria-pressed={search} onClick={()=>setSearch(true)}>API lookup</button>
    </div>
    {search && active && <Lookup useInvitation={value=>{
      setId('openreview')
      change('destination',value)
      setSearch(false)
    }}/>}
    <div hidden={search}>
    <p>Drafts stay in this session. Export a local copy before closing.</p>
    <fieldset disabled={busy}>
      <div className="paper-fields">
        <label>Destination<select value={id} onChange={e => {setId(e.target.value as Venue); change('destination','')}}>
          {(Object.keys(venues) as Venue[]).map(key => <option key={key} value={key}>{venues[key].name}</option>)}
        </select></label>
        <label>{venue.field}<input value={draft.destination} placeholder={venue.example} maxLength={240}
          onChange={e => change('destination',e.target.value)}/></label>
      </div>
      <div className="paper-guide">
        <strong>{venue.kind}</strong> · {venue.access}
        <input readOnly aria-label="Official instructions or portal" value={venue.portal} onFocus={e=>e.target.select()}/>
        <ul>{venue.checks.map(item => <li key={item}><Circle size={8}/>{item}</li>)}</ul>
      </div>
      <label>Title<input maxLength={300} value={draft.title} onChange={e=>change('title',e.target.value)}/></label>
      {id !== 'openreview'
        ? <label>Authors<input maxLength={2000} value={draft.authors} onChange={e=>change('authors',e.target.value)}/></label>
        : <p>Blind draft · Authors omitted. Check the full text for identifying details.</p>}
      <label>Abstract<textarea rows={3} maxLength={6000} value={draft.abstract} onChange={e=>change('abstract',e.target.value)}/></label>
      <div className="paper-tools"><label htmlFor="manuscript">Manuscript text</label>
        <button disabled={!notebook || !!draft.body} onClick={()=>change('body',notebook)}>Use notebook.md</button></div>
      <textarea id="manuscript" rows={5} maxLength={32768} value={draft.body} onChange={e=>change('body',e.target.value)}/>
      {error ? <p>{error}</p> : <details><summary>Preview JSON worksheet</summary><pre>{text}</pre></details>}
      <label className="paper-confirm"><input type="checkbox" disabled={!text} checked={reviewed}
        onChange={e=>setReviewed(e.target.checked)}/>I checked the draft for sensitive or identifying details.</label>
      <div className="paper-tools"><button className="paper-export" disabled={!reviewed || !text} onClick={download}>
        <Download size={15}/>Export worksheet</button><span>Manual submission only</span></div>
      <output>{message}</output>
    </fieldset>
    </div>
  </div>
}
