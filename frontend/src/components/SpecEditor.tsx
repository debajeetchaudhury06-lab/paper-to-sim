import { useState } from 'react'
import type { BoundaryCondition, ModelSpec, PDEField, Parameter, ValidationMetric, ValidationTarget } from '../types'
import { EVENT_METRICS, VALIDATION_METRICS } from '../types'
import NumberField from './NumberField'

interface Props {
  spec: ModelSpec
  edited: boolean
  onChange: (spec: ModelSpec) => void
  onRevert: () => void
  onExport: () => void
}

const MAX_TARGETS = 3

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

const NEW_TARGET: ValidationTarget = {
  quantity: 'custom check',
  expected_value: null,
  units: '',
  tolerance: 0.05,
  tolerance_reason: null,
  location_in_paper: '',
  expression: null,
  metric: 'max',
  at_time: null,
  at_x: null,
  t_window: null,
  level: null,
  printed_value: null,
  event: null,
}

// Metrics that measure a steady oscillation: a time window (or the default
// transient skip) matters most for these.
const WINDOWED = new Set(['event_count', 'event_rate', 'mean_event_interval', 'first_event_time', 'last_event_time', 'period', 'frequency', 'angular_frequency', 'amplitude', 'oscillation_count', 'growth_rate', 'decay_rate', 'time_average', 'rms', 'front_speed'])
const USES_LEVEL = new Set(['front_speed', 'period', 'frequency', 'angular_frequency'])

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

  const isPde = spec.kind === 'pde1d' && spec.pde !== null
  const setPdeEquation = (field: string, rhs: string) => {
    if (!rhs || !spec.pde) return
    onChange({ ...spec, pde: { ...spec.pde, equations: spec.pde.equations.map((e) => (e.field === field ? { ...e, rhs } : e)) } })
  }
  const setPdeField = (name: string, patch: Partial<PDEField>) => {
    if (!spec.pde) return
    onChange({ ...spec, pde: { ...spec.pde, fields: spec.pde.fields.map((f) => (f.name === name ? { ...f, ...patch } : f)) } })
  }
  const setBC = (f: PDEField, side: 'left' | 'right', patch: Partial<BoundaryCondition>) => {
    const next = { ...f[side], ...patch }
    // Periodic only makes sense on both ends; switching one end switches both.
    if (patch.type === 'periodic') setPdeField(f.name, { left: { ...f.left, type: 'periodic' }, right: { ...f.right, type: 'periodic' } })
    else if (f[side].type === 'periodic' && patch.type) {
      const other = side === 'left' ? 'right' : 'left'
      setPdeField(f.name, { [side]: next, [other]: { ...f[other], type: patch.type } } as Partial<PDEField>)
    } else setPdeField(f.name, { [side]: next } as Partial<PDEField>)
  }
  const metrics = VALIDATION_METRICS.filter((m) =>
    isPde
      ? m !== 'equilibrium_value' && m !== 'lyapunov' && m !== 'orbit_period'
      : m !== 'front_speed' &&
        (spec.kind === 'map' || m !== 'orbit_period') &&
        (spec.events.length > 0 ? m !== 'lyapunov' : !EVENT_METRICS.has(m)),
  )

  const targets = spec.validation_targets
  const setTarget = (i: number, patch: Partial<ValidationTarget>) => {
    const next = { ...targets[i], ...patch }
    if (next.metric === 'value_at' && next.at_time === null) next.at_time = spec.time_span?.t_start ?? 0
    if (next.metric === 'front_speed' && next.level === null) next.level = 0.5
    if (next.metric && EVENT_METRICS.has(next.metric) && !next.event) next.event = spec.events[0]?.name ?? null
    onChange({ ...spec, validation_targets: targets.map((t, j) => (j === i ? next : t)) })
  }
  const addTarget = () =>
    onChange({
      ...spec,
      validation_targets: [
        ...targets,
        { ...NEW_TARGET, at_x: isPde && spec.pde ? (spec.pde.x_min + spec.pde.x_max) / 2 : null },
      ],
    })
  const removeTarget = (i: number) =>
    onChange({ ...spec, validation_targets: targets.filter((_, j) => j !== i) })

  return (
    <div className="drawer-section">
      <p className="muted small">
        Fix anything the extraction got wrong. The backend re-checks every change on the next run, and errors show above
        the plots.
      </p>

      {isPde && spec.pde ? (
        <>
          <h3>Equations</h3>
          {spec.pde.equations.map((e) => (
            <label key={e.field} className="edit-row">
              <span className="mono edit-label">
                ∂{e.field}/∂{spec.independent_var} =
              </span>
              <TextField value={e.rhs} onCommit={(v) => setPdeEquation(e.field, v)} />
            </label>
          ))}
          {spec.pde.fields.map((f) => (
            <div key={f.name} className="target-card">
              <label className="edit-row">
                <span className="mono edit-label">
                  {f.name}({spec.pde!.space_var},0) =
                </span>
                <TextField value={f.initial} onCommit={(v) => v && setPdeField(f.name, { initial: v })} />
              </label>
              {(['left', 'right'] as const).map((side) => (
                <div key={side} className="edit-row">
                  <span className="small muted edit-label">{side}</span>
                  <select value={f[side].type} onChange={(e) => setBC(f, side, { type: e.target.value as BoundaryCondition['type'] })}>
                    <option value="dirichlet">fixed value</option>
                    <option value="neumann">fixed slope</option>
                    <option value="periodic">periodic</option>
                  </select>
                  {f[side].type !== 'periodic' && (
                    <TextField value={f[side].value} onCommit={(v) => setBC(f, side, { value: v || '0' })} />
                  )}
                </div>
              ))}
            </div>
          ))}
        </>
      ) : spec.kind === 'hamiltonian' && spec.hamiltonian ? (
        <>
          <h3>Hamiltonian</h3>
          <label className="edit-row">
            <span className="mono edit-label">H =</span>
            <TextField
              value={spec.hamiltonian.H}
              onCommit={(v) => v && onChange({ ...spec, hamiltonian: { ...spec.hamiltonian!, H: v } })}
            />
          </label>
          <p className="muted small">
            The equations of motion are re-derived from H on the next run:{' '}
            {spec.equations.map((e) => (
              <span key={e.state} className="mono">
                d{e.state}/d{spec.independent_var} = {e.rhs};{' '}
              </span>
            ))}
          </p>
        </>
      ) : (
        <>
          <h3>Equations</h3>
          {spec.equations.map((e) => (
            <label key={e.state} className="edit-row">
              <span className="mono edit-label">
                {spec.kind === 'map' ? `${e.state}[${spec.independent_var}+1]` : `d${e.state}/d${spec.independent_var}`} =
              </span>
              <TextField value={e.rhs} onCommit={(v) => setEquation(e.state, v)} />
            </label>
          ))}
        </>
      )}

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

      <h3>
        Checks against the paper ({targets.length}/{MAX_TARGETS})
      </h3>
      {targets.map((vt, i) => (
        <div key={i} className="target-card">
          <div className="target-card-head">
            <TextField mono={false} value={vt.quantity} onCommit={(v) => v && setTarget(i, { quantity: v })} />
            <button className="icon-btn" onClick={() => removeTarget(i)} title="Remove this check">
              ✕
            </button>
          </div>
          <div className="target-grid">
            <label>
              <span className="small muted">measure</span>
              <select value={vt.metric ?? ''} onChange={(e) => setTarget(i, { metric: e.target.value as ValidationMetric })}>
                {metrics.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </label>
            {vt.metric && EVENT_METRICS.has(vt.metric) ? (
              <label>
                <span className="small muted">of event</span>
                <select value={vt.event ?? ''} onChange={(e) => setTarget(i, { event: e.target.value })}>
                  {spec.events.map((ev) => (
                    <option key={ev.name} value={ev.name}>
                      {ev.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <label>
                <span className="small muted">of expression</span>
                <TextField value={vt.expression ?? ''} onCommit={(v) => setTarget(i, { expression: v || null })} />
              </label>
            )}
            {isPde && vt.metric !== 'front_speed' && (
              <label>
                <span className="small muted">at position {spec.pde?.space_var}</span>
                <NumberField value={vt.at_x ?? 0} onChange={(v) => setTarget(i, { at_x: v })} />
              </label>
            )}
            {vt.metric === 'value_at' && (
              <label>
                <span className="small muted">at time</span>
                <NumberField value={vt.at_time ?? 0} onChange={(v) => setTarget(i, { at_time: v })} />
              </label>
            )}
            {vt.metric && USES_LEVEL.has(vt.metric) && (
              <label>
                <span className="small muted">{vt.metric === 'front_speed' ? 'front level' : 'crossing level (blank = mean)'}</span>
                <TextField
                  value={vt.level === null ? '' : String(vt.level)}
                  onCommit={(v) => {
                    const n = Number(v)
                    if (v === '' && vt.metric !== 'front_speed') setTarget(i, { level: null })
                    else if (v !== '' && Number.isFinite(n)) setTarget(i, { level: n })
                  }}
                />
              </label>
            )}
            {vt.metric && WINDOWED.has(vt.metric) && (
              <label className="span-2 window-row">
                <span className="small muted">
                  time window {vt.t_window ? '' : '(off: skips the first 25% for oscillation measures)'}
                </span>
                {vt.t_window ? (
                  <span className="window-inputs">
                    <NumberField value={vt.t_window[0]} onChange={(v) => v < vt.t_window![1] && setTarget(i, { t_window: [v, vt.t_window![1]] })} />
                    <span className="muted">to</span>
                    <NumberField value={vt.t_window[1]} onChange={(v) => v > vt.t_window![0] && setTarget(i, { t_window: [vt.t_window![0], v] })} />
                    <button className="icon-btn" onClick={() => setTarget(i, { t_window: null })} title="Remove the window">
                      ✕
                    </button>
                  </span>
                ) : (
                  <button
                    className="small-btn"
                    onClick={() => {
                      const ts = spec.time_span
                      const a = ts ? ts.t_start + 0.5 * (ts.t_end - ts.t_start) : 0
                      setTarget(i, { t_window: [a, ts ? ts.t_end : 1] })
                    }}
                  >
                    set window
                  </button>
                )}
              </label>
            )}
            <label>
              <span className="small muted">paper value</span>
              <NumberField value={vt.expected_value ?? 0} onChange={(v) => setTarget(i, { expected_value: v })} />
            </label>
            <label>
              <span className="small muted">tolerance (0.05 = 5%; blank = from printed digits)</span>
              <TextField
                value={vt.tolerance === null ? '' : String(vt.tolerance)}
                onCommit={(v) => {
                  const n = Number(v)
                  if (v === '') setTarget(i, { tolerance: null })
                  else if (Number.isFinite(n) && n >= 0) setTarget(i, { tolerance: n })
                }}
              />
            </label>
            <label>
              <span className="small muted">as printed (sets the minimum tolerance)</span>
              <TextField
                value={vt.printed_value ?? ''}
                onCommit={(v) => setTarget(i, { printed_value: v || null })}
              />
            </label>
            {(vt.tolerance ?? 0) > 0.05 && (
              <label className="span-2">
                <span className="small muted">why so loose? (required above 5%)</span>
                <TextField
                  mono={false}
                  value={vt.tolerance_reason ?? ''}
                  onCommit={(v) => setTarget(i, { tolerance_reason: v || null })}
                />
              </label>
            )}
          </div>
        </div>
      ))}
      {targets.length < MAX_TARGETS && (
        <button className="small-btn" onClick={addTarget}>
          + Add a check
        </button>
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
    </div>
  )
}
