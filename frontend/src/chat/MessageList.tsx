import { Fragment, useEffect, useRef, type ReactNode } from 'react'
import type { Message, Reply } from '../api'
import { UPLOADED, type Pending } from './ChatPage'
import FeedbackBar from './FeedbackBar'
import JobCard from './JobCard'
import Sources from './Sources'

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

/** One tick once it is on its way, two when it has been answered. */
const Ticks = ({ answered }: { answered: boolean }) => (
  <svg className={answered ? 'ticks answered' : 'ticks'} viewBox="0 0 20 12" role="img" aria-label={answered ? 'Answered' : 'Sent'}>
    <path d={answered ? 'M1 6.500l3.500 3.500L12 2M8.500 9.500l.5.500L16.500 2' : 'M4 6.500l3.500 3.500L15 2'} />
  </svg>
)

function day(iso: string) {
  const date = new Date(iso)
  const daysAgo = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(iso).setHours(0, 0, 0, 0)) / 864e5)
  return daysAgo === 0 ? 'Today' : daysAgo === 1 ? 'Yesterday' : date.toLocaleDateString([], { day: 'numeric', month: 'long', year: 'numeric' })
}

function Asked({ text, at, answered }: { text: string; at: string; answered: boolean | null }) {
  return (
    <article className={text === UPLOADED ? 'bubble out file' : 'bubble out'}>
      {text === UPLOADED && <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5" /></svg>}
      <p>{text}</p>
      <footer><Time at={at} />{answered !== null && <Ticks answered={answered} />}</footer>
    </article>
  )
}

function ReplyBubble({ reply }: { reply: Reply }) {
  const { usage } = reply
  const strong = reply.jobs.filter((j) => !j.partial)
  const partial = reply.jobs.filter((j) => j.partial)
  return (
    <article className="bubble in">
      <p>{withLinks(reply.content)}</p>
      {strong.length > 0 && <ul className="jobs" aria-label="Jobs">{strong.map((j) => <JobCard key={j.url} job={j} />)}</ul>}
      {partial.length > 0 && (
        <details className="partials">
          <summary>Show partial matches ({partial.length})</summary>
          <ul className="jobs" aria-label="Partial matches">{partial.map((j) => <JobCard key={j.url} job={j} />)}</ul>
        </details>
      )}
      <Sources sources={reply.sources} />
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
      {messages.map((m, i) => (
        <Fragment key={m.id}>
          {day(m.created_at) !== (i > 0 && day(messages[i - 1].created_at)) && <p className="day">{day(m.created_at)}</p>}
          {m.role === 'assistant' ? <ReplyBubble reply={m} /> : <Asked text={m.content} at={m.created_at} answered={messages[i + 1]?.role === 'assistant'} />}
        </Fragment>
      ))}
      {askAgain && <button className="again" onClick={() => onAskAgain(question.content)}>Ask again</button>}
      {pending && (
        <Asked text={pending.text} at={pending.at} answered={pending.error ? null : false} />
      )}
      {pending?.error && (
        <div className="failed" role="alert">
          <span>{pending.error}</span>
          <button onClick={onRetry}>Retry</button>
        </div>
      )}
      {pending && !pending.error && (
        <div className="bubble in dots" aria-hidden="true"><i /><i /><i />{pending.file && <span>Reading your resume</span>}</div>
      )}
      <div ref={end} />
    </div>
  )
}
