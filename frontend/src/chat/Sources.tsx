import { useId, useState } from 'react'
import { quotesOf, type Source } from '../api'

const Page = () => <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5" /></svg>

/** Small chips. One with checked quotes opens to show all of them. */
export default function Sources({ sources }: { sources: Source[] }) {
  const [open, setOpen] = useState<string | null>(null)
  const id = useId()
  const shown = sources.find((s) => s.id === open)
  if (sources.length === 0) return null
  return (
    <div className="sources">
      <div className="chips">
        {sources.map((s) => quotesOf(s).length ? (
          <button key={s.id} aria-label={`Source: ${s.title}`} aria-expanded={open === s.id} aria-controls={id} onClick={() => setOpen(open === s.id ? null : s.id)}>
            <Page /><span>{s.title}</span><svg className="chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 10l5 5 5-5" /></svg>
          </button>
        ) : <span key={s.id} className="chip"><Page /><span>{s.title}</span></span>)}
      </div>
      <div id={id}>
        {shown && <figure>{quotesOf(shown).map((q) => <blockquote key={q}>{q}</blockquote>)}<figcaption>From the Alumnx knowledge base, section {shown.id.replace('S', '')}</figcaption></figure>}
      </div>
    </div>
  )
}
