import type { UnitIssue, UnitReport } from '../types'

/** One-line status, used in the Overview tab and the panel header. */
export function unitsHeadline(r: UnitReport): string {
  const n = (s: UnitIssue['severity']) => r.issues.filter((i) => i.severity === s).length
  const mis = n('mismatch')
  const conv = n('conversion')
  if (r.status === 'unchecked') return 'not checked (units unknown or not given)'
  const unnamed = n('unnamed') > 0
  if (!mis && !conv && !unnamed) {
    if (r.all_dimensionless) return `consistent; the model is dimensionless (${r.checked} comparisons)`
    return `consistent (${r.checked} comparisons${r.unchecked ? `, ${r.unchecked} skipped` : ''})`
  }
  const parts = []
  if (mis) parts.push(`${mis} dimension mismatch${mis > 1 ? 'es' : ''}`)
  if (conv) parts.push(`${conv} missing conversion${conv > 1 ? 's' : ''}`)
  if (unnamed) parts.push('some numbers need names and units')
  return parts.join(', ')
}
