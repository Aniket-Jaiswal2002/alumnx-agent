import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, test, vi } from 'vitest'
import ChatPage from './ChatPage'

const ANSWER = {
  id: 'a1', role: 'assistant', content: 'It costs ₹20,060 incl. GST.', created_at: '2026-12-31T10:00:00Z',
  kind: 'answer', category: 'programs_fees', feedback: null, jobs: [],
  sources: [{ id: 'S3.1', title: 'AI FDE Accelerator', quote: '₹20,060 incl. GST' }], usage: { tokens: 7400, cost_usd: 0.00315 },
}
const REFUSAL = { ...ANSWER, id: 'a2', kind: 'refusal', content: "That's not in the knowledge base.", sources: [] }

type Handler = () => Promise<Response> | Response
let routes: Record<string, Handler>
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

beforeEach(() => {
  routes = {
    'GET /api/conversations': () => json([]),
    'POST /api/conversations': () => json({ id: 'c1' }),
    'POST /api/conversations/c1/messages': () => json(ANSWER),
  }
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const handler = routes[`${init?.method ?? 'GET'} ${url}`]
    return handler ? Promise.resolve(handler()) : Promise.reject(new Error(`No route for ${url}`))
  }))
})

const log = () => screen.getByRole('log')
async function send(text: string) {
  await userEvent.type(screen.getByRole('textbox', { name: 'Message' }), `${text}{Enter}`)
}

