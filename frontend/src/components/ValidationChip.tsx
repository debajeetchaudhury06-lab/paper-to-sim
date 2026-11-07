import { useEffect, useRef, useState } from 'react'
import type { ValidationResult } from '../types'
import ValidationRow from './ValidationRow'

interface Props {
  results: ValidationResult[]
  hasTargets: boolean
  onOpenDetails: () => void
}

/** Top-bar summary of how many paper values the current run reproduces. */
export default function ValidationChip({ results, hasTargets, onOpenDetails }: Props) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  if (!hasTargets) {
    return (
      <span className="chip chip-none" title="This model has no value from the paper to check against">
        no paper values to check
      </span>
    )
  }

  const checked = results.filter((r) => r.checkable)
  const passed = checked.filter((r) => r.passed).length
  const total = results.length
  const kind = checked.length === 0 ? 'none' : passed === total ? 'pass' : passed === 0 ? 'fail' : 'partial'
  const icon = kind === 'pass' ? '✓' : kind === 'fail' ? '✗' : kind === 'partial' ? '!' : '?'
  const label = checked.length === 0 ? 'not checked' : `${passed}/${total} match paper`

  return (
    <div className="chip-wrap" ref={ref}>
      <button className={`chip chip-${kind}`} onClick={() => setOpen((o) => !o)}>
        {icon} {label}
      </button>
      {open && (
        <div className="popover">
          {results.map((r, i) => (
            <ValidationRow key={i} result={r} compact />
          ))}
          <button
            className="link"
            onClick={() => {
              setOpen(false)
              onOpenDetails()
            }}
          >
            Details and editing →
          </button>
        </div>
      )}
    </div>
  )
}
