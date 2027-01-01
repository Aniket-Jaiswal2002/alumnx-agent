import { getTracedChats, getTraces, type Check, type Problem, type Quote, type Search, type Trace, type TracedConversation } from '../api'
import { Badge, Loaded, useLoad } from './parts'
import Timeline from './Timeline'
import { CATEGORIES, CHECKS, MOODS, REASONS, ROUTES, count, say, seconds, source, usd, when } from './words'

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
    if (!ranks.length) return 'opening of the section, added for context'
    return [c.score != null && `score ${c.score.toFixed(4)}`, c.similarity != null && `${Math.round(c.similarity * 100)}% similar`, ...ranks].filter(Boolean).join(', ')
  }
  return (
    <>
      <p>{search.query && `“${search.query}”, `}by {search.by}</p>
      <ol aria-label="Sections found">{search.chunks.map((c) => <li key={c.id}><b>{c.id}</b> {c.path} <small>{how(c)}</small></li>)}</ol>
    </>
  )
}

const quotesIn = (c: Check): Quote[] =>
  c.quotes ?? (c.quote ? [{ text: c.quote, section_id: c.section_ids?.[0] ?? '', result: c.result === 'blocked' && c.reason !== 'unproven_no' ? 'failed' : 'passed', reason: c.reason }] : [])

function Quotes({ check }: { check: Check }) {
  return (
    <>
      {check.result === 'declined' ? <p>Nothing to check: the model said the knowledge base does not cover this.</p> : (
        <ol aria-label="Quotes checked">{quotesIn(check).map((q, i) => (
          <li key={i}><Badge tone={q.result === 'passed' ? 'good' : 'bad'}>{q.result === 'passed' ? 'Passed' : 'Failed'}</Badge> <b>{q.section_id}</b> “{q.text}”{q.result === 'failed' && <small> {say(CHECKS, q.reason)}</small>}</li>
        ))}</ol>
      )}
      {check.retried && <p>The model was asked once to correct its quotes. These are from its second try.</p>}
      {!!check.missing?.length && <p>In no quote: {check.missing.join(', ')}</p>}
      {!!check.dropped?.length && check.result === 'passed' && <p>Taken out: {check.dropped.join(' ')}</p>}
    </>
  )
}

export function TraceCard({ trace: t, open }: { trace: Trace; open: boolean }) {
  const switched = t.steps.filter((s) => s.type === 'switch' && s.to_model)
  const details = { kb_search: t.search && <Found search={t.search} />, check: t.check && <Quotes check={t.check} /> }
  const inSteps = (stage: string) => t.steps.some((s) => s.type === 'work' && s.stage === stage)
  return (
    <details className="card trace" open={open}>
      <summary>
        <b>{t.question}</b>
        <span>{seconds(t.ms)} · {usd(t.cost_usd)}{flags(t).map((f) => <Badge key={f.key} tone={f.key === 'blocked' ? 'bad' : 'warn'}>{f.label}</Badge>)}</span>
      </summary>
      <p className="reply">{t.reply}</p>
      {t.steps.length > 0 && <Timeline steps={t.steps} ms={t.ms} details={details} />}
      <dl>
        <dt>Route</dt><dd>{say(ROUTES, t.route)}{t.sorted_by === 'keywords' && ' (sorted by keywords, no model was free)'}</dd>
        <dt>Category</dt><dd>{say(CATEGORIES, t.category)}</dd>
        <dt>Feedback</dt><dd>{t.feedback ? <span className="who human">Human provided: {MOODS[t.feedback]}</span> : 'No button pressed'}</dd>
        <dt>Answered by</dt><dd>{answeredBy(t)}</dd>
        {t.jobs && <><dt>Jobs</dt><dd>{t.jobs.used_resume ? 'Searched with the resume profile' : 'Searched without a resume'} and “{t.jobs.keywords.join('”, “')}”. Found {t.jobs.found}, showed {t.jobs.shown}{t.jobs.partial ? ` and ${t.jobs.partial} partial` : ''}{t.jobs.ranked ? '' : ', not ranked because no model could'}</dd></>}
        <dt>Fallback</dt>
        <dd>{switched.length === 0 ? 'None' : switched.map((s, i) => s.type === 'switch' && (
          <div key={i}>{source(s.from_model, s.from_provider)} → {source(s.to_model!, s.to_provider)}: {say(REASONS, s.reason)}</div>
        ))}</dd>
        {t.search && !inSteps('kb_search') && <><dt>Search</dt><dd><Found search={t.search} /></dd></>}
        <dt>Source check</dt><dd><CheckResult check={t.check} /></dd>
        {t.check && !inSteps('check') && <><dt>Quotes</dt><dd><Quotes check={t.check} /></dd></>}
        {t.check?.draft && <><dt>{t.check.result === 'passed' ? 'First draft' : 'Blocked draft'}</dt><dd>{t.check.draft} <em>(never shown to the user{t.check.result === 'passed' && ' in full'})</em></dd></>}
        <dt>Cited section</dt>
        <dd>{t.sources.length ? t.sources.map((s) => `${s.id} ${s.title}`).join(', ') : t.check?.result === 'blocked' && quotesIn(t.check).length ? `${[...new Set(quotesIn(t.check).map((q) => q.section_id))].join(', ')} (not accepted)` : 'None'}</dd>
        <dt>Total</dt><dd>{seconds(t.ms)}, {count(t.tokens)} tokens, {usd(t.cost_usd)} estimated</dd>
      </dl>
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
