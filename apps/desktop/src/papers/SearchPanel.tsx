import { useRef, useState } from 'react'
import { Search, ShieldCheck } from 'lucide-react'
import { lookup } from '../shell/bridge'
import { checkKey, queryFor, routes, type Mode, type Page } from './lookup'

export default function Lookup({useInvitation}:{useInvitation:(id:string)=>void}) {
  const [mode,setMode] = useState<Mode>('arxiv')
  const [key,setKey] = useState('')
  const [consent,setConsent] = useState(false)
  const [busy,setBusy] = useState(false)
  const [page,setPage] = useState<Page>()
  const [error,setError] = useState('')
  const token = useRef<HTMLInputElement>(null)
  const open = mode==='invitation' || mode==='forum'
  const service = open ? 'OpenReview' : 'arXiv'
  const valid = checkKey(mode,key)

  function reset(next:Mode) {
    if (token.current) token.current.value=''
    setMode(next)
    setKey('')
    setConsent(false)
    setPage(undefined)
    setError('')
  }
  async function search() {
    if (!valid || busy || !consent) return
    setBusy(true)
    setPage(undefined)
    setConsent(false)
    setError('')
    const secret = token.current?.value || ''
    if (token.current) token.current.value=''
    try {
      const query = queryFor(mode,key,secret)
      const result = await lookup(query)
      setPage(result)
    } catch (e) {
      setError(typeof e === 'string' ? e : 'Check the lookup details and access token.')
    } finally { setBusy(false) }
  }
  return <div className="paper-lookup">
    <p>Lookups use live services. Your draft and notebook stay on this device.</p>
    <fieldset disabled={busy}>
      <div className="paper-switch" role="group" aria-label="Service">
        <button aria-pressed={!open} onClick={()=>reset('arxiv')}>arXiv</button>
        <button aria-pressed={open} onClick={()=>reset('invitation')}>OpenReview</button>
      </div>
      <div className="paper-fields">
        <label>Look up by<select value={mode} onChange={e=>reset(e.target.value as Mode)}>
          {(Object.keys(routes) as Mode[]).filter(m=>open ? m==='invitation'||m==='forum' : m==='arxiv'||m==='title')
            .map(m=><option key={m} value={m}>{routes[m].label}</option>)}
        </select></label>
        <label>{routes[mode].label}<input value={key} autoComplete="off" spellCheck={false}
          placeholder={routes[mode].hint} maxLength={routes[mode].limit}
          onChange={e=>{setKey(e.target.value);setPage(undefined);setConsent(false);setError('')}}/></label>
      </div>
      {key && !valid && <p role="alert">Check the format. {routes[mode].hint}.</p>}
      {open && <label>OpenReview access token<input type="password" autoComplete="off" ref={token}
        spellCheck={false} maxLength={8199} onChange={()=>setConsent(false)} placeholder="One request only · never enter your password"/></label>}
      <div className="paper-guide">
        <strong><ShieldCheck size={15}/> {open?'api2.openreview.net':'export.arxiv.org'}</strong>
        <p>{open?'The token is cleared on lookup or when leaving this view. Visible fields depend on your permissions.'
          :'One connection per app. Wait three seconds between requests across all your devices.'}</p>
        <label className="paper-confirm"><input type="checkbox" checked={consent} disabled={!valid}
          onChange={e=>setConsent(e.target.checked)}/>Send only this {open?'ID and token':mode==='title'?'title phrase':'ID'} to {service} once.</label>
      </div>
      <div className="paper-tools">
        <button className="paper-export" disabled={!consent || !valid} onClick={search}>
          <Search size={15}/>{busy?'Looking up…':'Look up on '+service}</button>
        <button onClick={()=>reset(mode)}>Clear</button>
      </div>
    </fieldset>
    {error && <p role="alert">{error}</p>}
    {page && <section aria-label="Lookup results">
      <p role="status">{page.items.length ? page.items.length+' visible · '+service : 'No visible records.'}
        {page.more?' · Partial results':''}</p>
      {page.items.map((item,i)=><article key={i}>
        <small>{item.id}</small>
        <h3>{item.title}</h3>
        <p>{item.detail}{item.due_ms ? ' · '+new Date(item.due_ms).toUTCString() : ''}</p>
        <div>{item.summary}</div>
        {mode==='invitation' && <button onClick={()=>useInvitation(item.id)}>Use invitation in draft</button>}
      </article>)}
    </section>}
  </div>
}
