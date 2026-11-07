import { useEffect, useRef, useState } from 'react'
import type { ChatMessage, ModelSpec } from '../types'

interface Props {
  spec: ModelSpec
  messages: ChatMessage[]
  pending: boolean
  error: string | null
  onSend: (question: string) => void
  onClear: () => void
}

function suggestions(spec: ModelSpec): string[] {
  if (!spec.extractable) return ['Why can this paper not be simulated?', 'What would it take to simulate it?']
  const p = spec.parameters[0]?.name
  const out = ['Explain this model in plain words.']
  if (p) out.push(`What happens if I increase ${p}?`)
  out.push('What do the fixed points tell me?')
  if (spec.validation_targets.length) out.push('Why does each check pass or fail?')
  if (spec.assumptions.length) out.push('Which assumption matters most for the result?')
  return out.slice(0, 4)
}

/** Drawer "Ask" tab: questions answered by Claude using the spec and the numbers on screen. */
export default function AskPanel({ spec, messages, pending, error, onSend, onClear }: Props) {
  const [draft, setDraft] = useState('')
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, pending])

  const send = (q: string) => {
    const text = q.trim()
    if (!text || pending) return
    onSend(text)
    setDraft('')
  }

  return (
    <div className="ask">
      <div className="ask-log">
        {messages.length === 0 && (
          <div className="ask-intro">
            <p className="small muted">
              Ask about this model. Claude sees the extracted spec and the current simulation (your slider values, each
              variable's range, the checks and the fixed points), so you can ask about what is on screen right now. The
              paper itself is not re-sent.
            </p>
            <div className="ask-suggestions">
              {suggestions(spec).map((q) => (
                <button key={q} className="small-btn" onClick={() => send(q)}>
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`bubble bubble-${m.role}`}>
            {m.content}
          </div>
        ))}
        {pending && (
          <div className="bubble bubble-assistant muted">
            <span className="dot pulse" /> thinking...
          </div>
        )}
        {error && <div className="bubble bubble-error">{error}</div>}
        <div ref={endRef} />
      </div>

      <form
        className="ask-input"
        onSubmit={(e) => {
          e.preventDefault()
          send(draft)
        }}
      >
        <textarea
          value={draft}
          maxLength={1000}
          rows={2}
          placeholder="e.g. Why does the attractor collapse when r is small?"
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              send(draft)
            }
          }}
        />
        <div className="ask-actions">
          {messages.length > 0 && (
            <button type="button" className="small-btn" onClick={onClear}>
              Clear
            </button>
          )}
          <button type="submit" className="primary" disabled={pending || !draft.trim()}>
            Ask
          </button>
        </div>
      </form>
    </div>
  )
}
