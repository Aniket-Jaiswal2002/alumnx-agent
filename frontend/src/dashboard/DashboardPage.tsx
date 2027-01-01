import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ApiError, signIn, signOut } from '../api'
import Accuracy from './Accuracy'
import Conversations from './Conversations'
import Health from './Health'
import './dashboard.css'

const TABS = { health: 'Health', conversations: 'Conversations', accuracy: 'Accuracy' }
type Tab = keyof typeof TABS

/** The view lives in the address, so Back works and a trace can be linked: #conversations/blocked/<id> */
function read() {
  const [tab, only = '', id = ''] = location.hash.slice(1).split('/')
  return { tab: (tab in TABS ? tab : 'health') as Tab, only, id }
}
const go = (tab: Tab, only = '', id = '') => {
  location.hash = tab === 'conversations' ? `${tab}/${only}/${id}` : tab
}

function SignIn({ onDone }: { onDone: () => void }) {
  const [error, setError] = useState('')
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    try {
      await signIn(String(new FormData(e.currentTarget).get('passcode')))
      onDone()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Something went wrong. Please try again.')
    }
  }
  return (
    <form className="card signin" onSubmit={submit}>
      <h1>Staff only</h1>
      <p>This dashboard is for the Alumnx team. Enter the staff passcode.</p>
      <label htmlFor="passcode">Passcode</label>
      <input id="passcode" name="passcode" type="password" autoComplete="current-password" required autoFocus />
      {error && <p role="alert">{error}</p>}
      <button>Open dashboard</button>
      <a href="/">Looking for the chat? Go to the assistant</a>
    </form>
  )
}

export default function DashboardPage() {
  const [view, setView] = useState(read)
  const [days, setDays] = useState(7)
  const [locked, setLocked] = useState(false)
  useEffect(() => { document.title = 'Alumnx staff dashboard' }, [])
  useEffect(() => {
    const update = () => setView(read())
    addEventListener('hashchange', update)
    return () => removeEventListener('hashchange', update)
  }, [])
  const [stuck, setStuck] = useState(false)
  const onSignedOut = useCallback(() => setLocked(true), [])
  async function logOut() {
    try {
      await signOut()
      setStuck(false)
      setLocked(true)
    } catch {
      setStuck(true)
    }
  }

  if (locked) return <div className="dash"><SignIn onDone={() => setLocked(false)} /></div>
  return (
    <div className="dash">
      <header>
        <h1>Alumnx staff dashboard</h1>
        <nav>{(Object.keys(TABS) as Tab[]).map((t) => (
          <a key={t} href={`#${t}`} aria-current={view.tab === t ? 'page' : undefined}>{TABS[t]}</a>
        ))}</nav>
        {view.tab !== 'accuracy' && (
          <select aria-label="Period" value={days} onChange={(e) => setDays(+e.target.value)}>
            <option value={1}>Last 24 hours</option><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option>
          </select>
        )}
        <a className="tochat" href="/">Open chat</a>
        <button className="logout" onClick={logOut}>Log out</button>
      </header>
      <main>
        {stuck && <p role="alert">You're still logged in. Please try Log out again.</p>}
        {view.tab === 'health' && <Health days={days} onProblem={(p) => go('conversations', p)} onAccuracy={() => go('accuracy')} onSignedOut={onSignedOut} />}
        {view.tab === 'conversations' && (
          <Conversations days={days} only={view.only} id={view.id} onSignedOut={onSignedOut}
            onOnly={(only) => go('conversations', only)} onOpen={(id) => go('conversations', view.only, id)} />
        )}
        {view.tab === 'accuracy' && <Accuracy onSignedOut={onSignedOut} />}
      </main>
    </div>
  )
}
