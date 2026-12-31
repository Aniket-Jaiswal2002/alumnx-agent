import { getTracedChats, getTraces, type Check, type Problem, type Search, type Step, type Trace, type TracedConversation } from '../api'
import { Badge, Loaded, useLoad } from './parts'
import { CATEGORIES, CHECKS, MOODS, REASONS, ROUTES, STAGES, count, say, seconds, source, usd, when } from './words'

const FILTERS: { key: Problem | ''; label: string }[] = [
  { key: '', label: 'All' }, { key: 'blocked', label: 'Blocked' }, { key: 'fallbacks', label: 'Fallback' },
  { key: 'timeouts', label: 'Timeout' }, { key: 'busy', label: 'Busy' },
]
const flags = (c: Record<Problem, number>) => FILTERS.filter((f) => f.key && c[f.key])

function CheckResult({ check }: { check: Check | null }) {
  if (!check) return <Badge tone="plain">Not needed</Badge>
  if (check.result === 'passed') return <><Badge tone="good">Passed</Badge> {say(CHECKS, check.reason)}</>
  if (check.result === 'blocked') return <><Badge tone="bad">Blocked</Badge> {say(CHECKS, check.reason)}</>
  return <><Badge tone="plain">Refused</Badge> {say(CHECKS, check.reason)}</>
}

function answeredBy(t: Trace) {
  if (t.answered_by === 'model') {
    const last = t.steps.filter((s) => s.type === 'call' && s.stage === 'answer' && s.status === 'ok').at(-1)
    return last?.type === 'call' ? source(last.model, last.provider) : 'A model'
  }
  if (t.answered_by === 'closest_section') return 'No model: showed the closest knowledge base section'
  if (t.answered_by === 'busy') return 'No model: asked the user to try again'
  if (t.answered_by === 'crashed') return 'Nothing: the reply failed'
  return 'A fixed reply, no model needed'
}

function Found({ search }: { search: Search }) {
  const how = (c: Search['chunks'][number]) => {
    const ranks = [c.vector_rank && `meaning #${c.vector_rank}`, c.keyword_rank && `keywords #${c.keyword_rank}`].filter(Boolean)
    return ranks.join(', ') || 'opening of the section'
  }
  return <>{search.query && `“${search.query}”, `}by {search.by}{search.chunks.map((c) => <div key={c.id}>{c.id} {c.path} ({how(c)})</div>)}</>
}

function StepRow({ step, n }: { step: Step; n: number }) {
  if (step.type === 'switch') {
    return (
      <tr className="switch"><td>{n}</td><td>{say(STAGES, step.stage)}</td>
        <td colSpan={5}>{step.to_model ? <>Switched from {source(step.from_model, step.from_provider)} to <b>{source(step.to_model, step.to_provider)}</b></> : <>{source(step.from_model, step.from_provider)} failed, with no other model left</>}: {say(REASONS, step.reason)}</td>
      </tr>
    )
  }
  return (
    <tr>
      <td>{n}</td><td>{say(STAGES, step.stage)}</td><td>{source(step.model, step.provider)}</td>
      <td>{step.status === 'ok' ? <Badge tone="good">OK</Badge> : <Badge tone="bad">{step.error === 'timeout' ? 'Timed out' : 'Failed'}</Badge>}</td>
      <td>{seconds(step.ms)}</td>
      <td>{count(step.input_tokens)} in{step.cached_tokens > 0 && ` (${count(step.cached_tokens)} cached)`}, {count(step.output_tokens)} out</td>
      <td>{usd(step.cost_usd)}</td>
    </tr>
  )
}

