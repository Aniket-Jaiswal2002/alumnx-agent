import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, test, vi } from 'vitest'
import type { Trace } from '../api'
import { TraceCard } from './Conversations'
import DashboardPage from './DashboardPage'
import { fillDays } from './words'

const none = { blocked: 0, fallbacks: 0, timeouts: 0, busy: 0 }
const SUMMARY = {
  totals: { ...none, blocked: 1, fallbacks: 2, conversations: 3, messages: 8, tokens: 60000, cost_usd: 0.016, avg_ms: 4200 },
  days: [{ day: '2026-12-30', messages: 8, cost_usd: 0.016 }],
  stages: [{ stage: 'answer', provider: 'groq', model: 'openai/gpt-oss-120b', calls: 5, failed: 1, avg_ms: 500, tokens: 40000, cost_usd: 0.01 }],
  reasons: [{ reason: 'overloaded', count: 2 }],
  today: { messages: 2, cost_usd: 0.004, avg_ms: 3000 },
  categories: [{ category: 'programs_fees', count: 5 }, { category: 'jobs', count: 2 }],
  human_feedback: { happy: 3, neutral: 1, not_happy: 0 }, ai_sentiment: { happy: 1, neutral: 4, not_happy: 2 },
  satisfaction_days: [{ day: '2026-12-30', human: { happy: 3, neutral: 1, not_happy: 0 }, ai: { happy: 1, neutral: 4, not_happy: 2 } }],
  scoring_cost_usd: 0.0003, scoring: false,
}
const CHAT = { ...none, blocked: 1, id: 'c1', title: 'Mentorship size?', last: '2026-12-30T10:00:00Z', messages: 1, tokens: 9000, cost_usd: 0.002 }
const TRACE = {
  ...none, blocked: 1, fallbacks: 1, id: 'm1', at: CHAT.last, question: 'How many people join?', reply: "That's not in the knowledge base.", kind: 'refusal',
  category: 'other', feedback: 'not_happy', sources: [], route: 'kb', sorted_by: 'model', answered_by: 'model', ms: 3100, tokens: 9000, cost_usd: 0.002,
  check: { result: 'blocked', reason: 'quote_not_found', quote: 'limited to 50 leaders', section_ids: ['S3.2'], draft: 'Fifty leaders.' },
  search: { query: 'mentorship group size', by: 'keywords only', chunks: [
    { id: 'S3.1#1', path: 'Our programs > Accelerator', vector_rank: null, keyword_rank: null },
    { id: 'S3.1#5', path: 'Our programs > Accelerator > The two plans', vector_rank: 1, keyword_rank: 3 },
  ] },
  steps: [
    { type: 'call', start_ms: 100, stage: 'answer', provider: 'alumnx', model: 'gemini-3.1-flash-lite', status: 'failed', error: 'timeout', ms: 12000, input_tokens: 7000, cached_tokens: 0, output_tokens: 0, cost_usd: 0.001 },
    { type: 'switch', start_ms: 12100, stage: 'answer', from_provider: 'alumnx', from_model: 'gemini-3.1-flash-lite', to_provider: 'groq', to_model: 'openai/gpt-oss-120b', reason: 'timeout' },
    { type: 'call', start_ms: 12100, stage: 'answer', provider: 'groq', model: 'openai/gpt-oss-120b', status: 'ok', error: null, ms: 500, input_tokens: 7000, cached_tokens: 6900, output_tokens: 90, cost_usd: 0.001 },
  ],
}
const RUN = { id: 'r2', kind: 'kb', per_query: { input: 1500, cached: 0, output: 300, cost: 0.0009 }, searched: 23, section_hits: 22, fact_hits: 21, model: 'gemini-3.1-flash-lite', total: 30, passed: 29, at: CHAT.last, unsupported: 0, asked_again: 2, median_ms: 4000, cost_usd: 0.04 }
const EVALS = { runs: [
  { ...RUN, results: [{ id: 'a', type: 'answerable', question: 'What is week 4?', outcome: 'refused', problem: 'Refused, although the answer is there', answer: 'x', cited: [], check: TRACE.check }, { id: 'b', outcome: 'passed', question: 'Fine?' }] },
  { ...RUN, id: 'f1', kind: 'kb_full', passed: 28, searched: 0, per_query: { input: 7000, cached: 0, output: 300, cost: 0.0022 }, results: [] },
  { ...RUN, id: 'r1', at: '2026-12-29T10:00:00Z', passed: 26, unsupported: 1 },
  { ...RUN, id: 'h1', at: '2026-12-30T11:00:00Z', kind: 'kb_held_out', searched: null, total: 15, passed: 14, results: [{ id: 'z', type: 'tricky', question: 'Is it ₹999?', outcome: 'refused', problem: 'Refused', answer: 'x', cited: [], check: TRACE.check }] },
] }

