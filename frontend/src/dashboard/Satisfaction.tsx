import type { Mood, Summary } from '../api'
import { dayName, fillDays, shortDay } from './words'

const ORDER = ['happy', 'neutral', 'not_happy'] as const
const PX = 110
const none: Mood = { happy: 0, neutral: 0, not_happy: 0 }
const total = (m: Mood) => m.happy + m.neutral + m.not_happy
const words = (m: Mood) => `${m.happy} happy, ${m.neutral} neutral, ${m.not_happy} not happy`

/** Two columns a day: what people pressed, and what the AI judged. They share a scale but are never stacked together. */
export default function Satisfaction({ data, days }: { data: Summary['satisfaction_days']; days: number }) {
  const filled = fillDays(data, days, (day) => ({ day, human: none, ai: none }))
  const top = Math.max(1, ...filled.flatMap((d) => [total(d.human), total(d.ai)]))
  return (
    <>
      <div className="legend" aria-hidden="true">
        {(['human', 'ai'] as const).map((who) => (
          <p key={who} className={who}><b>{who === 'human' ? 'Human provided' : 'AI evaluated'}</b>
            <span><i className="happy" />Happy</span><span><i className="neutral" />Neutral</span><span><i className="not_happy" />Not happy</span></p>
        ))}
      </div>
      <ul className={filled.length > 14 ? 'columns moods many' : 'columns moods'} aria-label="Satisfaction per day">
        {filled.map((d) => {
          const tip = `${dayName(d.day)}. Human provided: ${words(d.human)}. AI evaluated: ${words(d.ai)}.`
          return (
            <li key={d.day} tabIndex={0} aria-label={tip}>
              <span className="tip" aria-hidden="true">{tip}</span>
              <div className="sides" aria-hidden="true">
                {(['human', 'ai'] as const).map((who) => (
                  <span key={who} className={`side ${who}`}>
                    {filled.length <= 8 && total(d[who]) > 0 && <b>{total(d[who])}</b>}
                    {[...ORDER].reverse().map((k) => d[who][k] > 0 && <i key={k} className={k} style={{ height: `${(d[who][k] / top) * PX}px` }} />)}
                  </span>
                ))}
              </div>
              <span className="x" aria-hidden="true">{shortDay(d.day)}</span>
            </li>
          )
        })}
      </ul>
    </>
  )
}
