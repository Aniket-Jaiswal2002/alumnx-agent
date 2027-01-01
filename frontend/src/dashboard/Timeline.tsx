import type { ReactNode } from 'react'
import type { Step } from '../api'
import { Badge } from './parts'
import { REASONS, STAGES, WORK, count, say, seconds, source, usd } from './words'

/** Every part of the reply where it happened: model calls, our own work, and the short gaps between them. Together they make up the total. */
export default function Timeline({ steps, ms, details = {} }: { steps: Step[]; ms: number | null; details?: Record<string, ReactNode> }) {
  const start = (s: Step) => s.start_ms ?? 0
  const took = (s: Step) => (s.type === 'switch' ? 0 : (s.ms ?? 0))
  const total = Math.max(ms ?? 0, 1, ...steps.map((s) => (s.type === 'work' && s.parts ? 0 : start(s) + took(s))))
  const at = (t: number) => `${((t / total) * 100).toFixed(1)}%`
  const sum = steps.reduce((all, s) => all + took(s), 0)
  const cost = steps.reduce((all, s) => all + (s.type === 'call' ? s.cost_usd : 0), 0)
  return (
    <div className="steps">
      <p className="key" aria-hidden="true"><span><i />Model call</span><span><i className="work" />Our own work</span><span><i className="between" />Between steps</span></p>
      <ol className="timeline" aria-label="Timeline">
        {steps.map((s, i) => s.type === 'switch' ? (
          <li key={i} className="switch">
            <div><b>{s.to_model ? `Switched to ${source(s.to_model, s.to_provider)}` : 'No other model left'}</b>
              <small>{source(s.from_model, s.from_provider)}: {say(REASONS, s.reason)}</small></div>
            <span className="track"><i style={{ left: at(start(s)) }} /></span>
          </li>
        ) : s.type === 'work' ? (
          <li key={i} className={s.ok ? (s.parts ? 'between' : 'work') : 'failed-step'}>
            <div><b>{say(STAGES, s.stage)}</b>{!s.ok && <Badge tone="bad">Failed</Badge>}
              <small>{s.about ? 'Older message: worked out from the gap between two model calls' : say(WORK, s.stage)}</small></div>
            <span className="track">{(s.parts ?? [[start(s), s.ms]]).map(([from, long]) => <i key={from} style={{ left: at(from), width: at(long) }} />)}</span>
            <span className="took">{seconds(s.ms)}</span><span className="cost">–</span>
            {details[s.stage] && <div className="detail">{details[s.stage]}</div>}
          </li>
        ) : (
          <li key={i} className={s.status === 'ok' ? '' : 'failed-step'}>
            <div><b>{say(STAGES, s.stage)}</b>{s.status !== 'ok' && <Badge tone="bad">{s.error === 'timeout' ? 'Timed out' : 'Failed'}</Badge>}
              <small>{source(s.model, s.provider)}</small>
              <small>{count(s.input_tokens)} tokens in{s.cached_tokens > 0 && ` (${count(s.cached_tokens)} cached)`}, {count(s.output_tokens)} out</small></div>
            <span className="track"><i style={{ left: at(start(s)), width: at(s.ms ?? 0) }} /></span>
            <span className="took">{seconds(s.ms)}</span><span className="cost">{usd(s.cost_usd)}</span>
          </li>
        ))}
        <li className="sum">
          <b>All steps</b>
          <span className="scale" aria-hidden="true"><span>0 s</span><span>{seconds(total / 2)}</span><span>{seconds(total)}</span></span>
          <span className="took">{seconds(sum)}</span><span className="cost">{usd(cost)}</span>
        </li>
      </ol>
    </div>
  )
}
