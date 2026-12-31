import { useEffect, useState } from 'react'
import { listLibrary } from '../api'
import type { LibraryInfo } from '../types'

/** Home page: papers compared with their model by hand. Nothing is shown while the library is empty. */
export default function LibraryList({ onOpen }: { onOpen: (id: string) => void }) {
  const [items, setItems] = useState<LibraryInfo[]>([])
  useEffect(() => {
    listLibrary().then(setItems).catch(() => setItems([]))
  }, [])

  if (items.length === 0) return null
  return (
    <section className="recent">
      <h2>Checked papers</h2>
      <p className="muted small">
        A person compared each model with its paper. A score below full means the paper&apos;s own numbers do not all come out.
      </p>
      <div className="recent-grid">
        {items.map((p) => (
          <button key={p.id} className="quick" onClick={() => onOpen(p.id)} title={p.note || undefined}>
            <strong>{p.title}</strong>
            <span className="muted small">
              {[p.byline, p.extractable ? (p.total > 0 ? `${p.passed}/${p.total} match` : 'nothing to check') : 'no model to simulate'].filter(Boolean).join(' · ')}
            </span>
          </button>
        ))}
      </div>
    </section>
  )
}
