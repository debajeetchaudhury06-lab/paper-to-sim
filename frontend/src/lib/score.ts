import type { CurveComparison, ThresholdResult, ValidationResult } from '../types'

export interface Score {
  passed: number
  checked: number
  total: number
}

/** The "x/y match paper" count. Figure values and numbers without a source are shown but never counted. */
export function scoreOf(results: ValidationResult[], tables: CurveComparison[], thresholds: ThresholdResult[]): Score {
  const outcomes = [
    ...results.filter((r) => r.counted).map((r) => (r.checkable ? r.passed : null)),
    ...tables.map((c) => (c.checkable ? c.passed : null)),
    // Threshold checks count once they have been run (they are on request).
    ...thresholds.filter((t) => t.counted).map((t) => t.passed),
  ]
  const checked = outcomes.filter((o) => o !== null)
  return { passed: checked.filter(Boolean).length, checked: checked.length, total: outcomes.length }
}
