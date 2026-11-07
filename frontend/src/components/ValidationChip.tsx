import { useEffect, useRef, useState } from 'react'
import type { CurveComparison, SanityResult, ValidationResult } from '../types'
import { SanityRow, TableRow } from './CheckRows'
import ValidationRow from './ValidationRow'

interface Props {
  results: ValidationResult[]
  tables: CurveComparison[]
  sanity: SanityResult[]
  hasTargets: boolean
  onOpenDetails: () => void
}

/**
 * Top-bar summary. Paper checks (printed values and tables) give the "x/y match paper"
 * count. Sanity checks (conservation, non-negativity) need no paper value, so they
 * are kept out of that count and only flagged when one fails.
 */
export default function ValidationChip({ results, tables, sanity, hasTargets, onOpenDetails }: Props) {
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

  const sanityFailed = sanity.filter((s) => s.passed === false)
  const sanityBadge =
    sanityFailed.length > 0 ? (
      <span className="chip chip-fail" title={sanityFailed.map((s) => s.label).join('\n')}>
        ✗ {sanityFailed.length} sanity {sanityFailed.length === 1 ? 'issue' : 'issues'}
      </span>
    ) : null

  if (!hasTargets) {
    return (
      <div className="chip-wrap">
        <span className="chip chip-none" title="This model has no value from the paper to check against">
          no paper values to check
        </span>
        {sanityBadge}
      </div>
    )
  }

  const outcomes = [...results.map((r) => (r.checkable ? r.passed : null)), ...tables.map((c) => (c.checkable ? c.passed : null))]
  const checked = outcomes.filter((o) => o !== null)
  const passed = checked.filter(Boolean).length
  const total = outcomes.length
  const kind = checked.length === 0 ? 'none' : passed === total ? 'pass' : passed === 0 ? 'fail' : 'partial'
  const icon = kind === 'pass' ? '✓' : kind === 'fail' ? '✗' : kind === 'partial' ? '!' : '?'
  const label = checked.length === 0 ? 'not checked' : `${passed}/${total} match paper`

  return (
    <div className="chip-wrap" ref={ref}>
      <button className={`chip chip-${kind}`} onClick={() => setOpen((o) => !o)}>
        {icon} {label}
      </button>
      {sanityBadge}
      {open && (
        <div className="popover">
          {results.map((r, i) => (
            <ValidationRow key={i} result={r} compact />
          ))}
          {tables.map((c, i) => (
            <TableRow key={`t${i}`} curve={c} compact />
          ))}
          {sanityFailed.map((s, i) => (
            <SanityRow key={`s${i}`} result={s} />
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
