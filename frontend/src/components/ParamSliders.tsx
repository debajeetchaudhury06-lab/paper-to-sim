import type { ModelSpec } from '../types'
import { fmt, sliderStep } from '../format'

interface Props {
  spec: ModelSpec
  params: Record<string, number>
  initial: Record<string, number>
  tEnd: number
  onParam: (name: string, value: number) => void
  onInitial: (name: string, value: number) => void
  onTEnd: (value: number) => void
  onReset: () => void
}

/** Number input that ignores half-typed values like "-" or "1e" instead of sending NaN. */
function NumberField({ value, onChange, min }: { value: number; onChange: (v: number) => void; min?: number }) {
  return (
    <input
      type="number"
      className="num"
      defaultValue={value}
      key={value} // re-sync when changed from outside (e.g. reset)
      min={min}
      step="any"
      onBlur={(e) => {
        const v = Number(e.target.value)
        if (e.target.value.trim() !== '' && Number.isFinite(v)) onChange(v)
        else e.target.value = String(value)
      }}
      onKeyDown={(e) => {
        if (e.key === 'Enter') (e.target as HTMLInputElement).blur()
      }}
    />
  )
}

export default function ParamSliders({ spec, params, initial, tEnd, onParam, onInitial, onTEnd, onReset }: Props) {
  const tStart = spec.time_span?.t_start ?? 0

  return (
    <section className="card">
      <div className="summary-head">
        <h2>Parameters</h2>
        <button className="small-btn" onClick={onReset}>
          Reset
        </button>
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

      <h3>Initial conditions</h3>
      <div className="ic-grid">
        {spec.state_variables.map((s) => (
          <label key={s.name} className="ic">
            <span className="mono">{s.name}(0)</span>
            <NumberField value={initial[s.name] ?? s.initial_value} onChange={(v) => onInitial(s.name, v)} />
          </label>
        ))}
        <label className="ic">
          <span className="mono">{spec.independent_var} end</span>
          <NumberField
            value={tEnd}
            min={tStart}
            onChange={(v) => {
              if (v > tStart) onTEnd(v)
            }}
          />
        </label>
      </div>
    </section>
  )
}
