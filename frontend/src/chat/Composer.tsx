import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'

const MAX_CHARS = 2000

export default function Composer({ waiting, onSend, onUpload }: { waiting: boolean; onSend: (text: string) => void; onUpload: () => void }) {
  const [text, setText] = useState('')
  const box = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    if (!box.current) return
    box.current.style.height = 'auto'
    box.current.style.height = `${box.current.scrollHeight}px`
  }, [text])

  function submit(e?: FormEvent) {
    e?.preventDefault()
    if (waiting || !text.trim()) return
    onSend(text.trim())
    setText('')
  }

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      submit()
    }
  }

  return (
    <form className="composer" onSubmit={submit}>
      <button type="button" className="icon" aria-label="Upload resume" title="Upload your resume (PDF or Word)" disabled={waiting} onClick={onUpload}>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M20 11.5l-8 8a5 5 0 01-7-7l8.5-8.5a3.3 3.3 0 014.7 4.7l-8.500 8.500a1.700 1.700 0 01-2.400-2.400l7.800-7.800" />
        </svg>
      </button>
      <textarea
        ref={box} rows={1} value={text} maxLength={MAX_CHARS} aria-label="Message" placeholder="Type a message"
        onChange={(e) => setText(e.target.value)} onKeyDown={onKeyDown}
      />
      <button type="submit" className="icon send" aria-label="Send" disabled={waiting}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12l16-8-5 16-3.500-6.500L4 12z" /></svg>
      </button>
      <p className="privacy">Resumes: contact details are removed, then an AI reads the rest. Alumnx can see what the AI is sent. We keep only your skills and experience.</p>
    </form>
  )
}
