import { useState } from 'react'
import type { BoundaryCondition, ModelSpec, NetworkSpec, PDEField, Parameter, ValidationMetric, ValidationTarget } from '../types'
import { EVENT_METRICS, VALIDATION_METRICS } from '../types'
import { revertEdit, showValue, specEdits } from '../lib/specDiff'
import NumberField from './NumberField'

interface Props {
  spec: ModelSpec
  edited: boolean
  original: ModelSpec | null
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
  statistic: null,
  mode: null,
}

// Metrics that measure a steady oscillation: a time window (or the default
// transient skip) matters most for these.
const WINDOWED = new Set(['event_count', 'event_rate', 'mean_event_interval', 'first_event_time', 'last_event_time', 'period', 'frequency', 'angular_frequency', 'spectral_peak', 'amplitude', 'oscillation_count', 'growth_rate', 'decay_rate', 'time_average', 'rms', 'front_speed'])
const USES_LEVEL = new Set(['front_speed', 'period', 'frequency', 'angular_frequency'])

export default function SpecEditor({ spec, edited, original, onChange, onRevert, onExport }: Props) {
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
  const setNetwork = (patch: Partial<NetworkSpec>) => spec.network && onChange({ ...spec, network: { ...spec.network, ...patch } })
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
    spec.kind === 'eigen'
      ? m === 'eigenvalue'
      : m === 'eigenvalue'
        ? false
        : isPde
      ? m !== 'equilibrium_value' && m !== 'lyapunov' && m !== 'orbit_period'
      : m !== 'front_speed' &&
        (spec.kind === 'map' || m !== 'orbit_period') &&
        (spec.kind !== 'network' || m !== 'equilibrium_value') &&
        (spec.kind === 'dde' || spec.kind === 'sde' || spec.kind === 'network' ? m !== 'lyapunov' : true) &&
        (spec.events.length > 0 ? m !== 'lyapunov' : !EVENT_METRICS.has(m)),
  )

  const targets = spec.validation_targets
  const setTarget = (i: number, patch: Partial<ValidationTarget>) => {
    const next = { ...targets[i], ...patch }
    if (next.metric === 'value_at' && next.at_time === null) next.at_time = spec.time_span?.t_start ?? 0
    if (next.metric === 'front_speed' && next.level === null) next.level = 0.5
    if (next.metric === 'eigenvalue' && next.mode === null) next.mode = 1
    if (next.metric && EVENT_METRICS.has(next.metric) && !next.event) next.event = spec.events[0]?.name ?? null
    onChange({ ...spec, validation_targets: targets.map((t, j) => (j === i ? next : t)) })
  }
  const addTarget = () =>
    onChange({
      ...spec,
      validation_targets: [
        ...targets,
        spec.kind === 'eigen'
          ? { ...NEW_TARGET, metric: 'eigenvalue', mode: 1 }
          : { ...NEW_TARGET, at_x: isPde && spec.pde ? (spec.pde.x_min + spec.pde.x_max) / 2 : null },
      ],
    })
  const removeTarget = (i: number) =>
    onChange({ ...spec, validation_targets: targets.filter((_, j) => j !== i) })

  const edits = original ? specEdits(original, spec) : []

  return (
    <div className="drawer-section">
      <p className="muted small">
        Fix anything the extraction got wrong. The backend re-checks every change on the next run, and errors show above
        the plots.
      </p>

      {edits.length > 0 && (
        <>
          <h3>Your edits ({edits.length})</h3>
          <ul className="edit-list">
            {edits.map((e) => (
              <li key={e.path.join('.')}>
                <span className="what">
                  {e.label}
                  <br />
                  <span className="mono muted">
                    {showValue(e.from)} → {showValue(e.to)}
                  </span>
                </span>
                <button className="small-btn" onClick={() => onChange(revertEdit(spec, e))}>
                  Revert
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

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
      ) : spec.kind === 'eigen' && spec.eigen ? (
        <>
          <h3>Operator coefficients</h3>
          {(['A', 'B'] as const).map((side) =>
            spec.eigen![side].map((t, j) => (
              <label key={`${side}${j}`} className="edit-row">
                <span className="mono edit-label">
                  {side === 'A' ? '' : `${spec.eigen!.eigenvalue_name} · `}
                  {spec.eigen!.function}
                  {t.order ? `⁽${t.order}⁾` : ''} ×
                </span>
                <TextField
                  value={t.coef}
                  onCommit={(v) =>
                    v &&
                    onChange({
                      ...spec,
                      eigen: { ...spec.eigen!, [side]: spec.eigen![side].map((q, k) => (k === j ? { ...q, coef: v } : q)) },
                    })
                  }
                />
              </label>
            )),
          )}
          <div className="edit-row">
            <span className="small muted edit-label">modes to report</span>
            <NumberField
              value={spec.eigen.n_modes}
              min={1}
              onChange={(v) => v >= 1 && v <= 30 && onChange({ ...spec, eigen: { ...spec.eigen!, n_modes: Math.round(v) } })}
            />
          </div>
          <p className="muted small">
            Terms on the left (A) and right (B) of A y = {spec.eigen.eigenvalue_name} B y. Boundary conditions and the
            domain can be changed in the spec JSON.
          </p>
        </>
      ) : spec.kind === 'network' && spec.network ? (
        <>
          <h3>Equations for node {spec.network.index}</h3>
          {spec.network.equations.map((e) => (
            <label key={e.state} className="edit-row">
              <span className="mono edit-label">
                d{e.state}[{spec.network!.index}]/d{spec.independent_var} =
              </span>
              <TextField
                value={e.rhs}
                onCommit={(v) =>
                  v &&
                  setNetwork({ equations: spec.network!.equations.map((x) => (x.state === e.state ? { ...x, rhs: v } : x)) })
                }
              />
            </label>
          ))}
          <h3>Observables</h3>
          {spec.network.observables.map((o) => (
            <label key={o.name} className="edit-row">
              <span className="mono edit-label">{o.name} =</span>
              <TextField
                value={o.expression}
                onCommit={(v) =>
                  v &&
                  setNetwork({ observables: spec.network!.observables.map((x) => (x.name === o.name ? { ...x, expression: v } : x)) })
                }
              />
            </label>
          ))}
          <div className="edit-row">
            <span className="small muted edit-label">nodes ({spec.network.size_name})</span>
            <NumberField
              value={spec.network.size}
              min={2}
              onChange={(v) => v >= 2 && v <= 1000 && setNetwork({ size: Math.round(v) })}
            />
          </div>
          <p className="muted small">
            Write <span className="mono">x[i]</span>, <span className="mono">x[i+1]</span> and{' '}
            <span className="mono">sum(j, A[i,j]*(...))</span>. Node values and couplings can be changed in the spec JSON.
            Lists, matrices and lattices are tied to the number of nodes.
          </p>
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
          {spec.kind === 'dde' && (
            <p className="muted small">
              Use <span className="mono">lag(x, tau)</span> for x at time t − tau; the delay must be a parameter or a
              number.
            </p>
          )}
          {spec.kind === 'sde' && (
            <>
              <h3>Noise coefficients (· dW)</h3>
              {spec.noise.map((z) => (
                <label key={z.state} className="edit-row">
                  <span className="mono edit-label">noise on {z.state} =</span>
                  <TextField
                    value={z.rhs}
                    onCommit={(v) =>
                      v && onChange({ ...spec, noise: spec.noise.map((q) => (q.state === z.state ? { ...q, rhs: v } : q)) })
                    }
                  />
                </label>
              ))}
              <div className="edit-row">
                <span className="small muted edit-label">paths / seed</span>
                <NumberField
                  value={spec.ensemble?.paths ?? 500}
                  min={10}
                  onChange={(v) =>
                    v >= 10 &&
                    v <= 2000 &&
                    onChange({ ...spec, ensemble: { ...(spec.ensemble ?? { seed: 1, substeps: 10, paths: 500 }), paths: Math.round(v) } })
                  }
                />
                <NumberField
                  value={spec.ensemble?.seed ?? 1}
                  min={0}
                  onChange={(v) =>
                    v >= 0 &&
                    onChange({ ...spec, ensemble: { ...(spec.ensemble ?? { seed: 1, substeps: 10, paths: 500 }), seed: Math.round(v) } })
                  }
                />
              </div>
            </>
          )}
        </>
      )}

      <h3>Units</h3>
      <p className="muted small">
        Checked for dimensional consistency on every run (see Checks → Units). Use symbols like 1/day, m/s^2, mV,
        individuals, dimensionless.
      </p>
      <div className="units-edit">
        {spec.kind !== 'map' && spec.kind !== 'eigen' && (
          <label>
            <span className="small muted">time ({spec.independent_var})</span>
            <TextField value={spec.time_units ?? ''} onCommit={(v) => onChange({ ...spec, time_units: v || null })} />
          </label>
        )}
        {spec.pde && (
          <label>
            <span className="small muted">space ({spec.pde.space_var})</span>
            <TextField
              value={spec.pde.space_units ?? ''}
              onCommit={(v) => onChange({ ...spec, pde: { ...spec.pde!, space_units: v || null } })}
            />
          </label>
        )}
        {spec.eigen && (
          <label>
            <span className="small muted">space ({spec.eigen.space_var})</span>
            <TextField
              value={spec.eigen.space_units ?? ''}
              onCommit={(v) => onChange({ ...spec, eigen: { ...spec.eigen!, space_units: v || null } })}
            />
          </label>
        )}
        {spec.state_variables.map((sv) => (
          <label key={`s-${sv.name}`}>
            <span className="small muted mono">{sv.name}</span>
            <TextField
              value={sv.units}
              onCommit={(v) =>
                onChange({ ...spec, state_variables: spec.state_variables.map((x) => (x.name === sv.name ? { ...x, units: v } : x)) })
              }
            />
          </label>
        ))}
        {spec.pde?.fields.map((f) => (
          <label key={`f-${f.name}`}>
            <span className="small muted mono">{f.name}</span>
            <TextField value={f.units} onCommit={(v) => setPdeField(f.name, { units: v })} />
          </label>
        ))}
        {spec.parameters.map((p) => (
          <label key={`p-${p.name}`}>
            <span className="small muted mono">{p.name}</span>
            <TextField value={p.units} onCommit={(v) => setParam(p.name, { units: v })} />
          </label>
        ))}
      </div>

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
            {spec.kind === 'sde' && (
              <label>
                <span className="small muted">statistic across paths</span>
                <select
                  value={vt.statistic ?? 'mean'}
                  onChange={(e) => setTarget(i, { statistic: e.target.value as 'mean' | 'variance' | 'std' })}
                >
                  <option value="mean">mean</option>
                  <option value="variance">variance</option>
                  <option value="std">standard deviation</option>
                </select>
              </label>
            )}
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
            {vt.metric === 'eigenvalue' && (
              <label>
                <span className="small muted">mode (1 = lowest)</span>
                <NumberField
                  value={vt.mode ?? 1}
                  min={1}
                  onChange={(v) => v >= 1 && v <= (spec.eigen?.n_modes ?? 30) && setTarget(i, { mode: Math.round(v) })}
                />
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
              <span className="small muted">units of the paper value</span>
              <TextField value={vt.units} onCommit={(v) => setTarget(i, { units: v })} />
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
