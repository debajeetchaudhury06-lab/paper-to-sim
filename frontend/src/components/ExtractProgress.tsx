import { useEffect, useState } from 'react'

interface Props {
  fileName: string
  startedAt: number
  onCancel: () => void
}

// The API call is a single request, so these stages are paced by elapsed time,
// not reported by the server. The elapsed counter is the honest part.
const STAGES: { after: number; label: string }[] = [
  { after: 0, label: 'Uploading the PDF' },
  { after: 3, label: 'Claude is reading the paper (equations, tables, captions)' },
  { after: 25, label: 'Claude is building the model spec' },
  { after: 50, label: 'Validating the spec; Claude fixes anything that fails' },
  { after: 90, label: 'Taking longer than usual (long paper or a repair round)' },
]

export default function ExtractProgress({ fileName, startedAt, onCancel }: Props) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(id)
  }, [])

  const elapsed = Math.max(0, Math.floor((now - startedAt) / 1000))
  const current = STAGES.filter((s) => elapsed >= s.after).length - 1
  // The "taking longer" line only appears once it applies.
  const visible = STAGES.slice(0, Math.max(4, current + 1))

  return (
    <div className="card status-card">
      <div className="status">
        <div className="spinner" />
        <div>
          <strong>Extracting from {fileName}</strong>
          <div className="muted small">{elapsed} s elapsed · usually 30 to 90 s</div>
        </div>
      </div>
      <ol className="stages">
        {visible.map((s, i) => (
          <li key={s.label} className={i < current ? 'done' : i === current ? 'active' : ''}>
            {s.label}
          </li>
        ))}
      </ol>
      <button className="small-btn" onClick={onCancel}>
        Cancel
      </button>
      <p className="muted small">Cancelling stops waiting; a request already sent to Claude may still be billed.</p>
    </div>
  )
}
