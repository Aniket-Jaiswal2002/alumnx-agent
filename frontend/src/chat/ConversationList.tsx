import { useState } from 'react'
import type { ConversationSummary } from '../api'
import { usePreviews } from './usePreviews'

type Props = {
  conversations: ConversationSummary[]
  activeId: string | null
  starters: string[] // offered while there are few chats
  onOpen: (id: string) => void
  onNew: () => void
  onAsk: (question: string) => void
}

const FEW = 2
const WORTH_SEARCHING = 5

function when(iso: string) {
  const date = new Date(iso)
  const today = date.toDateString() === new Date().toDateString()
  return today
    ? date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
    : date.toLocaleDateString([], { day: 'numeric', month: 'short' })
}

export const DashboardLink = () => (
  <a className="icon" href="/dashboard" aria-label="Dashboard" title="Dashboard">
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 20v-7M12 20V4M19 20v-10" /></svg>
  </a>
)

export default function ConversationList({ conversations, activeId, starters, onOpen, onNew, onAsk }: Props) {
  const previews = usePreviews(conversations)
  const [search, setSearch] = useState('')
  const searchable = conversations.length >= WORTH_SEARCHING
  const wanted = searchable ? search.trim().toLowerCase() : ''
  const shown = conversations.filter((c) => `${c.title} ${previews[c.id]?.text ?? ''}`.toLowerCase().includes(wanted))
  return (
    <nav className="sidebar" aria-label="Chats">
      <header>
        <h2>Chats</h2>
        <button className="icon" aria-label="New chat" title="New chat" onClick={onNew}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
        </button>
        <span className="only-phone"><DashboardLink /></span>
      </header>
      {searchable && (
        <label className="search">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.500" /><path d="M16 16l4.500 4.500" /></svg>
          <input type="search" aria-label="Search chats" placeholder="Search chats" value={search} onChange={(e) => setSearch(e.target.value)} />
        </label>
      )}
      <div className="rows">
        <ul>
          {shown.map((c) => {
            const last = previews[c.id]
            return (
              <li key={c.id}>
                <button aria-current={c.id === activeId || undefined} onClick={() => onOpen(c.id)}>
                  <img className="avatar" src="/icon.svg" alt="" />
                  <span className="title">{c.title}</span>
                  <time dateTime={c.updated_at}>{when(c.updated_at)}</time>
                  <span className="preview">{last?.text}</span>
                  {last?.jobs && <svg className="briefcase" viewBox="0 0 24 24" role="img" aria-label="Has job results"><path d="M4 8h16v11H4zM9 8V5h6v3M4 13h16" /></svg>}
                </button>
              </li>
            )
          })}
        </ul>
        {wanted && shown.length === 0 && <p className="hint">No chats match “{search.trim()}”.</p>}
        {conversations.length <= FEW && starters.length > 0 && (
          <section className="starters">
            <h3>{conversations.length === 0 ? 'No chats yet' : 'Try asking'}</h3>
            {conversations.length === 0 && <p>Only this browser can see your chats. Start with one of these:</p>}
            {starters.map((q) => <button key={q} onClick={() => onAsk(q)}>{q}</button>)}
          </section>
        )}
      </div>
    </nav>
  )
}
