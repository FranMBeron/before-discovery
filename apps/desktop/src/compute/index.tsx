import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import {
  ArrowUpRight, Check, Cpu, Layers3, MemoryStick, Monitor,
  Network, Play, RotateCcw, Save, Scan, Server, ShieldCheck, TriangleAlert,
} from 'lucide-react'
import type { Link, Profile } from '../model'
import {
  checkCapacity, draftOf, parseDraft, profilesValid, replaceProfile, workloads,
  type Draft, type Kind, type Workload,
} from './profiles'
import './compute.css'

type Props = Link & {
  active: Kind, setActive:(kind:Kind)=>void,
  reportDirty:(count:number)=>void, record:(message:string)=>void,
  profiles:Profile[], save:(profiles:Profile[])=>Promise<void>
}
const slots = {
  local: { title: 'Local', icon: Monitor },
  vps: { title: 'VPS', icon: Server },
  tailscale: { title: 'Tailscale', icon: Network },
} as const

export default function Compute(props: Props) {
  if (!profilesValid(props.profiles)) {
    return <p className="compute-invalid" role="alert">Invalid compute profiles. Editing is blocked.</p>
  }
  return <Manager {...props} />
}

function Manager({ profiles, save, open, reportDirty, record, active, setActive }: Props) {
  const [drafts, setDrafts] = useState<Partial<Record<Kind, Draft>>>({})
  const [status, setStatus] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle')
  const [task, setTask] = useState<Workload>('stack')
  const [checked, setChecked] = useState(false)
  const result = useRef<HTMLDivElement>(null)
  const prefix = useId()
  const saved = profiles.find(row => row.kind === active)!
  const draft = drafts[active] ?? draftOf(saved)
  const { profile, errors } = parseDraft(active, draft)
  const saving = status === 'saving'
  const dirty = Boolean(drafts[active])
  useEffect(() => {
    reportDirty(Object.values(drafts).filter(Boolean).length)
  }, [drafts, reportDirty])

  useEffect(() => {
    setChecked(false)
    setStatus('idle')
  }, [active])

  function check() {
    if (!checked && profile) {
      const fits = checkCapacity(profile, task).fits
      record(slots[active].title + ' · ' + workloads[task].name + (fits ? ' fits' : ' exceeds capacity'))
    }
    setChecked(!checked)
  }

  useEffect(() => {
    if (checked) result.current?.scrollIntoView({ block: 'nearest' })
  }, [checked])

  function edit(next: Draft) {
    const original = draftOf(saved)
    const changed = next.cores !== original.cores || next.memory !== original.memory || next.label !== original.label
    setDrafts({ ...drafts, [active]: changed ? next : undefined })
    setStatus('idle')
    setChecked(false)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (saving || !profile || !dirty) return
    setStatus('saving')
    try {
      await save(replaceProfile(profiles, profile))
      setDrafts({ ...drafts, [active]: undefined })
      setStatus('saved')
    } catch {
      setStatus('error')
    }
  }

  function field(name: keyof Draft, title: string, hint?: string) {
    const issue = errors?.[name]
    const id = prefix + name
    return <label className="compute-field">
      <span>{title}{hint && <small>{hint}</small>}</span>
      <input
        value={draft[name]} onChange={event => edit({ ...draft, [name]: event.currentTarget.value })}
        autoComplete="off" spellCheck={false} inputMode={name === 'label' ? 'text' : 'numeric'}
        aria-label={title} aria-invalid={Boolean(issue)} aria-describedby={issue ? id : undefined}
      />
      {issue && <small className="compute-error" id={id}>{issue}</small>}
    </label>
  }

  return <section className="compute" aria-label="Compute manager">
    <div className="compute-inner">
      <header className="compute-header">
        <h2>Compute manager</h2>
        <span><ShieldCheck size={15} /> Offline simulation</span>
      </header>
      <p>Only profile metadata is saved. Checks use invented workloads and never contact a host.</p>
      <div className="compute-list" role="group" aria-label="Saved profiles">
        <div className="compute-row compute-legend" aria-hidden="true">
          <span>Profile</span><span>Saved label</span><span>Cores</span><span>Memory</span>
        </div>
        {profiles.map(row => {
          const { title, icon: Icon } = slots[row.kind]
          return <button
            className="compute-row" key={row.kind} type="button" aria-pressed={active === row.kind}
            disabled={saving}
            onClick={() => {
              if (row.kind === active) return
              setActive(row.kind)
            }}
          >
            <span><Icon size={16} />{title}</span>
            <span><span title={row.label}>{row.label}</span>
              {drafts[row.kind] && <i title="Unsaved changes" role="img" aria-label="Unsaved changes" />}
            </span>
            <span>{row.cores}<span className="compute-sr"> cores</span></span>
            <span>{row.memory} GiB</span>
          </button>
        })}
      </div>

      <div className="compute-details">
        <form id="compute-form" onSubmit={submit} aria-label="Profile editor">
          <fieldset disabled={saving}>
            <legend>{slots[active].title} profile {dirty && <small>Unsaved</small>}</legend>
            {field('label', 'Display label')}
            <p>Use an invented name. Leave out addresses and secrets.</p>
            <div className="compute-numbers">
              {field('cores', 'CPU cores', '1–64')}
              {field('memory', 'Memory (GiB)', '1–256')}
            </div>
            <div className="compute-actions">
              <button type="submit" disabled={!dirty || !profile} className="compute-primary">
                <Save size={14} />{saving ? 'Saving…' : 'Save profile'}
              </button>
              <button type="button" disabled={!dirty} onClick={() => edit(draftOf(saved))}>
                <RotateCcw size={14} />Revert
              </button>
            </div>
          </fieldset>
          <div role="status" className="compute-feedback">
            {status === 'saved' && <><Check size={14} />Profile saved locally</>}
            {status === 'error' && <span className="compute-error">Save unconfirmed. Your draft is still here. Check the workspace before retrying.</span>}
          </div>
        </form>

        <section className="compute-check" aria-label="Capacity check">
          <h3>Capacity check</h3>
          <div className="compute-tasks" role="group" aria-label="Synthetic workload">
            {(['preview', 'stack'] as const).map(name => {
              const { name: title, cores, memory } = workloads[name]
              const Icon = name === 'stack' ? Layers3 : Scan
              return <button type="button" key={name} aria-pressed={name === task}
                onClick={() => { setTask(name); setChecked(false) }}>
                <span><Icon size={14} />{title}</span>
                <small>{cores} cores · {memory} GiB</small>
              </button>
            })}
          </div>
          <p>{profile
            ? 'Compare ' + (dirty ? 'draft' : 'saved') + ' limits with this workload.'
            : 'Fix the profile to simulate a check.'}</p>
          <div className="compute-actions">
            <button type="button" disabled={!profile} onClick={check}>
              {checked ? <RotateCcw size={14} /> : <Play size={14} />}
              {checked ? 'Clear result' : 'Simulate check'}
            </button>
            <button type="button" className="compute-link" onClick={() => open('viewer')}>
              Open viewer<ArrowUpRight size={14} />
            </button>
          </div>
          <div role="status" aria-atomic="true" ref={result}>
            {checked && profile && <Capacity profile={profile} task={task} />}
          </div>
        </section>
      </div>
    </div>
  </section>
}

function Capacity({ profile, task }: { profile: Profile, task: Workload }) {
  const result = checkCapacity(profile, task)
  const Icon = result.fits ? Check : TriangleAlert
  return <div className="compute-result" data-fits={result.fits}>
    <strong><Icon size={15} />{result.fits ? 'Fits simulated limits' : 'Insufficient capacity'}</strong>
    {(['cores', 'memory'] as const).map(resource => {
      const available = profile[resource]
      const required = workloads[task][resource]
      const delta = result[resource]
      const Resource = resource === 'cores' ? Cpu : MemoryStick
      return <div key={resource} className="compute-meter" data-short={delta < 0}>
        <span><Resource size={15} />{available} / {required} {resource === 'cores' ? 'cores' : 'GiB'}</span>
        <progress aria-hidden="true" max={required} value={Math.min(required, available)} />
        <span>{delta === 0 ? 'Exact' : Math.abs(delta) + (delta < 0 ? ' short' : ' spare')}</span>
      </div>
    })}
  </div>
}