const BUDGET = { budget_usd: 0.55, spent_usd: 0.11, left_usd: 0.44, stop_at_usd: 0.495, stopped: false, source: 'the Alumnx usage page', checked_at: CHAT.last, app_usd: 0.03, tests_usd: 0.08 as number | null, eval_runs: 2, eval_runs_usd: 0.05 }
let signedIn: boolean
let canLogOut: boolean
let budget: typeof BUDGET | null
beforeEach(() => {
  signedIn = canLogOut = true
  budget = BUDGET
  location.hash = ''
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })
    if (url.endsWith('/logout')) {
      if (!canLogOut) return json({}, 500)
      signedIn = false
      return json({ ok: true })
    }
    if (url.endsWith('/login')) {
      signedIn = JSON.parse(String(init?.body)).passcode === 'right'
      return signedIn ? json({ ok: true }) : json({ detail: "That passcode isn't right." }, 401)
    }
    if (!signedIn) return json({ detail: 'no' }, 401)
    if (url.includes('/summary')) return json(SUMMARY)
    if (url.includes('/conversations/c1')) return json({ id: 'c1', title: CHAT.title, messages: [TRACE], ai_sentiment: { value: 'neutral', reason: 'No clear sign.', counted: false } })
    if (url.includes('/conversations?')) return json(url.endsWith('only=busy') ? [] : [CHAT])
    if (url.includes('/evals')) return json(EVALS)
    if (url.includes('/budget')) return json(budget)
    throw new Error(url)
  }))
})

test('log out goes back to the staff only screen, and logging in works again', async () => {
  render(<DashboardPage />)
  await userEvent.click(await screen.findByRole('button', { name: 'Log out' }))
  await userEvent.type(await screen.findByLabelText('Passcode'), 'right{Enter}')
  expect(await screen.findByText('$0.0160')).toBeInTheDocument()
})

test('a log out that failed says so and does not pretend', async () => {
  canLogOut = false
  render(<DashboardPage />)
  await userEvent.click(await screen.findByRole('button', { name: 'Log out' }))
  expect(await screen.findByRole('alert')).toHaveTextContent("You're still logged in")
  expect(screen.queryByText('Staff only')).not.toBeInTheDocument()
})

