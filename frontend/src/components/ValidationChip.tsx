import { useEffect, useRef, useState } from 'react'
import type { CurveComparison, SanityResult, ThresholdResult, ValidationResult } from '../types'
import { SanityRow, TableRow } from './CheckRows'
import ValidationRow from './ValidationRow'

interface Props {
  results: ValidationResult[]
  tables: CurveComparison[]
  sanity: SanityResult[]
  thresholds?: ThresholdResult[] | null
  hasTargets: boolean
  onOpenDetails: () => void
}

/**
 * Top-bar summary. Paper checks (printed values and tables) give the "x/y match paper"
 * count. Sanity checks (conservation, non-negativity) need no paper value, so they
 * are kept out of that count and only flagged when one fails.
 */
export default function ValidationChip({ results, tables, sanity, thresholds, hasTargets, onOpenDetails }: Props) {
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

  // Threshold checks count once they have been run (they are on request).
  const outcomes = [
    // Figure values and numbers without a source are shown but never counted.
    ...results.filter((r) => r.counted).map((r) => (r.checkable ? r.passed : null)),
    ...tables.map((c) => (c.checkable ? c.passed : null)),
    ...(thresholds ?? []).filter((t) => t.counted).map((t) => t.passed),
  ]
  const checked = outcomes.filter((o) => o !== null)
  const passed = checked.filter(Boolean).length
  const total = outcomes.length
  const kind = checked.length === 0 ? 'none' : passed === total ? 'pass' : passed === 0 ? 'fail' : 'partial'
  const icon = kind === 'pass' ? '✓' : kind === 'fail' ? '✗' : kind === 'partial' ? '!' : '?'
  const label = checked.length === 0 ? (total === 0 ? 'no countable checks' : 'not checked') : `${passed}/${total} match paper`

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
          {(thresholds ?? []).map((t, i) => (
            <div key={`th${i}`} className={`vrow ${t.passed ? 'vrow-pass' : t.passed === false ? 'vrow-fail' : 'vrow-none'}`}>
              <div className="vrow-head">
                <span className="verdict">{t.passed ? '✓ threshold matches' : t.passed === false ? '✗ threshold differs' : '? threshold not found'}</span>
              </div>
              <div className="vrow-q">{t.quantity}</div>
            </div>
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
