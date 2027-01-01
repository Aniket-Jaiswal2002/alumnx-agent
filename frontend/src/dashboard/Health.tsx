import { getBudget, getEvals, getSummary, type Budget, type Mood, type Problem } from '../api'
import { Bars, Columns, Loaded, useLoad } from './parts'
import Satisfaction from './Satisfaction'
import { CATEGORIES, MOODS, REASONS, STAGES, count, dayName, fillDays, say, seconds, shortDay, source, usd, when } from './words'

const PROBLEMS: { key: Problem; label: string; help: string }[] = [
  { key: 'blocked', label: 'Blocked answers', help: 'The quote failed the source check, so the user got a refusal instead' },
  { key: 'fallbacks', label: 'Fallbacks', help: 'Messages where another model had to take over' },
  { key: 'timeouts', label: 'Timeouts', help: 'Messages where a model took too long' },
  { key: 'busy', label: 'Busy replies', help: 'No model could answer, so the user got a knowledge base extract or “ask again”' },
]

const moods = (m: Mood) => (['happy', 'neutral', 'not_happy'] as const).map((k) => ({ name: MOODS[k], value: m[k] }))
const ENOUGH = 5 // fewer ratings than this say too little for a percentage
const size = (m: Mood) => m.happy + m.neutral + m.not_happy
const TESTS = [{ kind: 'kb', name: 'Dev set' }, { kind: 'kb_held_out', name: 'Held-out set' }, { kind: 'jobs', name: 'Job matching' }]

function KeyBudget({ budget: b }: { budget: Budget }) {
  const used = Math.min(100, Math.round((b.spent_usd / b.budget_usd) * 100))
  return (
    <section className="card budget" aria-labelledby="budget">
      <h2 id="budget">Alumnx key budget</h2>
      <p><strong>{usd(b.left_usd)}</strong> left of {usd(b.budget_usd)} this month</p>
      <div className="meter" role="meter" aria-label="Budget used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={used} aria-valuetext={`${used}% used`}>
        <span className={b.stopped ? 'full' : ''} style={{ width: `${used}%` }} /><i style={{ left: `${(b.stop_at_usd / b.budget_usd) * 100}%` }} />
      </div>
      <p className="note">
        {b.stopped ? 'Stopped: Groq answers until the budget resets on the 1st.' : `${used}% used. Stops at ${usd(b.stop_at_usd)}, so it never runs out in the middle of a chat.`}
        {' '}From {b.source}{b.checked_at && `, ${when(b.checked_at)} IST`}.
      </p>
      <h3>Where it went this month</h3>
      <ul className="spent">
        <li><span>App usage<small>Every chat, resume and AI-evaluated chat on this app</small></span><b>{usd(b.app_usd)}</b></li>
        <li><span>Eval runs and trials<small>{b.tests_usd === null ? 'Not known: the usage page did not answer'
          : `Run outside the app. ${b.eval_runs} recorded eval runs cost ${usd(b.eval_runs_usd)}${b.tests_usd > b.eval_runs_usd + 0.00005 ? ', the rest is trial runs' : ''}`}</small></span><b>{usd(b.tests_usd)}</b></li>
        <li className="sum"><span>Used this month</span><b>{usd(b.spent_usd)}</b></li>
      </ul>
    </section>
  )
}

type Props = { days: number; onProblem: (p: Problem) => void; onAccuracy: () => void; onSignedOut: () => void }

