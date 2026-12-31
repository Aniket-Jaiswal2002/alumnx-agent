import { useEffect, useRef, type ReactNode } from 'react'
import type { Message, Reply } from '../api'
import { UPLOADED, type Pending } from './ChatPage'
import FeedbackBar from './FeedbackBar'
import JobCard from './JobCard'

const LINK = /(https?:\/\/[^\s)]+[^\s).,]|[\w.+-]+@[\w-]+\.[\w.]*\w)/g

function withLinks(text: string) {
  return text.split(LINK).map((part, i) =>
    i % 2 === 0 ? part : (
      <a key={i} href={part.startsWith('http') ? part : `mailto:${part}`} target="_blank" rel="noreferrer">{part}</a>
    ),
  )
}

const Time = ({ at }: { at: string }) => (
  <time dateTime={at}>{new Date(at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}</time>
)

function ReplyBubble({ reply }: { reply: Reply }) {
  const { sources, usage } = reply
  return (
    <article className="bubble in">
      <p>{withLinks(reply.content)}</p>
      {reply.jobs.length > 0 && <ul className="jobs" aria-label="Jobs">{reply.jobs.map((j) => <JobCard key={j.url} job={j} />)}</ul>}
      {sources.length > 0 && (
        <p className="source">{sources.length > 1 ? 'Sources' : 'Source'}: {sources.map((s) => s.title).join(', ')}</p>
      )}
      <footer>
        {usage.tokens > 0 && (
          <span>{`${usage.tokens.toLocaleString('en-IN')} tokens · est. $${usage.cost_usd.toFixed(4)}`}</span>
        )}
        <Time at={reply.created_at} />
      </footer>
      {reply.kind !== 'error' && <FeedbackBar messageId={reply.id} given={reply.feedback} />}
    </article>
  )
}

type Props = { messages: Message[]; pending: Pending | null; onRetry: () => void; onAskAgain: (text: string) => void; children?: ReactNode }

export default function MessageList({ messages, pending, onRetry, onAskAgain, children }: Props) {
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const reply = messages.at(-1)
    // A list of jobs is longer than the screen, and the best one is at its top.
    if (!pending && reply?.role === 'assistant' && reply.jobs.length > 0) end.current?.previousElementSibling?.scrollIntoView({ block: 'start' })
    else end.current?.scrollIntoView({ block: 'end' })
  }, [messages, pending])

  const last = messages.at(-1)
  const question = messages.at(-2)
  const askAgain = !pending && last?.role === 'assistant' && last.kind === 'error' && question?.role === 'user' && question.content !== UPLOADED

  return (
    <div className="messages" role="log" aria-label="Messages" tabIndex={0}>
      {children}
      {messages.map((m) =>
        m.role === 'assistant' ? <ReplyBubble key={m.id} reply={m} /> : (
          <article key={m.id} className="bubble out">
            <p>{m.content}</p>
            <footer><Time at={m.created_at} /></footer>
          </article>
        ),
      )}
      {askAgain && <button className="again" onClick={() => onAskAgain(question.content)}>Ask again</button>}
      {pending && (
        <article className="bubble out">
          <p>{pending.text}</p>
          <footer><Time at={pending.at} /></footer>
        </article>
      )}
      {pending?.error && (
        <div className="failed" role="alert">
          <span>{pending.error}</span>
          <button onClick={onRetry}>Retry</button>
        </div>
      )}
      {pending && !pending.error && (
        <div className="bubble in dots" aria-hidden="true"><i /><i /><i /></div>
      )}
      <div ref={end} />
    </div>
  )
}