test('asks for the passcode and opens only with the right one', async () => {
  signedIn = false
  render(<DashboardPage />)
  expect(await screen.findByRole('heading', { name: 'Staff only' })).toBeInTheDocument()
  expect(screen.getByText('This dashboard is for the Alumnx team. Enter the staff passcode.')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Looking for the chat? Go to the assistant' })).toHaveAttribute('href', '/')
  expect(document.title).toBe('Alumnx staff dashboard')
  await userEvent.type(await screen.findByLabelText('Passcode'), 'wrong{Enter}')
  expect(await screen.findByText("That passcode isn't right.")).toBeInTheDocument()
  await userEvent.clear(screen.getByLabelText('Passcode'))
  await userEvent.type(screen.getByLabelText('Passcode'), 'right{Enter}')
  expect(await screen.findByRole('heading', { name: 'Alumnx staff dashboard' })).toBeInTheDocument()
  expect(await screen.findByText('$0.0160')).toBeInTheDocument()
})

test('health shows cost, reply time, problems and the latest score at once', async () => {
  render(<DashboardPage />)
  const totals = await screen.findByRole('region', { name: 'Totals' })
  expect(totals).toHaveTextContent('$0.0160')
  expect(totals).toHaveTextContent('4.2 s')
  expect(totals).toHaveTextContent('Questions today2')
  expect(totals).toHaveTextContent('SatisfactionNot enough ratings yet (4)')
  expect(totals).not.toHaveTextContent('75%')
  const accuracy = await screen.findByRole('button', { name: /Accuracy tests/ })
  expect(accuracy).toHaveTextContent('Dev set 29 of 30')
  expect(accuracy).toHaveTextContent('Held-out set 14 of 15')
  const problems = screen.getByRole('region', { name: 'Problems' })
  for (const label of ['Blocked answers1', 'Fallbacks2', 'Timeouts0', 'Busy replies0']) expect(problems).toHaveTextContent(label)
})

test('a problem count opens the traces behind it, with every reason in words', async () => {
  render(<DashboardPage />)
  await userEvent.click(await screen.findByRole('button', { name: /Blocked answers/ }))
  const traces = await screen.findByRole('region', { name: 'Traces' })
  await within(traces).findByText('How many people join?')
  for (const text of [
    'Knowledge base question', 'gpt-oss-120b', 'the quote is not in the cited section', 'limited to 50 leaders', 'Fifty leaders.',
    'gpt-oss-120b (Groq key)', 'gemini-3.1-flash-lite (Alumnx key) → gpt-oss-120b (Groq key)', 'S3.2 (not accepted)', 'took too long to answer', 'Timed out', '12.0 s', '6,900 cached',
  ]) expect(traces).toHaveTextContent(text)
})

test('a filter opens the message with the problem, even when it is the first one', async () => {
  location.hash = '#conversations/blocked'
  const fine = { ...TRACE, ...none, id: 'm2', question: 'Later question', check: null }
  const fetched = vi.mocked(fetch).getMockImplementation()!
  vi.mocked(fetch).mockImplementation(async (url, init) =>
    String(url).includes('/conversations/c1') ? new Response(JSON.stringify({ id: 'c1', title: 't', messages: [TRACE, fine] })) : fetched(url, init))
  render(<DashboardPage />)
  const card = async (text: string) => (await screen.findByText(text)).closest('details')
  expect(await card('How many people join?')).toHaveAttribute('open')
  expect(await card('Later question')).not.toHaveAttribute('open')
})

test('an empty filter says so', async () => {
  location.hash = '#conversations'
  render(<DashboardPage />)
  await userEvent.click(await screen.findByRole('button', { name: 'Busy' }))
  expect(await screen.findByText('No conversations here in this period.')).toBeInTheDocument()
})

test('accuracy shows the latest score, the failed questions and the history', async () => {
  location.hash = '#accuracy'
  render(<DashboardPage />)
  expect(await screen.findByText('Dev set (used for tuning): 29/30. Held-out set (never tuned on): 14/15.')).toBeInTheDocument()
  const designs = screen.getByRole('table', { name: 'Search against the whole knowledge base' })
  expect(within(designs).getByRole('row', { name: /Best 4 parts/ })).toHaveTextContent('29 of 3022 of 231,500$0.0009')
  expect(within(designs).getByRole('row', { name: /Whole knowledge base/ })).toHaveTextContent('28 of 30–7,000$0.0022')
  expect(screen.getAllByText('Failed questions (1)')).toHaveLength(2)
  expect(screen.getByRole('heading', { name: 'Is it ₹999?' })).toBeInTheDocument()
  expect(screen.getAllByText('Score history')).toHaveLength(1)
  expect(screen.getByText(/Asked once, before the switch to search/)).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'What is week 4?' })).toBeInTheDocument()
  expect(screen.queryByText('Fine?')).not.toBeInTheDocument()
  expect(within(screen.getByRole('list', { name: 'Score of each run, oldest first' })).getAllByRole('listitem').map((l) => l.querySelector('.cap')?.textContent)).toEqual(['26/30', '29/30', '14/15'])
})

