import { useEffect, useRef } from 'react'
import type { EvalRun } from '../api'
import { when } from './words'

const TICKS = [100, 50, 0]

/** One bar per test run, oldest first. Dev and held-out runs share the scale and differ in colour, and every bar carries its score. */
export default function History({ runs, name }: { runs: EvalRun[]; name: string }) {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => { if (box.current) box.current.scrollLeft = box.current.scrollWidth }, [runs.length]) // on a phone, the newest first
  const sorted = [...runs].sort((a, b) => a.at.localeCompare(b.at))
  const day = (r?: EvalRun) => r && when(r.at).split(',')[0]
  const mixed = runs.some((r) => r.kind === 'kb_held_out')
  return (
    <>
      {mixed && <p className="key"><span><i />Dev set</span><span><i className="held-out" />Held-out set</span></p>}
      <div className="history">
        <div className="axis" aria-hidden="true">{TICKS.map((t) => <span key={t}>{t}%</span>)}</div>
        <div className="plot" ref={box}>
          <ul aria-label={`${name}, oldest first`}>
            {sorted.map((r, i) => {
              const text = `${mixed ? (r.kind === 'kb_held_out' ? 'Held-out set, ' : 'Dev set, ') : ''}${when(r.at)}: ${r.passed} of ${r.total}, ${r.unsupported} unsupported`
              return (
                <li key={r.id} className={r.kind === 'kb_held_out' ? 'held-out' : ''} aria-label={text} title={text}>
                  <div aria-hidden="true"><span className="cap">{r.passed}/{r.total}</span><span className="bar" style={{ height: `${(100 * r.passed) / r.total}%` }} /></div>
                  <small aria-hidden="true">{day(r) !== day(sorted[i - 1]) ? day(r) : ''}</small>
                </li>
              )
            })}
          </ul>
        </div>
      </div>
    </>
  )
}
