import type { Citation, CurveComparison, SanityResult, ThresholdCheck, ThresholdResult } from '../types'
import CitationBadge from './CitationBadge'
import LevelTag from './LevelTag'
import { fmt } from '../format'

function CiteLine({ citation, title }: { citation: Citation | null | undefined; title: string }) {
  return (
    <div className="cite-line">
      <CitationBadge citation={citation} title={title} noneText="no source given" />
    </div>
  )
}

const pct = (x: number) => (x < 0.001 ? '<0.1%' : `${(x * 100).toFixed(x < 0.1 ? 2 : 1)}%`)

/** A table of values printed in the paper, compared row by row (a pass/fail check). */
export function TableRow({
  curve: c,
  compact = false,
  citation,
}: {
  curve: CurveComparison
  compact?: boolean
  citation?: Citation | null
}) {
  const cite = citation !== undefined && <CiteLine citation={citation} title={`Table: ${c.label}`} />
  if (!c.checkable) {
    return (
      <div className="vrow vrow-none">
        <div className="vrow-head">
          <span className="verdict">? Not checked</span>
        </div>
        <div className="vrow-q">{c.label}</div>
        {cite}
        <div className="muted small">{c.note}</div>
      </div>
    )
  }
  return (
    <div className={`vrow ${c.passed ? 'vrow-pass' : 'vrow-fail'}`}>
      <div className="vrow-head">
        <span className="verdict">{c.passed ? '✓ table matches' : '✗ table differs'}</span>
        <span className="muted small">
          {pct(c.nrmse ?? 0)} off · tol {pct(c.tolerance ?? 0)}
        </span>
      </div>
      <div className="vrow-q">{c.label}</div>
      {cite}
      {!compact && (
        <>
          <div className="muted small">
            {c.points_used} rows of <span className="mono">{c.expression}</span> from {c.source}. Worst row{' '}
            {pct(c.max_error ?? 0)} of the value range.
          </div>
          {c.note && <div className="muted small">{c.note}</div>}
        </>
      )}
    </div>
  )
}

/** A reference curve that is only overlaid and scored, not counted as a check. */
export function CurveRow({ curve: c, citation }: { curve: CurveComparison; citation?: Citation | null }) {
  return (
    <div className={`vrow ${c.verdict === 'close' ? 'vrow-pass' : c.verdict === 'poor' ? 'vrow-fail' : ''}`}>
      <div className="vrow-head">
        <span className="verdict">{c.checkable ? `${c.verdict} match` : 'not compared'}</span>
        {c.nrmse !== null && <span className="muted small">curve error {(c.nrmse * 100).toFixed(1)}%</span>}
      </div>
      <div className="vrow-q">{c.label}</div>
      {citation !== undefined && <CiteLine citation={citation} title={`Curve: ${c.label}`} />}
      <div className="muted small">
        {c.kind === 'digitized' ? 'Read off' : 'Closed-form formula from'} {c.source}. See the "vs Paper" tab.
      </div>
      {!c.checkable && c.note && <div className="muted small">{c.note}</div>}
    </div>
  )
}

const KIND_LABEL: Record<SanityResult['kind'], string> = {
  conservation: 'conserved',
  nonnegative: 'non-negative',
  grid_refinement: 'grid',
  nodes: 'nodes',
}

/** A physics check that needs no number from the paper. */
export function SanityRow({ result: s }: { result: SanityResult }) {
  const cls = s.passed === null ? 'vrow-none' : s.passed ? 'vrow-pass' : 'vrow-fail'
  const verdict = s.passed === null ? '? could not run' : s.passed ? '✓ ok' : '✗ problem'
  let detail = ''
  if (s.value !== null && s.tolerance !== null) {
    if (s.kind === 'conservation') detail = `drift ${fmt(s.value)} · tol ${fmt(s.tolerance)}`
    if (s.kind === 'grid_refinement') detail = `change ${pct(s.value)} · tol ${pct(s.tolerance)}`
  }
  return (
    <div className={`vrow ${cls}`}>
      <div className="vrow-head">
        <span className="verdict">
          {verdict} <span className="muted small">{KIND_LABEL[s.kind]}</span>
        </span>
        {detail && <span className="muted small">{detail}</span>}
      </div>
      <div className="vrow-q">{s.label}</div>
      {s.note && <div className="muted small">{s.note}</div>}
    </div>
  )
}

/** Enough digits to compare a threshold with the paper's (e.g. 3.569946, not 3.57). */
const fmt7 = (v: number) => (Math.abs(v) >= 1e-3 && Math.abs(v) < 1e6 ? String(Number(v.toPrecision(7))) : v.toExponential(3))

/** A critical parameter value from the paper, found by a sweep plus bisection. */
export function ThresholdRow({
  check,
  result,
  compact = false,
  showCitation = false,
  paperValue,
}: {
  check: ThresholdCheck
  result: ThresholdResult | null
  compact?: boolean
  showCitation?: boolean
  paperValue?: string | null
}) {
  const cls = !result ? 'vrow-none' : result.passed === null || !result.counted ? 'vrow-none' : result.passed ? 'vrow-pass' : 'vrow-fail'
  const verdict = !result
    ? 'not run yet'
    : !result.found
      ? '? not found'
      : result.passed
        ? '✓ matches'
        : '✗ differs'
  const what = check.measure.event
    ? `${check.measure.metric} of ${check.measure.event}`
    : `${check.measure.metric}${check.measure.expression ? ` of ${check.measure.expression}` : ''}`
  return (
    <div className={`vrow ${cls}`}>
      <div className="vrow-head">
        <span className="verdict">{verdict}</span>
        {result?.found && result.error !== null && (
          <span className="muted small">
            {pct(result.error)} off · tol {pct(result.tolerance ?? 0)}
          </span>
        )}
      </div>
      <div className="vrow-q">{check.quantity}</div>
      {result && !compact && <LevelTag level={result.level} text={result.level_text} counted={result.counted} />}
      {showCitation && (
        <div className="cite-line">
          <CitationBadge
            citation={check.citation}
            title={`Threshold: ${check.quantity}`}
            paperValue={paperValue}
            noneText="no source given"
          />
        </div>
      )}
      <div className="vrow-nums small">
        <span>
          paper <strong>{check.parameter} = {check.printed_value ?? fmt7(check.expected_value)}</strong>
        </span>
        {result?.found && result.value !== null && (
          <span>
            sim <strong>{check.parameter} = {fmt7(result.value)}</strong>
            {result.uncertainty ? <span className="muted"> ± {result.uncertainty.toExponential(1)}</span> : null}
          </span>
        )}
        {check.units && <span className="muted">{check.units}</span>}
      </div>
      {!compact && (
        <>
          <div className="muted small">
            Where {what} crosses {fmt(check.crosses)}
            {check.direction !== 'either' ? ` (${check.direction})` : ''}, searching {check.parameter} in [
            {fmt(check.search_range[0])}, {fmt(check.search_range[1])}].
          </div>
          {check.location_in_paper && <div className="muted small">source: {check.location_in_paper}</div>}
          {result?.note && <div className="muted small">{result.note}</div>}
        </>
      )}
    </div>
  )
}
