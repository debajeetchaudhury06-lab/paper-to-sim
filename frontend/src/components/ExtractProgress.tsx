import { useEffect, useState } from 'react'

interface Props {
  fileName: string
  startedAt: number
  onCancel: () => void
}

// The API call is a single request, so these stages are paced by elapsed time,
// not reported by the server. The elapsed counter is the honest part.
const STAGES: { after: number; label: string }[] = [
  { after: 0, label: 'Uploading' },
  { after: 3, label: 'Claude is reading the paper' },
  { after: 25, label: 'Building the model spec' },
  { after: 50, label: 'Validating; Claude fixes anything that fails' },
  { after: 90, label: 'Taking longer than usual (long paper or a repair round)' },
]

/** Slim banner under the top bar, so the current model stays visible while a new one extracts. */
export default function ExtractProgress({ fileName, startedAt, onCancel }: Props) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(id)
  }, [])

  const elapsed = Math.max(0, Math.floor((now - startedAt) / 1000))
  const current = STAGES.filter((s) => elapsed >= s.after).length - 1
  const visible = STAGES.slice(0, Math.max(4, current + 1))
  const progress = Math.min(0.95, elapsed / 75) // never claims "done" before it is

  return (
    <div className="extract-banner">
      <div className="extract-bar" style={{ width: `${progress * 100}%` }} />
      <div className="extract-content">
        <span className="dot pulse" />
        <strong className="extract-file">{fileName}</strong>
        <ol className="stages">
          {visible.map((s, i) => (
            <li key={s.label} className={i < current ? 'done' : i === current ? 'active' : ''}>
              {s.label}
            </li>
          ))}
        </ol>
        <span className="muted small">{elapsed}s · usually 30-90s</span>
        <button className="small-btn" onClick={onCancel} title="Stops waiting; a request already sent may still be billed">
          Cancel
        </button>
      </div>
    </div>
  )
}
