import { useEffect, useRef, useState } from 'react'
import { getConversation, type ConversationSummary } from '../api'

export type Preview = { at: string; text: string; jobs: boolean }

const NEWEST = 20 // each one is a request, so older chats show only their title
const AT_ONCE = 3

/** The last message of the newest chats. The list from the server has only titles and times. */
export function usePreviews(conversations: ConversationSummary[]) {
  const [previews, setPreviews] = useState<Record<string, Preview>>({})
  const asked = useRef(new Map<string, string>()) // chat → the updated_at it was read for

  useEffect(() => {
    const queue = conversations.slice(0, NEWEST).filter((c) => asked.current.get(c.id) !== c.updated_at)
    for (const c of queue) asked.current.set(c.id, c.updated_at)
    const work = async () => {
      for (let c = queue.shift(); c; c = queue.shift()) {
        const { id, updated_at } = c
        try {
          const { messages } = await getConversation(id)
          const last = messages.at(-1)
          if (!last || asked.current.get(id) !== updated_at) continue // a newer read is on its way
          const text = `${last.role === 'user' ? 'You: ' : ''}${last.content}`.replace(/\s+/g, ' ').slice(0, 140)
          const jobs = messages.some((m) => m.role === 'assistant' && m.jobs.length > 0)
          setPreviews((p) => ({ ...p, [id]: { at: updated_at, text, jobs } }))
        } catch {
          // The title is enough.
        }
      }
    }
    for (let i = 0; i < AT_ONCE; i++) void work()
  }, [conversations])

  return previews
}
