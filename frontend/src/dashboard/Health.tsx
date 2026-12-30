import { getEvals, getSummary, type Problem } from '../api'
import { Columns, Loaded, useLoad } from './parts'
import { REASONS, STAGES, count, model, say, seconds, usd } from './words'

const PROBLEMS: { key: Problem; label: string; help: string }[] = [
  { key: 'blocked', label: 'Blocked answers', help: 'The quote failed the source check, so the user got a refusal instead' },
  { key: 'fallbacks', label: 'Fallbacks', help: 'Messages where another model had to take over' },
  { key: 'timeouts', label: 'Timeouts', help: 'Messages where a model took too long' },
  { key: 'busy', label: 'Busy replies', help: 'No model could answer, so the user got a knowledge base extract or “ask again”' },
]
type Props = { days: number; onProblem: (p: Problem) => void; onAccuracy: () => void; onSignedOut: () => void }

export default function Health({ days, onProblem, onAccuracy, onSignedOut }: Props) {
  const summary = useLoad(() => getSummary(days), `summary-${days}`, onSignedOut)
  const evals = useLoad(getEvals, 'evals', onSignedOut)
  const latest = evals.data?.runs.find((r) => r.kind === 'kb')
  const heldOut = evals.data?.runs.find((r) => r.kind === 'kb_held_out')
  return (
    <Loaded state={summary}>
      {({ totals: t, days: byDay, stages, reasons }) => (
        <>
          <section className="tiles" aria-label="Totals">
            <div className="tile"><span>Estimated cost</span><strong>{usd(t.cost_usd)}</strong><small>{usd(t.messages ? t.cost_usd / t.messages : 0)} a message</small></div>
            <div className="tile"><span>Average reply time</span><strong>{seconds(t.avg_ms)}</strong><small>from question to reply</small></div>
            <div className="tile"><span>Messages answered</span><strong>{count(t.messages)}</strong><small>in {count(t.conversations)} conversations</small></div>
            <button className="tile" onClick={onAccuracy}>
              <span>Latest accuracy test</span><strong>{latest ? `${latest.passed} of ${latest.total}` : '–'}</strong><small>Dev set.{heldOut && ` Held-out set: ${heldOut.passed} of ${heldOut.total}`} ›</small>
            </button>
          </section>
          <section className="tiles" aria-label="Problems">
            {PROBLEMS.map((p) => (
              <button key={p.key} className="tile" disabled={!t[p.key]} onClick={() => onProblem(p.key)}>
                <span>{p.label}</span><strong>{count(t[p.key])}</strong><small>{p.help}{t[p.key] ? ' ›' : ''}</small>
              </button>
            ))}
          </section>
          <section className="card">
            <h2>Where time, tokens and cost go</h2>
            {stages.length === 0 ? <p className="note">No messages in this period yet.</p> : (
              <div className="scroll"><table>
                <thead><tr><th>Stage</th><th>Model</th><th>Calls</th><th>Failed</th><th>Avg time</th><th>Tokens</th><th>Est. cost</th></tr></thead>
                <tbody>{stages.map((s) => (
                  <tr key={s.stage + s.model}>
                    <td>{say(STAGES, s.stage)}</td><td>{model(s.model)}</td><td>{count(s.calls)}</td><td>{count(s.failed)}</td>
                    <td>{s.avg_ms ? seconds(s.avg_ms) : '–'}</td><td>{count(s.tokens)}</td><td>{usd(s.cost_usd)}</td>
                  </tr>
                ))}</tbody>
              </table></div>
            )}
          </section>
          <div className="pair">
            <section className="card">
              <h2>Messages per day</h2>
              {byDay.length === 0 ? <p className="note">Nothing yet.</p> : (
                <Columns name="Messages per day" data={byDay.map((d) => ({
                  key: d.day, value: d.messages, label: `${+d.day.slice(8)}/${+d.day.slice(5, 7)}`,
                  tip: `${d.day}: ${d.messages} messages, ${usd(d.cost_usd)}`,
                }))} />
              )}
            </section>
            <section className="card">
              <h2>Why models were switched</h2>
              {reasons.length === 0 ? <p className="note">No switches in this period.</p> : (
                <ul className="plain">{reasons.map((r) => (
                  <li key={r.reason}><b>{r.count}</b> {r.count === 1 ? 'message' : 'messages'}: {say(REASONS, r.reason)}</li>
                ))}</ul>
              )}
            </section>
          </div>
        </>
      )}
    </Loaded>
  )
}