export function TraceCard({ trace: t, open }: { trace: Trace; open: boolean }) {
  const switched = t.steps.filter((s) => s.type === 'switch' && s.to_model)
  return (
    <details className="card trace" open={open}>
      <summary>
        <b>{t.question}</b>
        <span>{seconds(t.ms)} · {usd(t.cost_usd)}{flags(t).map((f) => <Badge key={f.key} tone={f.key === 'blocked' ? 'bad' : 'warn'}>{f.label}</Badge>)}</span>
      </summary>
      <p className="reply">{t.reply}</p>
      <dl>
        <dt>Route</dt><dd>{say(ROUTES, t.route)}{t.sorted_by === 'keywords' && ' (sorted by keywords, no model was free)'}</dd>
        <dt>Category</dt><dd>{say(CATEGORIES, t.category)}</dd>
        <dt>Feedback</dt><dd>{t.feedback ? <span className="who human">Human provided: {MOODS[t.feedback]}</span> : 'No button pressed'}</dd>
        <dt>Answered by</dt><dd>{answeredBy(t)}</dd>
        {t.jobs && <><dt>Jobs</dt><dd>{t.jobs.used_resume ? 'Searched with the resume profile' : 'Searched without a resume'} and “{t.jobs.keywords.join('”, “')}”. Found {t.jobs.found}, showed {t.jobs.shown}{t.jobs.ranked ? '' : ', not ranked because no model could'}</dd></>}
        <dt>Fallback</dt>
        <dd>{switched.length === 0 ? 'None' : switched.map((s, i) => s.type === 'switch' && (
          <div key={i}>{source(s.from_model, s.from_provider)} → {source(s.to_model!, s.to_provider)}: {say(REASONS, s.reason)}</div>
        ))}</dd>
        {t.search && <><dt>Search</dt><dd><Found search={t.search} /></dd></>}
        <dt>Source check</dt><dd><CheckResult check={t.check} /></dd>
        {t.check?.quote && <><dt>Quote</dt><dd>“{t.check.quote}”</dd></>}
        {t.check?.draft && <><dt>Blocked draft</dt><dd>{t.check.draft} <em>(never shown to the user)</em></dd></>}
        <dt>Cited section</dt>
        <dd>{t.sources.length ? t.sources.map((s) => `${s.id} ${s.title}`).join(', ') : t.check?.section_ids.length ? `${t.check.section_ids.join(', ')} (not accepted)` : 'None'}</dd>
        <dt>Total</dt><dd>{seconds(t.ms)}, {count(t.tokens)} tokens, {usd(t.cost_usd)} estimated</dd>
      </dl>
      {t.steps.length > 0 && (
        <div className="scroll"><table>
          <thead><tr><th>#</th><th>Stage</th><th>Model</th><th>Result</th><th>Time</th><th>Tokens</th><th>Est. cost</th></tr></thead>
          <tbody>{t.steps.map((s, i) => <StepRow key={i} step={s} n={i + 1} />)}</tbody>
        </table></div>
      )}
    </details>
  )
}

function ChatSentiment({ chat }: { chat: TracedConversation }) {
  const guess = chat.ai_sentiment
  if (!guess) return null
  return (
    <p className="card"><span className="who ai">AI evaluated: {MOODS[guess.value]}</span> {guess.reason}{!guess.counted && ' Not counted, because this person gave feedback.'}</p>
  )
}

type Props = { days: number; only: string; id: string; onOnly: (only: string) => void; onOpen: (id: string) => void; onSignedOut: () => void }

export default function Conversations({ days, only, id, onOnly, onOpen, onSignedOut }: Props) {
  const chats = useLoad(() => getTracedChats(days, only), `chats-${days}-${only}`, onSignedOut)
  const shown = id || chats.data?.[0]?.id || ''
  const traces = useLoad(async () => (shown ? getTraces(shown) : null), `trace-${shown}`, onSignedOut)
  const interesting = (all: Trace[]) => {
    const found = only ? all.findLastIndex((t) => t[only as Problem]) : -1
    return found >= 0 ? found : all.length - 1
  }
  return (
    <>
      <div className="filters" role="group" aria-label="Show conversations with">
        {FILTERS.map((f) => <button key={f.key} aria-pressed={only === f.key} onClick={() => onOnly(f.key)}>{f.label}</button>)}
      </div>
      <Loaded state={chats}>
        {(list) => list.length === 0 ? <p className="note">No conversations here in this period.</p> : (
          <div className="split">
            <ul className="chats">
              {list.map((c) => (
                <li key={c.id}>
                  <button aria-current={c.id === shown || undefined} onClick={() => onOpen(c.id)}>
                    <b>{c.title}</b>
                    <small>{when(c.last)} · {c.messages} {c.messages === 1 ? 'message' : 'messages'} · {usd(c.cost_usd)}</small>
                    {flags(c).length > 0 && <span>{flags(c).map((f) => <Badge key={f.key} tone={f.key === 'blocked' ? 'bad' : 'warn'}>{f.label}</Badge>)}</span>}
                  </button>
                </li>
              ))}
            </ul>
            <section aria-label="Traces">
              <Loaded state={traces}>
                {(chat) => chat && <>
                  <ChatSentiment chat={chat} />
                  {chat.messages.map((t, i) => <TraceCard key={t.id} trace={t} open={i === interesting(chat.messages)} />)}
                </>}
              </Loaded>
            </section>
          </div>
        )}
      </Loaded>
    </>
  )
}
