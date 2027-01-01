/** Replies saved before the evening of 1 January have one quote, or none. */
export type Source = { id: string; title: string; quotes?: string[]; quote?: string }
export const quotesOf = (s: Source) => s.quotes ?? (s.quote ? [s.quote] : [])
export type Job = {
  title: string; company: string; location: string; mode: string; experience: string; url: string
  partial?: boolean // scores 45 to 59, shown apart from the strong ones
  relevant?: boolean // picked for the words typed, with no resume to score against
  score: number | null; matched_skills: string[]; gap: string; why: string
}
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
  jobs: Job[]
  usage: Usage
}
export type Message = UserMessage | Reply
export type ConversationSummary = { id: string; title: string; updated_at: string }
export type Conversation = { id: string; title: string; messages: Message[]; usage: Usage }

/** An error whose message is safe to show to the user. */
export class ApiError extends Error {
  status: number
  constructor(message: string, status = 0) {
    super(message)
    this.status = status
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, init)
  } catch {
    throw new ApiError("Couldn't reach the server. Check your connection and try again.")
  }
  if (response.ok) return response.json()
  const detail = await response.json().then((b) => b.detail, () => null)
  throw new ApiError(typeof detail === 'string' ? detail : 'Something went wrong. Please try again.', response.status)
}

const post = (body?: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: body === undefined ? undefined : JSON.stringify(body),
})

export const listConversations = () => call<ConversationSummary[]>('/conversations')
export const createConversation = () => call<{ id: string }>('/conversations', post())
export const getConversation = (id: string) => call<Conversation>(`/conversations/${id}`)
/** The file goes as it is, without its name, which often holds a person's name. */
export const uploadResume = (id: string, file: File, messageId: string) =>
  call<Reply>(`/conversations/${id}/resume?id=${messageId}`, { method: 'POST', headers: { 'content-type': 'application/octet-stream' }, body: file })
export const sendMessage = (id: string, text: string, messageId: string) =>
  call<Reply>(`/conversations/${id}/messages`, post({ text, id: messageId }))

export const sendFeedback = (messageId: string, value: Feedback | null) =>
  call<{ value: Feedback | null }>(`/messages/${messageId}/feedback`, { ...post({ value }), method: 'PUT' })

export type Problem = 'blocked' | 'fallbacks' | 'timeouts' | 'busy'
type Counts = Record<Problem, number>
export type Totals = Counts & { conversations: number; messages: number; tokens: number; cost_usd: number; avg_ms: number }
export type Stage = { provider?: string; stage: string; model: string; calls: number; failed: number; avg_ms: number; tokens: number; cost_usd: number }
/** How many people, or chats, fell into each group. */
export type Mood = Record<Feedback, number>
export type Summary = {
  today: { messages: number; cost_usd: number; avg_ms: number }
  categories: { category: string; count: number }[]
  human_feedback: Mood
  ai_sentiment: Mood
  satisfaction_days: { day: string; human: Mood; ai: Mood }[]
  scoring_cost_usd: number
  scoring: boolean
  totals: Totals
  days: { day: string; messages: number; cost_usd: number }[]
  stages: Stage[]
  reasons: { reason: string; count: number }[]
}
export type TracedChat = Counts & { id: string; title: string; last: string; messages: number; tokens: number; cost_usd: number }
export type Step =
  | {
      type: 'call'; start_ms?: number; stage: string; provider?: string; model: string; status: string; error: string | null; ms: number | null
      input_tokens: number; cached_tokens: number; output_tokens: number; cost_usd: number
    }
  | { type: 'work'; stage: string; start_ms: number; ms: number; ok: boolean; about?: boolean; parts?: [number, number][] }
  | { type: 'switch'; start_ms?: number; stage: string; from_provider?: string | null; from_model: string; to_provider?: string | null; to_model: string | null; reason: string }
export type Quote = { text: string; section_id: string; result: 'passed' | 'failed'; reason: string }
/** quote and section_ids are from before the evening of 1 January, when a reply had one quote. */
export type Check = {
  result: 'passed' | 'blocked' | 'declined'; reason: string; draft: string | null; quotes?: Quote[]; dropped?: string[]; missing?: string[]; retried?: boolean
  quote?: string; section_ids?: string[]
}
export type Budget = {
  budget_usd: number; spent_usd: number; left_usd: number; stop_at_usd: number; stopped: boolean; source: string; checked_at: string | null
  app_usd: number; tests_usd: number | null; eval_runs: number; eval_runs_usd: number
}
export type JobSearch = { keywords: string[]; found: number; ranked: boolean; shown: number; partial?: number; used_resume: boolean }
export type Search = { query: string; by: string; chunks: { id: string; path: string; vector_rank: number | null; keyword_rank: number | null; similarity?: number | null; score?: number | null }[] }
export type Trace = Counts & {
  id: string; at: string; question: string; reply: string; kind: string; category: string | null; feedback?: Feedback | null; sources: Source[]
  route: string | null; sorted_by: string | null; answered_by: string | null; check: Check | null; search?: Search | null; jobs?: JobSearch | null
  ms: number | null; tokens: number; cost_usd: number; steps: Step[]
}
export type EvalResult = {
  id: string; type: string; question: string; outcome: string; problem: string; answer: string; cited: string[]; check: Check | null
}
export type EvalRun = {
  id: string; kind: string; model: string; total: number; passed: number; at: string
  unsupported: number | null; asked_again: number | null; median_ms: number | null; cost_usd: number | null; results?: EvalResult[]
  per_query?: { input: number; cached: number; output: number; cost: number } | null
  searched?: number | null; section_hits?: number | null; fact_hits?: number | null
}

export type Guess = { value: Feedback; reason: string; counted: boolean }
export type TracedConversation = { id: string; title: string; messages: Trace[]; ai_sentiment?: Guess | null }

/** The dashboard needs the passcode first. */
export class SignedOut extends ApiError {}

async function dash<T>(path: string): Promise<T> {
  const response = await fetch(`/api/dashboard${path}`).catch(() => null)
  if (response?.status === 401) throw new SignedOut('Please enter the passcode.')
  if (!response?.ok) throw new ApiError("Couldn't load this. Please try again.")
  return response.json()
}

export const signIn = (passcode: string) => call<unknown>('/dashboard/login', post({ passcode }))
export const signOut = () => call<unknown>('/dashboard/logout', post())
export const getSummary = (days: number) => dash<Summary>(`/summary?days=${days}`)
export const getTracedChats = (days: number, only: string) => dash<TracedChat[]>(`/conversations?days=${days}&only=${only}`)
export const getTraces = (id: string) => dash<TracedConversation>(`/conversations/${id}`)
export const getBudget = () => dash<Budget | null>('/budget')
export const getEvals = () => dash<{ runs: EvalRun[] }>('/evals')
