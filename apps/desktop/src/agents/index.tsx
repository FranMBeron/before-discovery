import { useState } from 'react'
import {
  ArrowUpRight, Check, CircleAlert, Cpu, Gauge, Minus, ReceiptText, RotateCcw,
} from 'lucide-react'
import type { Limits, Link } from '../model.ts'
import {
  arms, budgetRows, capabilities, fixtures, hold, observe,
  type Arm, type Observation,
} from './observer.ts'
import './agents.css'

const reports = { A: observe(fixtures.A), B: observe(fixtures.B), C: observe(fixtures.C) }
const format = new Intl.NumberFormat('en-US').format
const two = (n: number) => String(n).padStart(2, '0')

function ArmMatrix({ selected, choose }: { selected: Arm, choose: (arm: Arm) => void }) {
  return <div className="ag-matrix" role="group" aria-label="Inspect a simulated arm">
    <div className="ag-grid ag-columns" aria-hidden="true">
      <span>Agent</span><span>Raw + code</span><span>Stack</span>
      <span>Runtime</span><span>Tokens</span><span>Cost</span>
    </div>
    {arms.map(arm => {
      const { name, stack, runtime } = capabilities[arm]
      const { totalCost, totalTokens, pending } = reports[arm]
      const totals = pending ? 'Unknown tokens and cost' : totalTokens + ' tokens, ' + totalCost + ' units'
      return <button type="button" key={arm} className="ag-grid ag-row" aria-pressed={arm === selected}
        aria-label={`Arm ${arm}, ${name}. Raw and code. ${stack ?? 'No stack'}. ${runtime ? 'Runtime' : 'No runtime'}. ${totals}`}
        onClick={() => choose(arm)}>
        <span className="ag-name"><b>{arm}</b>{name}</span>
        {[true, !!stack, runtime].map((enabled, index) =>
          <span key={index}>{enabled ? <Check size={15} /> : <Minus size={13} />}</span>)}
        <span className="ag-figure">{totalTokens === null ? <em>Unknown</em> : format(totalTokens)}</span>
        <span className="ag-figure">{totalCost === null ? <em>Unknown</em> : totalCost}</span>
      </button>
    })}
  </div>
}

function Budget({ limits, report }: { limits: Limits, report: Observation }) {
  return <section className="ag-budget">
    <h3><Gauge size={15} />Budget<span>Observed / limit</span></h3>
    {budgetRows(report.observed, limits).map(({ key, label, percent, value, cap, unit, over }) =>
      <div className="ag-meter" key={key} data-over={over}>
        <span>{label}</span>
        <svg width="100%" height="5" viewBox="0 0 100 5" preserveAspectRatio="none" aria-hidden="true">
          <rect width="100" height="5" fill="var(--line)" />
          {percent !== null && <rect width={percent} height="5" fill="currentColor" />}
        </svg>
        <span className="ag-figure">{format(value)} <span>/ {format(cap)}{unit}</span></span>
      </div>)}
    <p>All arms use the same ceilings. Cost is in simulated units.</p>
  </section>
}

function Attempts({ report }: { report: Observation }) {
  const { attempts } = report
  const [selected, setSelected] = useState(attempts.length - 1)
  const { usage, number, retryOf } = attempts[selected]!
  return <section className="ag-attempts">
    <h3><ReceiptText size={15} />Attempts<span>Tokens per attempt</span></h3>
    <div className="ag-chart" role="group" aria-label="Inspect a provider attempt">
      {attempts.map((attempt, index) => {
        const { usage, retryOf, number } = attempt
        const state = usage === null ? 'Missing receipt' : usage.transient ? 'Transient failure'
          : retryOf ? 'Retry of ' + retryOf : 'Recorded'
        const label = `Attempt ${two(number)} · ${state} · ${usage?.tokens ?? 'unknown'} tokens`
        return <button key={number} type="button" aria-pressed={selected === index}
          aria-label={label} title={label} onClick={() => setSelected(index)}>
          {usage ? <svg viewBox="0 0 100 576" width="100%" height="36" preserveAspectRatio="none" aria-hidden="true">
            <rect y={hold.tokens - usage.tokens} width="100" height={usage.tokens}
              fill={usage.transient ? 'var(--amber)' : 'currentColor'} />
          </svg> : <em>?</em>}
          {two(number)}
        </button>
      })}
    </div>
    <div className="ag-detail" aria-live="polite">
      <strong>#{two(number)}
        {usage === null ? ' Missing receipt' : usage.transient ? <em>Transient failure</em>
          : retryOf ? <><RotateCcw size={13} />Retry of #{two(retryOf)}</> : ' Recorded'}
        {usage && <span>{usage.cost} units</span>}
      </strong>
      {usage ? <>
        <dl>
          <dt>Input</dt><dd>{usage.input}</dd>
          <dt>Output</dt><dd>{usage.output}</dd>
          <dt>Cached</dt><dd>{usage.cached}</dd>
          <dt>Reasoning</dt><dd>{usage.reasoning}</dd>
        </dl>
        <p>{usage.tokens} tokens · Cached and reasoning counts are included.</p>
      </> : <p>Token and cost totals are unknown. Earlier charges remain in the observed budget.</p>}
    </div>
  </section>
}

export default function Agents({ limits, open, point, record }: Link & { limits: Limits, record:(message:string)=>void }) {
  const [arm, setArm] = useState<Arm>('C')
  const { stack, runtime } = capabilities[arm]
  const report = reports[arm]
  return <section className="ag-inspector" aria-label="Agent inspector">
    <div className="ag-content">
      <header>
        <h2>Agents <span>Simulation</span></h2>
        <span><Cpu size={14} />Protocol target · GPT-6.3 Astra</span>
      </header>
      <ArmMatrix selected={arm} choose={next => {
          setArm(next)
          record('Inspected arm ' + next + (reports[next].pending ? ' · usage unknown' : ''))
        }} />
      <div className="ag-summary">
        <div>
          <strong>Arm {arm}</strong>
          <span>{stack ?? 'Raw input + local code'}{runtime && ' + memory, planning and resume'}</span>
        </div>
        <button type="button" onClick={() => open(runtime ? 'graph' : 'viewer')}>
          {runtime ? 'Evidence graph' : 'Field viewer'} · {point}<ArrowUpRight size={14} />
        </button>
      </div>
      {report.pending && <div className="ag-alert" role="status">
        <CircleAlert size={15} />Usage unknown. {hold.tokens} tokens and {hold.cost} units held. Dispatch paused.
      </div>}
      <div className="ag-split">
        <Budget limits={limits} report={report} />
        <Attempts key={arm} report={report} />
      </div>
    </div>
  </section>
}