export default function Health({ days, onProblem, onAccuracy, onSignedOut }: Props) {
  const summary = useLoad(() => getSummary(days), `summary-${days}`, onSignedOut, (s) => s.scoring)
  const evals = useLoad(getEvals, 'evals', onSignedOut)
  const budget = useLoad(getBudget, 'budget', onSignedOut)
  return (
    <Loaded state={summary}>
      {({ totals: t, days: byDay, stages, reasons, ...s }) => {
        const rated = size(s.human_feedback)
        return <>
          <section className="tiles kpis" aria-label="Totals">
            <div className="tile"><span>Questions today</span><strong>{count(s.today.messages)}</strong><small>{count(t.messages)} in this period, in {count(t.conversations)} chats</small></div>
            <div className="tile"><span>Average reply time</span><strong>{seconds(t.avg_ms)}</strong><small>from question to reply</small></div>
            <div className="tile"><span>App cost</span><strong>{usd(t.cost_usd)}</strong><small>{usd(t.messages ? t.cost_usd / t.messages : 0)} a question, all keys, in this period. Eval runs are in the budget card</small></div>
            <div className="tile human"><span>Satisfaction</span>{rated < ENOUGH ? <strong className="small">Not enough ratings yet ({rated})</strong>
              : <><strong>{Math.round((s.human_feedback.happy / rated) * 100)}%</strong><small>{s.human_feedback.happy} of {rated} ratings from people were happy</small></>}</div>
          </section>
          <button className="card accuracy" onClick={onAccuracy}>
            <b>Accuracy tests</b>
            {TESTS.map(({ kind, name }) => {
              const run = evals.data?.runs.find((r) => r.kind === kind)
              return run && <span key={kind}>{name} <strong>{run.passed} of {run.total}</strong></span>
            })}
            <span className="more">See every run</span>
          </button>
          <section className="tiles" aria-label="Problems">
            {PROBLEMS.map((p) => (
              <button key={p.key} className="tile" disabled={!t[p.key]} onClick={() => onProblem(p.key)}>
                <span>{p.label}</span><strong>{count(t[p.key])}</strong><small>{p.help}{t[p.key] ? ' ›' : ''}</small>
              </button>
            ))}
          </section>
          <div className="pair">
            <section className="card human" aria-labelledby="human">
              <h2 id="human">Human provided</h2>
              <p className="note">What people pressed under a reply.</p>
              {rated > 0 ? <Bars rows={moods(s.human_feedback)} unit="ratings" shares={rated >= ENOUGH} /> : <p>Nobody has rated a reply in this period.</p>}
            </section>
            <section className="card ai" aria-labelledby="ai">
              <h2 id="ai">AI evaluated</h2>
              <p className="note">A model’s guess for whole chats where nobody pressed a button. Never added to the ratings.</p>
              {size(s.ai_sentiment) > 0 ? <Bars rows={moods(s.ai_sentiment)} unit="chats" /> : <p>No chats judged in this period.</p>}
              <p className="note">{s.scoring ? 'The AI is judging recent chats…' : `Judging cost ${usd(s.scoring_cost_usd)}, not in the totals above.`}</p>
            </section>
          </div>
          <section className="card" aria-labelledby="mood-days">
            <h2 id="mood-days">Satisfaction per day</h2>
            <Satisfaction data={s.satisfaction_days} days={days} />
          </section>
          <div className="pair">
          <section className="card" aria-labelledby="categories">
            <h2 id="categories">Question categories</h2>
            {s.categories.length === 0 ? <p className="note">No questions in this period yet.</p>
              : <Bars rows={s.categories.map((c) => ({ name: say(CATEGORIES, c.category), value: c.count }))} unit="questions" />}
          </section>
          <section className="card">
            <h2>Cost per day</h2>
            <Columns name="Cost per day" data={fillDays(byDay, days, (day) => ({ day, messages: 0, cost_usd: 0 })).map((d) => ({
              key: d.day, value: d.cost_usd, cap: d.cost_usd ? `$${d.cost_usd.toFixed(3)}` : '', label: shortDay(d.day),
              tip: `${dayName(d.day)}: ${usd(d.cost_usd)} for ${d.messages} ${d.messages === 1 ? 'question' : 'questions'}`,
            }))} />
          </section>
          </div>
          {budget.data && <KeyBudget budget={budget.data} />}
          <section className="card">
            <h2>Where time, tokens and cost go</h2>
            {stages.length === 0 ? <p className="note">No messages in this period yet.</p> : (
              <div className="scroll"><table>
                <thead><tr><th>Stage</th><th>Model</th><th>Calls</th><th>Failed</th><th>Avg time</th><th>Tokens</th><th>Est. cost</th></tr></thead>
                <tbody>{stages.map((s) => (
                  <tr key={s.stage + s.provider + s.model}>
                    <td>{say(STAGES, s.stage)}</td><td>{source(s.model, s.provider)}</td><td>{count(s.calls)}</td><td>{count(s.failed)}</td>
                    <td>{s.avg_ms ? seconds(s.avg_ms) : '–'}</td><td>{count(s.tokens)}</td><td>{usd(s.cost_usd)}</td>
                  </tr>
                ))}</tbody>
              </table></div>
            )}
          </section>
          <div>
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
      }}
    </Loaded>
  )
}