test('a sent message appears at once and Send waits for the reply', async () => {
  let finish!: (r: Response) => void
  routes['POST /api/conversations/c1/messages'] = () => new Promise((r) => (finish = r))
  render(<ChatPage />)
  await send('What does it cost?')
  expect(within(log()).getByText('What does it cost?')).toBeInTheDocument()
  expect(screen.getByText('typing…')).toBeInTheDocument()
  await userEvent.type(screen.getByRole('textbox', { name: 'Message' }), 'more')
  expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
  await waitFor(() => expect(finish).toBeDefined())
  finish(json(ANSWER))
  expect(await screen.findByText('It costs ₹20,060 incl. GST.')).toBeInTheDocument()
  expect(screen.queryByText('typing…')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled()
})

test('a source chip opens to the checked quote, and the answer shows tokens and estimated cost', async () => {
  render(<ChatPage />)
  await send('cost?')
  const chip = await screen.findByRole('button', { name: 'Source: AI FDE Accelerator' })
  expect(chip).toHaveAttribute('aria-expanded', 'false')
  expect(screen.queryByText('₹20,060 incl. GST')).not.toBeInTheDocument()
  await userEvent.click(chip)
  expect(screen.getByText('₹20,060 incl. GST')).toBeInTheDocument()
  await userEvent.click(chip)
  expect(screen.queryByText('₹20,060 incl. GST')).not.toBeInTheDocument()
  expect(screen.getByText('7,400 tokens · est. $0.0032')).toBeInTheDocument()
})

test('a refusal shows no source line', async () => {
  routes['POST /api/conversations/c1/messages'] = () => json(REFUSAL)
  render(<ChatPage />)
  await send('Bangalore office?')
  await screen.findByText(REFUSAL.content)
  expect(screen.queryByRole('button', { name: /^Source/ })).not.toBeInTheDocument()
})

test('a failed message stays on screen with Retry, and Retry sends it once', async () => {
  routes['POST /api/conversations/c1/messages'] = () => Promise.reject(new TypeError('offline'))
  render(<ChatPage />)
  await send('cost?')
  const retry = await screen.findByRole('button', { name: 'Retry' })
  expect(within(log()).getByText('cost?')).toBeInTheDocument()
  routes['POST /api/conversations/c1/messages'] = () => json(ANSWER)
  await userEvent.click(retry)
  await screen.findByText(ANSWER.content)
  const ids = vi.mocked(fetch).mock.calls
    .filter(([url]) => String(url).endsWith('/messages'))
    .map(([, init]) => JSON.parse(String(init!.body)).id)
  expect(ids).toHaveLength(2)
  expect(ids[0]).toBeTruthy()
  expect(ids[1]).toBe(ids[0]) // so the server can recognise the repeat
  expect(within(log()).getAllByText('cost?')).toHaveLength(1)
  expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
})

test("the server's own message is shown when it refuses", async () => {
  routes['POST /api/conversations/c1/messages'] = () => json({ detail: 'Please wait a few minutes.' }, 429)
  render(<ChatPage />)
  await send('cost?')
  expect(await screen.findByText('Please wait a few minutes.')).toBeInTheDocument()
})

test('a starter question is sent when clicked', async () => {
  render(<ChatPage />)
  await userEvent.click(screen.getByRole('button', { name: 'What does the AI FDE Accelerator cost?' }))
  expect(await screen.findByText(ANSWER.content)).toBeInTheDocument()
})

test('an earlier conversation can be reopened', async () => {
  routes['GET /api/conversations'] = () => json([{ id: 'c9', title: 'Fees', updated_at: '2026-12-30T10:00:00Z' }])
  routes['GET /api/conversations/c9'] = () => json({
    id: 'c9', title: 'Fees', usage: ANSWER.usage,
    messages: [{ id: 'u1', role: 'user', content: 'old question', created_at: ANSWER.created_at }, ANSWER],
  })
  render(<ChatPage />)
  await userEvent.click(await screen.findByRole('button', { name: /Fees/ }))
  expect(await screen.findByText('old question')).toBeInTheDocument()
})

test('a reply that arrives after switching chats does not land in the wrong one', async () => {
  let finish!: (r: Response) => void
  routes['POST /api/conversations/c1/messages'] = () => new Promise((r) => (finish = r))
  render(<ChatPage />)
  await send('cost?')
  await waitFor(() => expect(finish).toBeDefined())
  await userEvent.click(screen.getByRole('button', { name: 'New chat' }))
  finish(json(ANSWER))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Who teaches the programs?' })).toBeEnabled())
  expect(screen.queryByText(ANSWER.content)).not.toBeInTheDocument()
})

test('coming back to a chat keeps a message that is still being sent', async () => {
  const finish: ((r: Response) => void)[] = []
  routes['POST /api/conversations/c1/messages'] = () => new Promise((r) => finish.push(r))
  routes['GET /api/conversations'] = () => json([{ id: 'c1', title: 'Fees', updated_at: ANSWER.created_at }])
  routes['GET /api/conversations/c1'] = () => json({ id: 'c1', title: 'Fees', usage: ANSWER.usage, messages: [] })
  render(<ChatPage />)
  await send('first')
  await waitFor(() => expect(finish).toHaveLength(1))
  await userEvent.click(screen.getByRole('button', { name: 'New chat' }))
  await userEvent.click(screen.getByRole('button', { name: /Fees/ }))
  await send('second')
  await waitFor(() => expect(finish).toHaveLength(2))
  routes['GET /api/conversations/c1'] = () => json({ id: 'c1', title: 'Fees', usage: ANSWER.usage, messages: [ANSWER] })
  finish[0](json(ANSWER))
  await screen.findByText(ANSWER.content)
  expect(within(log()).getByText('second')).toBeInTheDocument()
})

test('when the models are busy, Ask again sends the question once more as a new message', async () => {
  const busy = { ...ANSWER, id: 'a3', kind: 'error', content: 'Please ask again in about a minute.', sources: [] }
  routes['POST /api/conversations/c1/messages'] = () => json(busy)
  render(<ChatPage />)
  await send('cost?')
  const again = await screen.findByRole('button', { name: 'Ask again' })
  routes['POST /api/conversations/c1/messages'] = () => json(ANSWER)
  await userEvent.click(again)
  await screen.findByText(ANSWER.content)
  const ids = vi.mocked(fetch).mock.calls
    .filter(([url]) => String(url).endsWith('/messages'))
    .map(([, init]) => JSON.parse(String(init!.body)).id)
  expect(ids[1]).not.toBe(ids[0]) // the same id would return the saved busy reply
  expect(screen.queryByRole('button', { name: 'Ask again' })).not.toBeInTheDocument()
})

const JOB = {
  title: 'AI Engineer', company: 'Acme', location: 'Pune, India | India', mode: 'hybrid', experience: '2-5 yrs', url: 'https://alumnx.com/jobs/j1',
  score: 85, matched_skills: ['Python', 'RAG'], gap: 'Kafka', why: 'It uses your RAG work.',
}
const JOBS = { ...ANSWER, id: 'j1', kind: 'jobs', content: 'Here is the job that fits best:', sources: [], jobs: [JOB] }
const resume = new File(['%PDF-1.4'], 'asha-private-name.pdf', { type: 'application/pdf' })
const pick = (file: File) => userEvent.upload(screen.getByLabelText('Resume file'), file)
async function upload(file: File) {
  await pick(file)
  await userEvent.click(screen.getByRole('button', { name: 'Send resume' }))
}

test('an uploaded resume shows jobs with reasons, and its file name is not sent', async () => {
  let asked = ''
  vi.mocked(fetch).mockImplementation(async (url, init) => {
    if (String(url).includes('/resume?id=')) { asked = String(url) + JSON.stringify(init!.headers); return json(JOBS) }
    return json(init?.method === 'POST' ? { id: 'c1' } : [])
  })
  render(<ChatPage />)
  await upload(resume)
  const card = await screen.findByRole('listitem')
  const scrolled = vi.mocked(Element.prototype.scrollIntoView).mock
  expect((scrolled.contexts.at(-1) as Element).textContent).toContain('fits best') // the best job first, not the end of the list
  expect(scrolled.calls.at(-1)).toEqual([{ block: 'start' }])
  expect(within(card).getAllByText(/^(Python|RAG)$/)).toHaveLength(2)
  for (const text of ['Acme', 'Pune, India', 'hybrid', '2-5 yrs', 'It uses your RAG work.', 'Kafka', '85% match']) expect(card).toHaveTextContent(text)
  expect(card).not.toHaveTextContent('India / India')
  const link = within(card).getByRole('link', { name: 'Apply for AI Engineer' })
  expect(link).toHaveAttribute('href', JOB.url)
  expect(link).toHaveAttribute('target', '_blank')
  expect(within(log()).getByText('Uploaded a resume')).toBeInTheDocument()
  expect(asked).not.toContain('asha')
})

test('a file the server cannot read gives its message and no Retry', async () => {
  vi.mocked(fetch).mockImplementation(async (url, init) =>
    String(url).includes('/resume') ? json({ detail: "I couldn't read any text in that file." }, 422) : json(init?.method === 'POST' ? { id: 'c1' } : []))
  render(<ChatPage />)
  await upload(resume)
  expect(await screen.findByRole('alert')).toHaveTextContent("I couldn't read any text")
  expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
})

test('a file over 5 MB is stopped before it is sent', async () => {
  render(<ChatPage />)
  await pick(new File([new Uint8Array(5 * 1024 * 1024 + 1)], 'big.pdf', { type: 'application/pdf' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('over 5 MB')
  expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes('resume'))).toBe(false)
})

test('a reply can be rated, changed and unrated', async () => {
  const sent: unknown[] = []
  routes['PUT /api/messages/a1/feedback'] = () => {
    sent.push(JSON.parse(String(vi.mocked(fetch).mock.lastCall![1]!.body)).value)
    return json({ value: sent.at(-1) })
  }
  render(<ChatPage />)
  await send('cost?')
  const group = await screen.findByRole('group', { name: 'Was this helpful?' })
  const button = (name: string) => within(group).getByRole('button', { name })
  await userEvent.click(button('Happy'))
  expect(button('Happy')).toHaveAttribute('aria-pressed', 'true')
  await userEvent.click(button('Not happy'))
  expect(button('Happy')).toHaveAttribute('aria-pressed', 'false')
  await userEvent.click(button('Not happy'))
  expect(button('Not happy')).toHaveAttribute('aria-pressed', 'false')
  expect(sent).toEqual(['happy', 'not_happy', null])
})

test('a rating that could not be saved goes back and says so', async () => {
  routes['PUT /api/messages/a1/feedback'] = () => json({ detail: 'no' }, 500)
  render(<ChatPage />)
  await send('cost?')
  await userEvent.click(await screen.findByRole('button', { name: 'Neutral' }))
  expect(await screen.findByText("Couldn't save that. Please try again.")).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Neutral' })).toHaveAttribute('aria-pressed', 'false')
})

test('an old chat shows the rating given before', async () => {
  routes['GET /api/conversations'] = () => json([{ id: 'c1', title: 'Fees', updated_at: ANSWER.created_at }])
  routes['GET /api/conversations/c1'] = () => json({ id: 'c1', title: 'Fees', messages: [{ ...ANSWER, feedback: 'happy' }], usage: ANSWER.usage })
  render(<ChatPage />)
  await userEvent.click(await screen.findByRole('button', { name: /Fees/ }))
  expect(await screen.findByRole('button', { name: 'Happy' })).toHaveAttribute('aria-pressed', 'true')
})

test('a chosen resume waits for Send, and can be removed', async () => {
  render(<ChatPage />)
  await pick(resume)
  expect(screen.getByText('asha-private-name.pdf')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Remove file' }))
  expect(screen.queryByText('asha-private-name.pdf')).not.toBeInTheDocument()
  expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes('resume'))).toBe(false)
})

test('ticks turn from sent to answered', async () => {
  let finish!: (r: Response) => void
  routes['POST /api/conversations/c1/messages'] = () => new Promise((r) => (finish = r))
  render(<ChatPage />)
  expect(screen.getByText('online')).toBeInTheDocument()
  await send('cost?')
  expect(screen.getByRole('img', { name: 'Sent' })).toBeInTheDocument()
  await waitFor(() => expect(finish).toBeDefined())
  finish(json(ANSWER))
  expect(await screen.findByRole('img', { name: 'Answered' })).toBeInTheDocument()
  expect(screen.queryByRole('img', { name: 'Sent' })).not.toBeInTheDocument()
})

test('a source saved without a quote is a plain label, not a button', async () => {
  routes['POST /api/conversations/c1/messages'] = () => json({ ...ANSWER, sources: [{ id: 'S3.1', title: 'AI FDE Accelerator' }] })
  render(<ChatPage />)
  await send('cost?')
  expect(await screen.findByText('AI FDE Accelerator')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /^Source/ })).not.toBeInTheDocument()
})

test('a job without a gap or a score shows neither', async () => {
  routes['POST /api/conversations/c1/messages'] = () => json({ ...JOBS, jobs: [{ ...JOB, gap: 'None listed', score: null }] })
  render(<ChatPage />)
  await send('jobs')
  const card = await screen.findByRole('listitem')
  expect(card).not.toHaveTextContent('Gap')
  expect(card).not.toHaveTextContent('match')
})
