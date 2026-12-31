import { useState } from 'react'
import { sendFeedback, type Feedback } from '../api'

const CHOICES: { value: Feedback; label: string; mouth: string }[] = [
  { value: 'happy', label: 'Happy', mouth: 'M8 14.2c1 1.6 2.400 2.300 4 2.300s3-.7 4-2.300' },
  { value: 'neutral', label: 'Neutral', mouth: 'M8.500 15.300h7' },
  { value: 'not_happy', label: 'Not happy', mouth: 'M8 16.500c1-1.600 2.400-2.300 4-2.300s3 .7 4 2.300' },
]

/** What a person thought of one reply. Pressing the same button again takes it back. */
export default function FeedbackBar({ messageId, given }: { messageId: string; given: Feedback | null }) {
  const [value, setValue] = useState(given)
  const [saving, setSaving] = useState(false)
  const [failed, setFailed] = useState(false)

  async function choose(next: Feedback | null) {
    const before = value
    setValue(next)
    setSaving(true)
    setFailed(false)
    try {
      await sendFeedback(messageId, next)
    } catch {
      setValue(before)
      setFailed(true)
    }
    setSaving(false)
  }

  return (
    <div className="feedback" role="group" aria-label="Was this helpful?">
      {CHOICES.map((c) => (
        <button key={c.value} className={c.value} aria-pressed={value === c.value} aria-disabled={saving} onClick={() => !saving && choose(value === c.value ? null : c.value)}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d={c.mouth} /><path d="M9 9.500v.4M15 9.500v.4" /></svg>
          {c.label}
        </button>
      ))}
      {failed && <span role="alert">Couldn't save that. Please try again.</span>}
    </div>
  )
}
