import { useState } from 'react'
import type { BoundaryCondition, ModelSpec, PDEField, Parameter, ValidationMetric, ValidationTarget } from '../types'
import { VALIDATION_METRICS } from '../types'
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
  const metrics = VALIDATION_METRICS.filter((m) => !(isPde && m === 'equilibrium_value'))

  const targets = spec.validation_targets
  const setTarget = (i: number, patch: Partial<ValidationTarget>) => {
    const next = { ...targets[i], ...patch }
    if (next.metric === 'value_at' && next.at_time === null) next.at_time = spec.time_span?.t_start ?? 0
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
      ) : (
        <>
          <h3>Equations</h3>
          {spec.equations.map((e) => (
            <label key={e.state} className="edit-row">
              <span className="mono edit-label">
                d{e.state}/d{spec.independent_var} =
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
            <label>
              <span className="small muted">of expression</span>
              <TextField value={vt.expression ?? ''} onCommit={(v) => setTarget(i, { expression: v || null })} />
            </label>
            {isPde && (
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
            <label>
              <span className="small muted">paper value</span>
              <NumberField value={vt.expected_value ?? 0} onChange={(v) => setTarget(i, { expected_value: v })} />
            </label>
            <label>
              <span className="small muted">tolerance (0.05 = 5%)</span>
              <NumberField
                value={vt.tolerance ?? 0.05}
                min={0}
                onChange={(v) => v >= 0 && setTarget(i, { tolerance: v })}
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
