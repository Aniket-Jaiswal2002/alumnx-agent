import type { Step } from '../api'
import { Badge } from './parts'
import { REASONS, STAGES, count, say, seconds, source, usd } from './words'

/** Each step where it happened within the reply. The empty stretches are our own work: searching, checking and saving. */
export default function Timeline({ steps, ms }: { steps: Step[]; ms: number | null }) {
  const start = (s: Step) => s.start_ms ?? 0
  const total = Math.max(ms ?? 0, 1, ...steps.map((s) => start(s) + (s.type === 'call' ? (s.ms ?? 0) : 0)))
  const at = (t: number) => `${((t / total) * 100).toFixed(1)}%`
  return (
    <>
      <ol className="timeline" aria-label="Timeline">
        {steps.map((s, i) => s.type === 'switch' ? (
          <li key={i} className="switch">
            <div><b>{s.to_model ? `Switched to ${source(s.to_model, s.to_provider)}` : 'No other model left'}</b>
              <small>{source(s.from_model, s.from_provider)}: {say(REASONS, s.reason)}</small></div>
            <span className="track"><i style={{ left: at(start(s)) }} /></span>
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
      </ol>
      <p className="scale" aria-hidden="true"><span>0 s</span><span>{seconds(total / 2)}</span><span>{seconds(total)}</span></p>
    </>
  )
}
