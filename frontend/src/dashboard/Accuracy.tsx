import { getEvals, type EvalRun } from '../api'
import { Badge, Columns, Loaded, useLoad } from './parts'
import { CHECKS, OUTCOMES, count, model, say, seconds, usd, when } from './words'

const NAMES: Record<string, string> = { kb: 'Dev set (used for tuning)', kb_held_out: 'Held-out set (never tuned on)', jobs: 'Job match test' }
const DESIGNS: Record<string, string> = { kb: 'Best 4 parts (live)', kb_full: 'Whole knowledge base (old design)' }
const ORDER = Object.keys(NAMES)

function Designs({ runs }: { runs: EvalRun[] }) {
  const latest = Object.keys(DESIGNS).map((k) => runs.find((r) => r.kind === k)).filter((r) => r?.per_query)
  if (latest.length < 2) return null
  return (
    <section className="card">
      <h2 id="designs">Search against the whole knowledge base</h2>
      <p className="note">The same model. The first 30 questions were asked on both. Tokens and cost are for one typical question, all model calls together.</p>
      <div className="scroll"><table aria-labelledby="designs">
        <thead><tr><th>What the model sees</th><th>Score</th><th>Right section found</th><th>Tokens in</th><th>Est. cost</th></tr></thead>
        <tbody>{latest.map((r) => (
          <tr key={r!.id}><td>{DESIGNS[r!.kind]}</td><td>{r!.passed} of {r!.total}</td><td>{r!.searched ? `${r!.section_hits} of ${r!.searched}` : '–'}</td>
            <td>{count(Math.round(r!.per_query!.input))}</td><td>{usd(r!.per_query!.cost)}</td></tr>
        ))}</tbody>
      </table></div>
    </section>
  )
}

/** The held-out set was asked once per design, so every run is shown and none replaces another. */
function HeldOutRuns({ runs }: { runs: EvalRun[] }) {
  return (
    <section className="card">
      <h2 id="held-out">Held-out runs</h2>
      <p className="note">Asked once per design. Neither the questions nor the code were changed because of a result.</p>
      <div className="scroll"><table aria-labelledby="held-out">
        <thead><tr><th>What the model sees</th><th>Score</th><th>Unsupported</th><th>Date (IST)</th></tr></thead>
        <tbody>{runs.map((r) => (
          <tr key={r.id}><td>{DESIGNS[r.searched ? 'kb' : 'kb_full']}</td><td>{r.passed} of {r.total}</td><td>{r.unsupported}</td><td>{when(r.at)}</td></tr>
        ))}</tbody>
      </table></div>
    </section>
  )
}

function Kind({ runs }: { runs: EvalRun[] }) {
  const [latest] = runs
  const failed = latest.results?.filter((r) => r.outcome !== 'passed') ?? []
  const heldOut = latest.kind === 'kb_held_out'
  const jobs = latest.kind === 'jobs'
  return (
    <>
      <section className="tiles" aria-label={NAMES[latest.kind] ?? latest.kind}>
        <div className="tile"><span>{NAMES[latest.kind] ?? latest.kind}</span><strong>{latest.passed} of {latest.total}</strong><small>{when(latest.at)} IST</small></div>
        <div className="tile"><span>Unsupported answers</span><strong>{latest.unsupported ?? '–'}</strong><small>{jobs ? 'reasons that name a skill not in the resume' : 'claims the knowledge base doesn’t back'}</small></div>
        <div className="tile"><span>Typical reply time</span><strong>{seconds(latest.median_ms)}</strong><small>{latest.asked_again ? `${latest.asked_again} asked again after the model was busy` : 'every question answered first time'}</small></div>
        <div className="tile"><span>Model tested</span><strong className="small">{model(latest.model)}</strong><small>no fallback, {usd(latest.cost_usd)} for the run{heldOut && (latest.searched ? '. Asked once on this design' : '. Asked once, before the switch to search')}</small></div>
      </section>
      <section className="card">
        <h2>{failed.length ? `Failed questions (${failed.length})` : jobs ? 'No failed cases' : 'No failed questions'}</h2>
        {jobs && <p className="note">Made-up resumes and saved lists of real jobs. The jobs that must and must not appear were chosen before the first run.</p>}
        {failed.map((r) => (
          <article className="failure" key={r.id}>
            <h3>{r.question}</h3>
            <p><Badge tone="bad">{say(OUTCOMES, r.outcome)}</Badge> {r.problem}</p>
            {r.check?.result === 'blocked' && <p>Blocked because {say(CHECKS, r.check.reason)}. The draft was: “{r.check.draft}”</p>}
            {r.check?.result !== 'blocked' && <p>It said: “{r.answer}”</p>}
          </article>
        ))}
      </section>
      {heldOut && <HeldOutRuns runs={runs} />}
      {!heldOut && <section className="card">
        <h2>Score history</h2>
        <p className="note">Every run on record, oldest first, as a share of the questions it had. {jobs ? 'A new version is deployed only if every case passes.' : 'A new version is deployed only if its test scored at least 31 of 33 with no unsupported answers.'}</p>
        <Columns name={jobs ? 'Score of each job match run' : 'Score of each run'} max={100} data={[...runs].reverse().map((r) => ({
          key: r.id, value: (100 * r.passed) / r.total, cap: String(r.passed), label: when(r.at).replace(',', ''), tip: `${when(r.at)}: ${r.passed} of ${r.total}, ${r.unsupported} unsupported`,
        }))} />
        <details><summary>All runs as a table</summary>
          <div className="scroll"><table>
            <thead><tr><th>Date (IST)</th><th>Score</th><th>Unsupported</th><th>Typical time</th><th>Cost</th><th>Model</th></tr></thead>
            <tbody>{runs.map((r) => (
              <tr key={r.id}><td>{when(r.at)}</td><td>{r.passed} of {r.total}</td><td>{r.unsupported}</td><td>{seconds(r.median_ms)}</td><td>{usd(r.cost_usd)}</td><td>{model(r.model)}</td></tr>
            ))}</tbody>
          </table></div>
        </details>
      </section>}
    </>
  )
}

export default function Accuracy({ onSignedOut }: { onSignedOut: () => void }) {
  const state = useLoad(getEvals, 'evals', onSignedOut)
  return (
    <Loaded state={state}>
      {({ runs }) => {
        const kinds = [...new Set(runs.map((r) => r.kind))].filter((k) => k !== 'kb_full').sort((a, b) => ORDER.indexOf(a) - ORDER.indexOf(b))
        if (kinds.length === 0) return <p className="note">No test runs yet.</p>
        const scores = kinds.map((k) => runs.find((r) => r.kind === k)!).map((r) => `${NAMES[r.kind] ?? r.kind}: ${r.passed}/${r.total}.`)
        return (
          <>
            <p className="scores">{scores.join(' ')}</p>
            <Designs runs={runs} />
            {kinds.map((k) => <Kind key={k} runs={runs.filter((r) => r.kind === k)} />)}
          </>
        )
      }}
    </Loaded>
  )
}
