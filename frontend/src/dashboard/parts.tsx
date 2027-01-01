import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { SignedOut } from '../api'

const AGAIN_MS = 3000

/** Load data, and reload when `key` changes. While `unfinished` says so, load it again quietly every few seconds. */
export function useLoad<T>(load: () => Promise<T>, key: string, onSignedOut: () => void, unfinished?: (data: T) => boolean) {
  const [state, setState] = useState<{ key: string; data?: T; error?: string }>({ key: '' })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(load, [key])
  useEffect(() => {
    let current = true
    let timer: ReturnType<typeof setTimeout> | undefined
    const load = () => run().then(
      (data) => {
        if (!current) return
        setState({ key, data })
        if (unfinished?.(data)) timer = setTimeout(load, AGAIN_MS)
      },
      (e) => {
        if (!current) return
        if (e instanceof SignedOut) onSignedOut()
        else setState({ key, error: e.message })
      },
    )
    load()
    return () => {
      current = false
      clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run, key, onSignedOut])
  return state.key === key ? state : { key }
}

export function Loaded<T>({ state, children }: { state: { data?: T; error?: string }; children: (data: T) => ReactNode }) {
  if (state.error) return <p className="note" role="alert">{state.error}</p>
  if (!state.data) return <p className="note">Loading…</p>
  return children(state.data)
}

const MARKS = { good: '✓', bad: '✕', warn: '!', plain: '–' }
export const Badge = ({ tone, children }: { tone: keyof typeof MARKS; children: ReactNode }) => (
  <span className={`badge ${tone}`}><i aria-hidden="true">{MARKS[tone]}</i>{children}</span>
)

type Column = { key: string; label: string; value: number; tip: string; cap?: string }
/** One series of columns. The value sits on each cap while there is room, and always in the tooltip. */
export function Columns({ data, max, name }: { data: Column[]; max?: number; name: string }) {
  const top = (max ?? Math.max(...data.map((d) => d.value))) || 1
  return (
    <ul className={data.length > 14 ? 'columns many' : 'columns'} aria-label={name}>
      {data.map((d) => (
        <li key={d.key} tabIndex={0} aria-label={d.tip}>
          <span className="tip" aria-hidden="true">{d.tip}</span>
          <span className="cap" aria-hidden="true">{data.length <= 14 ? (d.cap ?? d.value) : ''}</span>
          <span className="bar" style={{ height: `${(d.value / top) * 120}px` }} />
          <span className="x" aria-hidden="true">{d.label}</span>
        </li>
      ))}
    </ul>
  )
}

/** Named rows with a bar each. The count and share are always written out, so nothing depends on colour or length. */
export function Bars({ rows, unit, shares = true }: { rows: { name: string; value: number }[]; unit: string; shares?: boolean }) {
  const total = rows.reduce((sum, r) => sum + r.value, 0)
  return (
    <ul className="bars">
      {rows.map((r) => {
        const share = total ? Math.round((r.value / total) * 100) : 0
        return (
          <li key={r.name} aria-label={`${r.name}: ${r.value} of ${total} ${unit}${shares ? `, ${share}%` : ''}`}>
            <span>{r.name}</span><span className="track"><i style={{ width: `${share}%` }} /></span><b>{r.value}</b><small>{shares && `${share}%`}</small>
          </li>
        )
      })}
    </ul>
  )
}
