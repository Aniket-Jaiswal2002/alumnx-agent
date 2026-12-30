import { getEvals, type EvalRun } from '../api'
import { Badge, Columns, Loaded, useLoad } from './parts'
import { CHECKS, OUTCOMES, model, say, seconds, usd, when } from './words'

const NAMES: Record<string, string> = { kb: 'Knowledge base test', jobs: 'Job match test' }

function Kind({ runs }: { runs: EvalRun[] }) {
  const [latest] = runs
  const failed = latest.results?.filter((r) => r.outcome !== 'passed') ?? []
  return (
    <>
      <section className="tiles" aria-label={NAMES[latest.kind] ?? latest.kind}>
        <div className="tile"><span>{NAMES[latest.kind] ?? latest.kind}</span><strong>{latest.passed} of {latest.total}</strong><small>{when(latest.at)} IST</small></div>
        <div className="tile"><span>Unsupported answers</span><strong>{latest.unsupported ?? '–'}</strong><small>claims the knowledge base doesn’t back</small></div>
        <div className="tile"><span>Typical reply time</span><strong>{seconds(latest.median_ms)}</strong><small>{latest.asked_again ? `${latest.asked_again} asked again after the model was busy` : 'every question answered first time'}</small></div>
        <div className="tile"><span>Model tested</span><strong className="small">{model(latest.model)}</strong><small>no fallback, {usd(latest.cost_usd)} for the run</small></div>
      </section>
      <section className="card">
        <h2>{failed.length ? `Failed questions (${failed.length})` : 'No failed questions'}</h2>
        {failed.map((r) => (
          <article className="failure" key={r.id}>
            <h3>{r.question}</h3>
            <p><Badge tone="bad">{say(OUTCOMES, r.outcome)}</Badge> {r.problem}</p>
            {r.check?.result === 'blocked' && <p>Blocked because {say(CHECKS, r.check.reason)}. The draft was: “{r.check.draft}”</p>}
            {r.check?.result !== 'blocked' && <p>It said: “{r.answer}”</p>}
          </article>
        ))}
      </section>
      <section className="card">
        <h2>Score history</h2>
        <p className="note">Every run on record, oldest first, out of {latest.total}. A new version is deployed only if its test scored at least 28 with no unsupported answers.</p>
        <Columns name="Score of each run" max={latest.total} data={[...runs].reverse().map((r) => ({
          key: r.id, value: r.passed, label: when(r.at).replace(',', ''), tip: `${when(r.at)}: ${r.passed} of ${r.total}, ${r.unsupported} unsupported`,
        }))} />
        <details><summary>All runs as a table</summary>
          <div className="scroll"><table>
            <thead><tr><th>Date (IST)</th><th>Score</th><th>Unsupported</th><th>Typical time</th><th>Cost</th><th>Model</th></tr></thead>
            <tbody>{runs.map((r) => (
              <tr key={r.id}><td>{when(r.at)}</td><td>{r.passed} of {r.total}</td><td>{r.unsupported}</td><td>{seconds(r.median_ms)}</td><td>{usd(r.cost_usd)}</td><td>{model(r.model)}</td></tr>
            ))}</tbody>
          </table></div>
        </details>
      </section>
    </>
  )
}

export default function Accuracy({ onSignedOut }: { onSignedOut: () => void }) {
  const state = useLoad(getEvals, 'evals', onSignedOut)
  return (
    <Loaded state={state}>
      {({ runs }) => {
        const kinds = [...new Set(runs.map((r) => r.kind))].sort().reverse()
        return kinds.length === 0 ? <p className="note">No test runs yet.</p>
          : kinds.map((k) => <Kind key={k} runs={runs.filter((r) => r.kind === k)} />)
      }}
    </Loaded>
  )
}
