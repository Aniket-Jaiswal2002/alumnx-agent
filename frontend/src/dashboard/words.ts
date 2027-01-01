// Plain words for the codes the server stores.
export const REASONS: Record<string, string> = {
  timeout: 'took too long to answer, or had just timed out',
  overloaded: 'the provider said it was overloaded',
  rate_limited: 'the provider said we were asking too fast',
  minute_limit: 'its per-minute limit was reached',
  daily_limit: 'its daily limit was reached',
  bad_output: 'it replied in the wrong format',
  error: 'it returned an error',
  budget: 'the key reached the share of its monthly budget we allow',
}
export const CHECKS: Record<string, string> = {
  quote_found: 'the quote is in the cited section, word for word',
  quote_found_nearby: 'the quote is word for word in the section above or below the cited one',
  no_quote: 'the model gave no quote',
  quote_too_short: 'part of the quote is too short to prove anything',
  no_such_section: 'the model named a section it was not shown',
  quote_not_found: 'the quote is not in the cited section',
  figure_not_quoted: 'a price, date or number in the answer is in none of its quotes, and the rest did not answer the question',
  claims_dropped: 'every quote is word for word in its section. A claim with a figure no quote holds was taken out',
  unproven_no: 'the answer says no, but the quote doesn’t: the knowledge base just doesn’t mention it',
  not_in_knowledge_base: 'the model said the knowledge base does not cover this',
}
export const ROUTES: Record<string, string> = {
  kb: 'Knowledge base question', jobs: 'Job search', small_talk: 'Small talk', off_topic: 'Off topic',
}
export const STAGES: Record<string, string> = { classify: 'Sort and rewrite the message', embed: 'Embed the question', answer: 'Write the answer', resume_extract: 'Read the resume', rerank: 'Rank the jobs',
  job_board: 'Search Alumnx Jobs (MCP)', kb_search: 'Search the knowledge base', check: 'Check the quotes', between: 'Between steps',
}
export const WORK: Record<string, string> = {
  job_board: 'All searches over one connection', kb_search: 'Vector and keyword search in Postgres', check: 'Is each one word for word in its section, and is every figure in one?',
  between: 'Limit checks, saving and logging',
}
export const CATEGORIES: Record<string, string> = {
  programs_fees: 'Programs and fees', schedule_curriculum: 'Schedule and curriculum', founder_company: 'Founder and company', career_advice: 'Career advice',
  success_stories: 'Success stories', talent_hunt: 'Talent hunt', jobs: 'Jobs', other: 'Other',
}
export const MOODS: Record<string, string> = { happy: 'Happy', neutral: 'Neutral', not_happy: 'Not happy' }
export const OUTCOMES: Record<string, string> = {
  wrong: 'Wrong or incomplete', refused: 'Refused, but the answer exists', unsupported: 'Not supported by the knowledge base', no_reply: 'No reply',
}
export const say = (words: Record<string, string>, code: string | null) => (code ? (words[code] ?? code) : '–')

export const seconds = (ms: number | null) => (ms === null ? '–' : `${(ms / 1000).toFixed(1)} s`)
export const usd = (n: number | null) => (n === null ? '–' : `$${n.toFixed(4)}`)
export const count = (n: number) => n.toLocaleString('en-IN')
export const when = (iso: string) =>
  new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' })
export const model = (name: string) => name.replace('openai/', '')
// "gemini" is a key used until 31 Dec 2026. Older messages still show it.
const KEYS: Record<string, string> = { alumnx: 'Alumnx key', gemini: 'own Gemini key, retired 31 Dec', groq: 'Groq key' }
/** The model and whose key paid for it. */
export const source = (name: string, provider?: string | null) => model(name) + (provider && KEYS[provider] ? ` (${KEYS[provider]})` : '')

// Days are "2026-12-31", already in Indian time.
const date = (day: string) => new Date(`${day}T00:00:00Z`)
export const dayName = (day: string) => date(day).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: 'UTC' })
export const shortDay = (day: string) => `${+day.slice(8)}/${+day.slice(5, 7)}`

/** Every day since the first one with data, so a quiet day shows as a gap and not as if it never happened. */
export function fillDays<T extends { day: string }>(data: T[], days: number, empty: (day: string) => T): T[] {
  const byDay = new Map(data.map((d) => [d.day, d]))
  const first = [...byDay.keys()].sort()[0] ?? ''
  for (let back = 0; back < days; back++) {
    const day = new Date(Date.now() - back * 864e5).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })
    if (day > first && !byDay.has(day)) byDay.set(day, empty(day))
  }
  return [...byDay.values()].sort((a, b) => a.day.localeCompare(b.day))
}
