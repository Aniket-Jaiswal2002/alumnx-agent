import type { ConversationSummary } from '../api'

type Props = {
  conversations: ConversationSummary[]
  activeId: string | null
  onOpen: (id: string) => void
  onNew: () => void
}

function when(iso: string) {
  const date = new Date(iso)
  const today = date.toDateString() === new Date().toDateString()
  return today
    ? date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
    : date.toLocaleDateString([], { day: 'numeric', month: 'short' })
}

export default function ConversationList({ conversations, activeId, onOpen, onNew }: Props) {
  return (
    <nav className="sidebar" aria-label="Chats">
      <header>
        <h2>Chats</h2>
        <button className="icon" aria-label="New chat" title="New chat" onClick={onNew}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
        </button>
      </header>
      {conversations.length === 0 && <p className="hint">Your chats will be saved here on this browser.</p>}
      <ul>
        {conversations.map((c) => (
          <li key={c.id}>
            <button aria-current={c.id === activeId || undefined} onClick={() => onOpen(c.id)}>
              <svg className="kind" viewBox="0 0 24 24" aria-hidden="true"><path d={c.title === 'Uploaded a resume' ? 'M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5' : 'M4 5h16v11H10l-5 4v-4H4z'} /></svg>
              <span className="title">{c.title}</span>
              <time dateTime={c.updated_at}>{when(c.updated_at)}</time>
            </button>
          </li>
        ))}
      </ul>
      <a className="to-dashboard" href="/dashboard">Dashboard</a>
    </nav>
  )
}