test('a trace lists what the search found and how', async () => {
  location.hash = '#conversations//c1'
  render(<DashboardPage />)
  const traces = await screen.findByRole('region', { name: 'Traces' })
  await within(traces).findByText('How many people join?')
  expect(traces).toHaveTextContent('“mentorship group size”, by keywords only')
  expect(traces).toHaveTextContent('S3.1#5 Our programs > Accelerator > The two plans meaning #1, keywords #3')  // saved before scores were kept
  expect(traces).toHaveTextContent('S3.1#1 Our programs > Accelerator opening of the section')
})

test('the search and check steps show sections with scores, and each quote with its result', () => {
  const work = (stage: string, start_ms: number) => ({ type: 'work' as const, stage, start_ms, ms: 50, ok: true })
  const trace = {
    ...TRACE, steps: [...TRACE.steps, work('kb_search', 20), work('check', 12600)],
    search: { query: 'fee', by: 'meaning and keywords', chunks: [{ id: 'S3.1#5', path: 'The two plans', vector_rank: 1, keyword_rank: 3, similarity: 0.712, score: 0.0323 }] },
    check: {
      result: 'passed', reason: 'claims_dropped', draft: 'It is ₹20,060. Six months.', dropped: ['Six months.'], missing: ['Six'], retried: true,
      quotes: [
        { text: 'Standard (₹20,060 incl. GST)', section_id: 'S3.1', result: 'passed', reason: 'quote_found' },
        { text: 'for six months', section_id: 'S3.2', result: 'failed', reason: 'quote_not_found' },
      ],
    },
  } as unknown as Trace
  render(<TraceCard trace={trace} open />)
  const step = (name: string) => within(screen.getByText(name).closest('li')!)
  expect(step('Search the knowledge base').getByRole('list', { name: 'Sections found' })).toHaveTextContent('S3.1#5 The two plans score 0.0323, 71% similar, meaning #1, keywords #3')
  const [good, bad] = step('Check the quotes').getAllByRole('listitem')
  expect(good).toHaveTextContent('Passed S3.1 “Standard (₹20,060 incl. GST)”')
  expect(bad).toHaveTextContent('Failed S3.2 “for six months” the quote is not in the cited section')
  expect(step('Check the quotes').getByText('Taken out: Six months.')).toBeInTheDocument()
  expect(screen.getAllByRole('list', { name: 'Quotes checked' })).toHaveLength(1)  // not repeated below
})

test('health shows what is left on the Alumnx key', async () => {
  render(<DashboardPage />)
  const card = await screen.findByRole('region', { name: 'Alumnx key budget' })
  expect(card).toHaveTextContent('$0.4400 left of $0.5500')
  expect(card).toHaveTextContent('Stops at $0.4950')
  expect(within(card).getByRole('meter')).toHaveAttribute('aria-valuenow', '20')
})

test('health says when the Alumnx key has stopped, and shows nothing without that key', async () => {
  budget = { ...BUDGET, spent_usd: 0.5, left_usd: 0.05, stopped: true }
  const { unmount } = render(<DashboardPage />)
  expect(await screen.findByText(/Groq answers until/)).toBeInTheDocument()
  unmount()
  budget = null
  render(<DashboardPage />)
  await screen.findByRole('region', { name: 'Totals' })
  expect(screen.queryByRole('region', { name: 'Alumnx key budget' })).not.toBeInTheDocument()
})

test('health keeps what people said apart from what the AI judged', async () => {
  render(<DashboardPage />)
  const human = await screen.findByRole('region', { name: 'Human provided' })
  const ai = screen.getByRole('region', { name: 'AI evaluated' })
  const row = (box: HTMLElement, name: string) => within(box).getByRole('listitem', { name })
  expect(row(human, 'Happy: 3 of 4 ratings')).toBeInTheDocument()
  expect(row(human, 'Not happy: 0 of 4 ratings')).toBeInTheDocument()
  expect(row(ai, 'Neutral: 4 of 7 chats, 57%')).toBeInTheDocument()
  expect(within(screen.getByRole('region', { name: 'Question categories' })).getByRole('listitem', { name: 'Programs and fees: 5 of 7 questions, 71%' })).toBeInTheDocument()
})

