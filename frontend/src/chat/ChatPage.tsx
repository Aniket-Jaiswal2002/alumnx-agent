import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError, createConversation, getConversation, listConversations, sendMessage, uploadResume,
  type ConversationSummary, type Message,
} from '../api'
import Composer from './Composer'
import ConversationList, { DashboardLink } from './ConversationList'
import MessageList from './MessageList'

export type Pending = { id: string; text: string; at: string; error: string | null; file?: File }

export const UPLOADED = 'Uploaded a resume' // the server saves the same words
const MAX_BYTES = 5 * 1024 * 1024

const STARTERS = ['What does the AI FDE Accelerator cost?', 'Who teaches the programs?', 'Find AI Engineer jobs']
const explain = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong. Please try again.')

export default function ChatPage() {
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [pending, setPending] = useState<Pending | null>(null)
  const [notice, setNotice] = useState('')
  const [showList, setShowList] = useState(false)
  const [chosen, setChosen] = useState<File | null>(null) // a resume waiting for Send
  // Changes whenever another chat is opened, so late replies can tell they are no longer on screen.
  const view = useRef(0)
  const active = useRef<string | null>(null)
  const picker = useRef<HTMLInputElement>(null)

  const refreshList = useCallback(() => {
    listConversations().then(setConversations, () => {})
  }, [])
  useEffect(refreshList, [refreshList])

  function show(id: string | null) {
    view.current += 1
    active.current = id
    setActiveId(id)
    setMessages([])
    setPending(null)
    setNotice('')
    setChosen(null)
    setShowList(false)
    return view.current
  }

  async function open(id: string) {
    const mine = show(id)
    try {
      const conversation = await getConversation(id)
      if (view.current === mine) setMessages(conversation.messages)
    } catch (e) {
      if (view.current === mine) setNotice(explain(e))
    }
  }

  // Retry passes the same messageId, so the server can tell it already has the message.
  async function send(text: string, messageId: string = crypto.randomUUID(), file?: File) {
    const mine = view.current
    const at = new Date().toISOString()
    setNotice('')
    setPending({ id: messageId, text, at, error: null, file })
    let id = active.current
    try {
      if (!id) {
        id = (await createConversation()).id
        if (view.current === mine) {
          active.current = id
          setActiveId(id)
        }
      }
      const reply = file ? await uploadResume(id, file, messageId) : await sendMessage(id, text, messageId)
      if (view.current === mine) {
        setMessages((m) => [...m, { id: `sent-${reply.id}`, role: 'user', content: text, created_at: at }, reply])
        setPending(null)
      } else if (active.current === id) {
        // The user left and came back while waiting. They may be sending or typing something new, so only the messages change.
        const { messages } = await getConversation(id)
        if (active.current === id) setMessages(messages)
      }
      refreshList()
    } catch (e) {
      if (view.current !== mine) return
      if (file && e instanceof ApiError && [413, 422].includes(e.status)) {
        setPending(null) // the same file would fail again
        setNotice(e.message)
      } else setPending({ id: messageId, text, at, error: explain(e), file })
    }
  }

  function choose(file: File | undefined) {
    if (!file) return
    const tooBig = file.size > MAX_BYTES
    setNotice(tooBig ? 'That file is over 5 MB. Please upload a smaller one.' : '')
    setChosen(tooBig ? null : file)
  }

  function upload(file: File) {
    setChosen(null)
    void send(UPLOADED, undefined, file)
  }

  const waiting = pending !== null && pending.error === null
  const empty = messages.length === 0 && !pending && !activeId

  return (
    <div className={showList ? 'app list-open' : 'app'}>
      <ConversationList conversations={conversations} activeId={activeId} onOpen={open} onNew={() => show(null)}
        starters={empty && !showList ? [] : STARTERS} // the open chat already offers them
        onAsk={(q) => { show(null); void send(q) }} />
      <main className="chat">
        <header className="chat-header">
          <button className="icon back" aria-label="Show chats" onClick={() => setShowList(true)}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 5l-7 7 7 7" /></svg>
          </button>
          <img className="avatar" src="/icon.svg" alt="" />
          <div>
            <h1>Alumnx Assistant</h1>
            <p>{waiting ? 'typing…' : 'online'}</p>
          </div>
          <DashboardLink />
        </header>
        <MessageList messages={messages} pending={pending} onRetry={() => pending && send(pending.text, pending.id, pending.file)} onAskAgain={(text) => send(text)}>
          {empty && (
            <section className="welcome">
              <h2>Ask me about Alumnx AI Labs</h2>
              <p>Answers come from the Alumnx knowledge base, and each one shows its source.</p>
              {STARTERS.map((q) => (
                <button key={q} onClick={() => send(q)}>{q}</button>
              ))}
              <button onClick={() => picker.current?.click()}>Upload my resume and find jobs</button>
            </section>
          )}
          {notice && <p className="notice" role="alert">{notice}</p>}
        </MessageList>
        <Composer key={view.current} waiting={waiting} onSend={(text) => send(text)} onUpload={() => picker.current?.click()}
          file={chosen} onSendFile={upload} onRemoveFile={() => setChosen(null)} />
        <input
          ref={picker} type="file" hidden aria-label="Resume file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={(e) => { choose(e.target.files?.[0]); e.target.value = '' }}
        />
      </main>
    </div>
  )
}
