import type { ModelSpec, ValidationResult } from '../types'
import { fmt } from '../format'

interface Props {
  spec: ModelSpec
  validation: ValidationResult | null
}

const METRIC_LABEL: Record<string, string> = {
  max: 'maximum of',
  min: 'minimum of',
  time_of_max: 'time of maximum of',
  time_of_min: 'time of minimum of',
  first_local_max: 'first peak of',
  time_of_first_local_max: 'time of first peak of',
  final_value: 'final value of',
  value_at: 'value at t = ? of',
}

function pct(x: number) {
  return x < 0.001 ? '<0.1%' : `${(x * 100).toFixed(x < 0.1 ? 2 : 1)}%`
}

export default function ValidationCard({ spec, validation }: Props) {
  const vt = spec.validation_target

  if (!vt) {
    return (
      <section className="card validation neutral">
        <strong>No validation target.</strong>{' '}
        <span className="muted">Add one under "Edit model" to compare the simulation with a number from the paper.</span>
      </section>
    )
  }
  if (!validation) return null

  const metric = validation.metric
    ? (METRIC_LABEL[validation.metric] ?? validation.metric).replace('?', fmt(vt.at_time ?? 0))
    : null
  const what = metric && validation.expression ? `${metric} ${validation.expression}` : vt.quantity

  if (!validation.checkable) {
    return (
      <section className="card validation neutral">
        <div className="validation-head">
          <span className="verdict">Not checked</span>
          <span className="muted small">{vt.quantity}</span>
        </div>
        <p className="small">{validation.note}</p>
      </section>
    )
  }

  const passed = validation.passed === true
  const errText =
    validation.error_kind === 'absolute'
      ? `off by ${fmt(validation.error ?? 0)}`
      : `${pct(validation.error ?? 0)} off`

  return (
    <section className={`card validation ${passed ? 'pass' : 'fail'}`}>
      <div className="validation-head">
        <span className="verdict">{passed ? '✓ Matches the paper' : '✗ Does not match the paper'}</span>
        <span className="small">
          {errText} (tolerance {validation.error_kind === 'absolute' ? fmt(validation.tolerance ?? 0) : pct(validation.tolerance ?? 0)})
        </span>
      </div>
      <div className="validation-numbers">
        <div>
          <div className="muted small">Paper</div>
          <div className="big">
            {fmt(validation.expected ?? 0)} <span className="small">{vt.units !== 'dimensionless' ? vt.units : ''}</span>
          </div>
        </div>
        <div>
          <div className="muted small">Simulation</div>
          <div className="big">
            {fmt(validation.computed ?? 0)} <span className="small">{vt.units !== 'dimensionless' ? vt.units : ''}</span>
          </div>
        </div>
        <div className="validation-what small">
          <div>
            Measured: <span className="mono">{what}</span>
          </div>
          <div className="muted">
            {vt.quantity}
            {vt.location_in_paper && ` · ${vt.location_in_paper}`}
          </div>
        </div>
      </div>
      {validation.loose_tolerance && (
        <p className="warning small">
          Loose tolerance ({pct(validation.tolerance ?? 0)}). Reason given: {validation.tolerance_reason}
        </p>
      )}
      {validation.note && <p className="muted small">{validation.note}</p>}
      {!passed && (
        <p className="muted small">
          If you changed parameters this is expected. Press Reset to go back to the paper's values.
        </p>
      )}
    </section>
  )
}