test('health asks again while the AI is still judging chats', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  const before = { ...SUMMARY }
  Object.assign(SUMMARY, { scoring: true })
  render(<DashboardPage />)
  await screen.findByText(/judging recent chats/)
  Object.assign(SUMMARY, before, { ai_sentiment: { happy: 2, neutral: 4, not_happy: 2 } })
  await vi.advanceTimersByTimeAsync(4000)
  expect(await screen.findByRole('listitem', { name: 'Happy: 2 of 8 chats, 25%' })).toBeInTheDocument()
  expect(screen.queryByText(/judging recent chats/)).not.toBeInTheDocument()
  Object.assign(SUMMARY, before)
  vi.useRealTimers()
})

test('a trace shows the person’s rating and the AI’s view apart', async () => {
  location.hash = '#conversations//c1'
  render(<DashboardPage />)
  expect(await screen.findByText('Human provided: Not happy')).toBeInTheDocument()
  expect(screen.getByText(/AI evaluated: Neutral/).closest('p')).toHaveTextContent('No clear sign. Not counted, because this person gave feedback.')
})

test('accuracy shows both held-out runs, each with the design it tested', async () => {
  const old = EVALS.runs.find((r) => r.id === 'h1')!
  EVALS.runs.unshift({ ...old, id: 'h3', passed: 12, searched: 11, results: [] }, { ...old, id: 'h2', passed: 13, searched: 11, results: [] })
  location.hash = '#accuracy'
  render(<DashboardPage />)
  const table = await screen.findByRole('table', { name: 'Held-out runs' })
  expect(table).toHaveTextContent('Best 4 parts (live)12 of 15')
  expect(table).toHaveTextContent('Best 4 parts (earlier version)13 of 15')
  expect(table).toHaveTextContent('Whole knowledge base (old design)14 of 15')
  EVALS.runs.splice(0, 2)
})

test('health says when nobody has rated a reply yet', async () => {
  const before = SUMMARY.human_feedback
  SUMMARY.human_feedback = { happy: 0, neutral: 0, not_happy: 0 }
  render(<DashboardPage />)
  expect(await screen.findByRole('region', { name: 'Totals' })).toHaveTextContent('SatisfactionNot enough ratings yet (0)')
  SUMMARY.human_feedback = before
})

test('satisfaction and cost are charted day by day, with people and the AI apart', async () => {
  render(<DashboardPage />)
  const chart = await screen.findByRole('list', { name: 'Satisfaction per day' })
  expect(within(chart).getByRole('listitem', { name: '30 Dec. Human provided: 3 happy, 1 neutral, 0 not happy. AI evaluated: 1 happy, 4 neutral, 2 not happy.' })).toBeInTheDocument()
  const cost = screen.getByRole('list', { name: 'Cost per day' })
  expect(within(cost).getByRole('listitem', { name: '30 Dec: $0.0160 for 8 questions' })).toBeInTheDocument()
})

test('a trace shows its steps on a timeline, each with its start, length and cost', async () => {
  location.hash = '#conversations//c1'
  render(<DashboardPage />)
  const [first, change, last] = within(await screen.findByRole('list', { name: 'Timeline' })).getAllByRole('listitem')
  expect(first).toHaveTextContent('Write the answer')
  expect(first).toHaveTextContent('Timed out')
  expect(first).toHaveTextContent('12.0 s')
  expect(change).toHaveTextContent('Switched to gpt-oss-120b (Groq key)')
  expect(last).toHaveTextContent('$0.0010')
  // 12.1 s into 12.6 s
  expect(last.querySelector<HTMLElement>('.track i')!.style.left).toBe('96%')
})

