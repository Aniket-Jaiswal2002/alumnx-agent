import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, test, vi } from 'vitest'
import ChatPage from './ChatPage'

const ANSWER = {
  id: 'a1', role: 'assistant', content: 'It costs ₹20,060 incl. GST.', created_at: '2026-12-31T10:00:00Z',
  kind: 'answer', category: 'programs_fees', feedback: null, jobs: [],
  sources: [{ id: 'S3.1', title: 'AI FDE Accelerator' }], usage: { tokens: 7400, cost_usd: 0.00315 },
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

test('an answer shows its source, tokens and estimated cost', async () => {
  render(<ChatPage />)
  await send('cost?')
  expect(await screen.findByText('Source: AI FDE Accelerator')).toBeInTheDocument()
  expect(screen.getByText('7,400 tokens · est. $0.0032')).toBeInTheDocument()
})

test('a refusal shows no source line', async () => {
  routes['POST /api/conversations/c1/messages'] = () => json(REFUSAL)
  render(<ChatPage />)
  await send('Bangalore office?')
  await screen.findByText(REFUSAL.content)
  expect(screen.queryByText(/^Source/)).not.toBeInTheDocument()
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
