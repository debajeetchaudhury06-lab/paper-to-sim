import { useEffect, useState } from 'react'
import { deleteSession, listSessions, type Session } from '../lib/sessions'

function ago(ms: number): string {
  const min = Math.round((Date.now() - ms) / 60_000)
  if (min < 1) return 'just now'
  if (min < 60) return `${min} min ago`
  if (min < 24 * 60) return `${Math.round(min / 60)} h ago`
  return new Date(ms).toLocaleDateString()
}

const FROM = { pdf: 'paper', json: 'file', example: 'demo', library: 'checked paper' }

/** Home page: what was open before, newest first. Empty when nothing is saved or storage is blocked. */
export default function RecentList({ onOpen }: { onOpen: (id: string) => void }) {
  const [items, setItems] = useState<Session[]>([])
  useEffect(() => {
    listSessions().then(setItems).catch(() => setItems([]))
  }, [])

  if (items.length === 0) return null
  return (
    <section className="recent">
      <h2>Recent</h2>
      <p className="muted small">Saved in this browser only. Use Save file to move one to another device.</p>
      <div className="recent-grid">
        {items.map((s) => (
          <div key={s.id} className="recent-item">
            <button className="quick" onClick={() => onOpen(s.id)}>
              <strong>{s.title}</strong>
              <span className="muted small">
                {FROM[s.source.kind]}
                {s.results && s.results.total > 0 && ` · ${s.results.passed}/${s.results.total} match`}
                {s.pins.length > 0 && ` · ${s.pins.length} pin${s.pins.length > 1 ? 's' : ''}`} · {ago(s.savedAt)}
              </span>
            </button>
            <button
              className="recent-x"
              aria-label={`Delete ${s.title}`}
              title={s.source.kind === 'pdf' ? 'Delete (reading this paper again costs credits)' : 'Delete'}
              onClick={() => {
                if (s.source.kind === 'pdf' && !window.confirm(`Delete "${s.title}"? Reading the paper again costs credits.`)) return
                deleteSession(s.id)
                  .then(() => setItems((xs) => xs.filter((x) => x.id !== s.id)))
                  .catch(() => {})
              }}
            >
              ✕
            </button>
          </div>
        ))}
      </div>
    </section>
  )
}
