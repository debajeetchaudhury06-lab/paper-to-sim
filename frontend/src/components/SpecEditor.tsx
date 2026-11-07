import { useState } from 'react'
import type { ModelSpec, Parameter, ValidationMetric, ValidationTarget } from '../types'
import { VALIDATION_METRICS } from '../types'
import NumberField from './NumberField'

interface Props {
  spec: ModelSpec
  edited: boolean
  onChange: (spec: ModelSpec) => void
  onRevert: () => void
  onExport: () => void
}

/** Text input that commits on blur / Enter, so the backend isn't hit on every keystroke. */
function TextField({ value, onCommit, mono = true }: { value: string; onCommit: (v: string) => void; mono?: boolean }) {
  return (
    <input
      type="text"
      className={mono ? 'text mono' : 'text'}
      defaultValue={value}
      key={value}
      onBlur={(e) => {
        const v = e.target.value.trim()
        if (v !== value) onCommit(v)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
      }}
    />
  )
}

const EMPTY_TARGET: ValidationTarget = {
  quantity: 'custom check',
  expected_value: null,
  units: '',
  tolerance: 0.05,
  tolerance_reason: null,
  location_in_paper: '',
  expression: null,
  metric: 'max',
  at_time: null,
}

export default function SpecEditor({ spec, edited, onChange, onRevert, onExport }: Props) {
  const [rangeError, setRangeError] = useState<string | null>(null)

  const setEquation = (state: string, rhs: string) => {
    if (!rhs) return
    onChange({ ...spec, equations: spec.equations.map((e) => (e.state === state ? { ...e, rhs } : e)) })
  }

  const setParam = (name: string, patch: Partial<Parameter>) => {
    const p = spec.parameters.find((q) => q.name === name)!
    const next = { ...p, ...patch }
    if (!(next.min <= next.default && next.default <= next.max)) {
      setRangeError(`${name}: need min ≤ default ≤ max (got ${next.min} ≤ ${next.default} ≤ ${next.max})`)
      return
    }
    setRangeError(null)
    onChange({ ...spec, parameters: spec.parameters.map((q) => (q.name === name ? next : q)) })
  }

  const vt = spec.validation_target
  const setTarget = (patch: Partial<ValidationTarget>) => {
    const next = { ...(vt ?? EMPTY_TARGET), ...patch }
    if (next.metric === 'value_at' && next.at_time === null) next.at_time = spec.time_span?.t_start ?? 0
    onChange({ ...spec, validation_target: next })
  }

  return (
    <section className="card">
      <details className="editor">
        <summary>
          <h2>Edit model</h2>
          {edited && <span className="badge badge-edited">edited</span>}
        </summary>

        <p className="muted small">
          Fix anything the extraction got wrong. Changes are re-validated by the backend on the next run; errors show
          above the plots.
        </p>

        <h3>Equations</h3>
        {spec.equations.map((e) => (
          <label key={e.state} className="edit-row">
            <span className="mono edit-label">
              d{e.state}/d{spec.independent_var} =
            </span>
            <TextField value={e.rhs} onCommit={(v) => setEquation(e.state, v)} />
          </label>
        ))}

        <h3>Parameters (default / min / max)</h3>
        {spec.parameters.map((p) => (
          <div key={p.name} className="edit-row param-edit">
            <span className="mono edit-label">{p.name}</span>
            <NumberField value={p.default} onChange={(v) => setParam(p.name, { default: v })} />
            <NumberField value={p.min} onChange={(v) => setParam(p.name, { min: v })} />
            <NumberField value={p.max} onChange={(v) => setParam(p.name, { max: v })} />
          </div>
        ))}
        {rangeError && <p className="error-text small">{rangeError}</p>}

        <h3>Validation target</h3>
        {!vt ? (
          <button className="small-btn" onClick={() => setTarget({})}>
            Add a validation target
          </button>
        ) : (
          <div className="target-grid">
            <label>
              <span className="small muted">measure</span>
              <select value={vt.metric ?? ''} onChange={(e) => setTarget({ metric: e.target.value as ValidationMetric })}>
                {VALIDATION_METRICS.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span className="small muted">of expression</span>
              <TextField value={vt.expression ?? ''} onCommit={(v) => setTarget({ expression: v || null })} />
            </label>
            {vt.metric === 'value_at' && (
              <label>
                <span className="small muted">at time</span>
                <NumberField value={vt.at_time ?? 0} onChange={(v) => setTarget({ at_time: v })} />
              </label>
            )}
            <label>
              <span className="small muted">paper value</span>
              <NumberField value={vt.expected_value ?? 0} onChange={(v) => setTarget({ expected_value: v })} />
            </label>
            <label>
              <span className="small muted">tolerance (0.05 = 5%)</span>
              <NumberField value={vt.tolerance ?? 0.05} min={0} onChange={(v) => v >= 0 && setTarget({ tolerance: v })} />
            </label>
            {(vt.tolerance ?? 0) > 0.05 && (
              <label className="span-2">
                <span className="small muted">why so loose? (required above 5%)</span>
                <TextField
                  mono={false}
                  value={vt.tolerance_reason ?? ''}
                  onCommit={(v) => setTarget({ tolerance_reason: v || null })}
                />
              </label>
            )}
          </div>
        )}

        <div className="editor-actions">
          <button className="small-btn" onClick={onExport}>
            Export spec (.json)
          </button>
          {edited && (
            <button className="small-btn" onClick={onRevert}>
              Revert all edits
            </button>
          )}
        </div>
        <p className="muted small">Export saves the edited model with the current slider values as its defaults.</p>
      </details>
    </section>
  )
}
