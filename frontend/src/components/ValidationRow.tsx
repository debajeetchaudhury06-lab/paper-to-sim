import type { Citation, DiagnosisState, ValidationResult } from '../types'
import CitationBadge from './CitationBadge'
import DiagnosisPanel from './DiagnosisPanel'
import LevelTag from './LevelTag'
import { fmt } from '../format'

const METRIC_LABEL: Record<string, string> = {
  max: 'max of',
  min: 'min of',
  time_of_max: 'time of max of',
  time_of_min: 'time of min of',
  first_local_max: 'first peak of',
  time_of_first_local_max: 'time of first peak of',
  final_value: 'final value of',
  value_at: 'value at t=? of',
  equilibrium_value: 'at the fixed point:',
  period: 'period of',
  frequency: 'frequency of',
  angular_frequency: 'angular frequency of',
  spectral_peak: 'main frequency of',
  amplitude: 'amplitude of',
  oscillation_count: 'number of cycles of',
  growth_rate: 'growth rate of',
  decay_rate: 'decay rate of',
  time_average: 'time average of',
  rms: 'RMS of',
  front_speed: 'front speed of',
  lyapunov: 'largest Lyapunov exponent',
  orbit_period: 'period of the orbit of',
  event_count: 'number of events:',
  event_rate: 'rate (1 / mean interval) of event',
  mean_event_interval: 'mean interval between events',
  first_event_time: 'time of the first event',
  last_event_time: 'time of the last event',
  eigenvalue: 'eigenvalue of mode',
}

const SOURCE_NOTE: Record<string, string> = {
  default: 'default tolerance (the spec gave none)',
}

function pct(x: number) {
  return x < 0.001 ? '<0.1%' : `${(x * 100).toFixed(x < 0.1 ? 2 : 1)}%`
}

interface Props {
  result: ValidationResult
  compact?: boolean
  /** Source of the paper's value. Undefined (not null) means "do not show a badge". */
  citation?: Citation | null
  paperValue?: string | null
  diagnosis?: DiagnosisState | null
  onDiagnose?: () => void
}

/** One paper-vs-simulation comparison. */
export default function ValidationRow({ result: r, compact = false, citation, paperValue, diagnosis, onDiagnose }: Props) {
  const cite =
    citation !== undefined ? (
      <div className="cite-line">
        <CitationBadge citation={citation} title={`Check: ${r.quantity}`} paperValue={paperValue} noneText="no source given" />
      </div>
    ) : null
  const units = r.units && r.units !== 'dimensionless' ? r.units : ''
  const measured =
    r.metric === 'lyapunov'
      ? METRIC_LABEL.lyapunov
      : r.metric === 'eigenvalue'
        ? `${r.expression ? `${r.expression} for ` : ''}mode ${r.mode ?? '?'}`
        : r.metric && r.event
          ? `${METRIC_LABEL[r.metric] ?? r.metric} ${r.event}`
      : r.metric && r.expression
        ? `${(METRIC_LABEL[r.metric] ?? r.metric).replace('?', fmt(r.at_time ?? 0))} ${r.expression}`
        : null

  if (!r.checkable) {
    return (
      <div className="vrow vrow-none">
        <div className="vrow-head">
          <span className="verdict">? Not checked</span>
        </div>
        <div className="vrow-q">{r.quantity}</div>
        {cite}
        <LevelTag level={r.level} text={r.level_text} counted={r.counted} />
        <div className="muted small">{r.note}</div>
      </div>
    )
  }

  const err =
    r.error_kind === 'absolute' ? `off by ${fmt(r.error ?? 0)}` : `${pct(r.error ?? 0)} off`
  const tol = r.error_kind === 'absolute' ? fmt(r.tolerance ?? 0) : pct(r.tolerance ?? 0)

  const verdict = !r.comparable ? '~ not comparable' : r.band ? (r.in_band ? 'inside the range' : 'outside the range') : r.passed ? '✓ matches' : '✗ differs'

  return (
    <div className={`vrow ${!r.counted ? 'vrow-none' : r.passed ? 'vrow-pass' : 'vrow-fail'}`}>
      <div className="vrow-head">
        <span className="verdict">{verdict}</span>
        <span className="muted small">{!r.comparable ? 'not counted' : r.band ? `range ${fmt(r.band[0])} to ${fmt(r.band[1])}` : `${err} · tol ${tol}`}</span>
      </div>
      <div className="vrow-q">{r.quantity}</div>
      {cite}
      <LevelTag level={r.level} text={r.level_text} counted={r.counted} />
      <div className="vrow-nums">
        <span>
          <span className="muted small">paper </span>
          <strong className="mono">{fmt(r.expected ?? 0)}</strong>
        </span>
        <span>
          <span className="muted small">sim </span>
          <strong className="mono">{fmt(r.computed ?? 0)}</strong>
        </span>
        {units && <span className="muted small">{units}</span>}
      </div>
      {!compact && (
        <>
          {measured && (
            <div className="muted small">
              measured: <span className="mono">{measured}</span>
            </div>
          )}
          {r.location_in_paper && <div className="muted small">source: {r.location_in_paper}</div>}
          {r.tolerance_source && SOURCE_NOTE[r.tolerance_source] && (
            <div className="muted small">{SOURCE_NOTE[r.tolerance_source]}</div>
          )}
          {r.loose_tolerance && (
            <div className="warning small">Loose tolerance. Reason given: {r.tolerance_reason}</div>
          )}
          {r.note && <div className="muted small">{r.note}</div>}
          {r.passed === false && r.counted && onDiagnose && <DiagnosisPanel state={diagnosis ?? null} onRun={onDiagnose} />}
        </>
      )}
    </div>
  )
}
