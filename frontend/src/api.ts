export type Source = { id: string; title: string }
export type Usage = { tokens: number; cost_usd: number }
export type Feedback = 'happy' | 'neutral' | 'not_happy'

export type UserMessage = { id: string; role: 'user'; content: string; created_at: string }
export type Reply = {
  id: string
  role: 'assistant'
  content: string
  created_at: string
  kind: 'answer' | 'refusal' | 'small_talk' | 'off_topic' | 'jobs' | 'error'
  category: string | null
  feedback: Feedback | null
  sources: Source[]
  jobs: unknown[]
  usage: Usage
}
export type Message = UserMessage | Reply
export type ConversationSummary = { id: string; title: string; updated_at: string }
export type Conversation = { id: string; title: string; messages: Message[]; usage: Usage }

/** An error whose message is safe to show to the user. */
export class ApiError extends Error {}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, init)
  } catch {
    throw new ApiError("Couldn't reach the server. Check your connection and try again.")
  }
  if (response.ok) return response.json()
  const detail = await response.json().then((b) => b.detail, () => null)
  throw new ApiError(typeof detail === 'string' ? detail : 'Something went wrong. Please try again.')
}

const post = (body?: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
})

export const listConversations = () => call<ConversationSummary[]>('/conversations')
export const createConversation = () => call<{ id: string }>('/conversations', post())
export const getConversation = (id: string) => call<Conversation>(`/conversations/${id}`)
export const sendMessage = (id: string, text: string, messageId: string) =>
  call<Reply>(`/conversations/${id}/messages`, post({ text, id: messageId }))
