import type { ModelSpec } from '../types'
import { fmt, sliderStep } from '../format'
import NumberField from './NumberField'

interface Props {
  spec: ModelSpec
  params: Record<string, number>
  initial: Record<string, number>
  tEnd: number
  onParam: (name: string, value: number) => void
  onInitial: (name: string, value: number) => void
  onTEnd: (value: number) => void
  onReset: () => void
  onCollapse?: () => void
}

export default function ParamSliders({
  spec,
  params,
  initial,
  tEnd,
  onParam,
  onInitial,
  onTEnd,
  onReset,
  onCollapse,
}: Props) {
  const tStart = spec.time_span?.t_start ?? 0

  return (
    <section className="rail-section">
      <div className="rail-head">
        <h2>Parameters</h2>
        <div className="rail-head-actions">
          <button className="small-btn" onClick={onReset} title="Back to the paper's values">
            Reset
          </button>
          {onCollapse && (
            <button className="icon-btn" onClick={onCollapse} title="Hide (more room for plots)">
              «
            </button>
          )}
        </div>
      </div>

      {spec.parameters.length === 0 && <p className="muted small">This model has no parameters.</p>}

      {spec.parameters.map((p) => {
        const v = params[p.name] ?? p.default
        return (
          <div key={p.name} className="slider-row" title={p.description}>
            <div className="slider-label">
              <span className="mono">{p.name}</span>
              <span className="slider-value">
                {fmt(v)}{' '}
                {p.units && p.units !== 'dimensionless' && <span className="muted">{p.units}</span>}
              </span>
            </div>
            <input
              type="range"
              min={p.min}
              max={p.max}
              step={sliderStep(p.min, p.max)}
              value={v}
              onChange={(e) => onParam(p.name, Number(e.target.value))}
            />
            <div className="slider-range muted">
              <span>{fmt(p.min)}</span>
              <span className="desc">{p.description}</span>
              <span>{fmt(p.max)}</span>
            </div>
          </div>
        )
      })}

      {spec.kind === 'eigen' ? (
        <p className="muted small">
          An eigenvalue problem has no initial conditions or run length: each slider change solves for the{' '}
          {spec.eigen?.n_modes ?? 6} lowest modes again.
        </p>
      ) : (
      <>
      <h3>{spec.kind === 'pde1d' ? 'Run length' : 'Initial conditions'}</h3>
      <div className="ic-grid">
        {spec.state_variables.map((s) => (
          <label key={s.name} className="ic">
            <span className="mono">{spec.kind === 'map' ? `${s.name}[0]` : `${s.name}(0)`}</span>
            <NumberField value={initial[s.name] ?? s.initial_value} onChange={(v) => onInitial(s.name, v)} />
          </label>
        ))}
        <label className="ic">
          <span className="mono">{spec.kind === 'map' ? 'iterations' : `${spec.independent_var} end`}</span>
          <NumberField
            value={tEnd}
            min={tStart}
            onChange={(v) => {
              // A map runs a whole number of iterations, at most 20000.
              const w = spec.kind === 'map' ? Math.min(Math.round(v), tStart + 20000) : v
              if (w > tStart) onTEnd(w)
            }}
          />
        </label>
      </div>
      </>
      )}
    </section>
  )
}