test('charts start at the first day with data and keep the quiet days after it', () => {
  vi.useFakeTimers({ now: new Date('2027-01-02T10:00:00Z') })
  const days = fillDays([{ day: '2026-12-30', n: 1 }], 30, (day) => ({ day, n: 0 }))
  expect(days.map((d) => d.day)).toEqual(['2026-12-30', '2026-12-31', '2027-01-01', '2027-01-02'])
  expect(fillDays([], 2, (day) => ({ day })).map((d) => d.day)).toEqual(['2027-01-01', '2027-01-02'])
  vi.useRealTimers()
})

test('satisfaction is a percentage once five people have rated', async () => {
  const before = SUMMARY.human_feedback
  SUMMARY.human_feedback = { happy: 4, neutral: 1, not_happy: 0 }
  render(<DashboardPage />)
  expect(await screen.findByRole('region', { name: 'Totals' })).toHaveTextContent('Satisfaction80%4 of 5 ratings from people were happy')
  SUMMARY.human_feedback = before
})

test('the budget card says where the money went, and its parts add up', async () => {
  const { unmount } = render(<DashboardPage />)
  const card = await screen.findByRole('region', { name: 'Alumnx key budget' })
  for (const text of [/App usage.*app\$0\.0300/, /Eval runs and trials.*2 recorded eval runs cost \$0\.0500, the rest is trial runs\$0\.0800/, 'Used this month$0.1100']) expect(card).toHaveTextContent(text)
  unmount()
  budget = { ...BUDGET, tests_usd: null }
  render(<DashboardPage />)
  expect(await screen.findByText(/usage page did not answer/)).toBeInTheDocument()
})

test('a key that is no longer used is labelled as retired', async () => {
  const before = SUMMARY.stages
  SUMMARY.stages = [{ ...before[0], provider: 'gemini', model: 'gemini-3.1-flash-lite' }]
  render(<DashboardPage />)
  expect(await screen.findByText('gemini-3.1-flash-lite (own Gemini key, retired 31 Dec)')).toBeInTheDocument()
  SUMMARY.stages = before
})

test('the history tells dev and held-out runs apart and has a scale', async () => {
  location.hash = '#accuracy'
  render(<DashboardPage />)
  const bars = within(await screen.findByRole('list', { name: 'Score of each run, oldest first' })).getAllByRole('listitem')
  expect(bars.map((b) => b.className)).toEqual(['', '', 'held-out'])
  expect(bars[2]).toHaveAccessibleName(/^Held-out set, 30 Dec.*14 of 15, 0 unsupported$/)
  const card = bars[0].closest('section')!
  for (const text of ['Dev set', 'Held-out set', '100%', '50%', '0%']) expect(within(card).getAllByText(text).length).toBeGreaterThan(0)
})

test('a trace shows our own work between the model calls', async () => {
  const before = TRACE.steps
  const call = { ...before[2], start_ms: 0, ms: 1600 }
  Object.assign(TRACE, { ms: 8400, steps: [
    { ...call, stage: 'resume_extract' },
    { type: 'work', stage: 'job_board', start_ms: 1700, ms: 4400, ok: true },
    { ...call, stage: 'rerank', start_ms: 6200, ms: 2100 },
    { type: 'work', stage: 'between', start_ms: 1600, ms: 300, ok: true, parts: [[1600, 100], [6100, 100], [8300, 100]] },
  ] })
  location.hash = '#conversations//c1'
  render(<DashboardPage />)
  const [, board, , between, sum] = within(await screen.findByRole('list', { name: 'Timeline' })).getAllByRole('listitem')
  expect(board).toHaveTextContent('Search Alumnx Jobs (MCP)')
  expect(board).toHaveTextContent('4.4 s')
  expect(board.querySelector<HTMLElement>('.track i')!.style.width).toBe('52.4%')
  expect(between.querySelectorAll('.track i')).toHaveLength(3)
  expect(sum).toHaveTextContent(/^All steps.*8\.4 s\$0\.0020$/)
  Object.assign(TRACE, { ms: 3100, steps: before })
})
