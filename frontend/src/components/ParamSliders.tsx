import { useState, type CSSProperties } from 'react'
import type { ModelSpec, Parameter } from '../types'
import { fmt, sliderStep } from '../format'
import { Symbol } from '../lib/symbols'
import NumberField from './NumberField'

/** A critical value of one parameter: what the paper states, and what the app computed if that check has run. */
export interface CriticalValue {
  parameter: string
  quantity: string
  paper: number
  computed: number | null
  uncertainty: number | null
}

/** Slider values as the paper has them (from the spec as first loaded, before any edit). */
export interface PaperValues {
  params: Record<string, number>
  initial: Record<string, number>
  tEnd: number
}

export interface SliderProps {
  spec: ModelSpec
  params: Record<string, number>
  initial: Record<string, number>
  tEnd: number
  paper: PaperValues
  critical: CriticalValue[]
  onParam: (name: string, value: number) => void
  onInitial: (name: string, value: number) => void
  onTEnd: (value: number) => void
  onReset: () => void
  onCollapse?: () => void
}

function Revert({ to, what, onClick }: { to: string; what: string; onClick: () => void }) {
  return (
    <button className="revert" onClick={onClick} title={`Back to the paper's value, ${to}`} aria-label={`Revert ${what} to ${to}`}>
      ↺
    </button>
  )
}

/** One parameter: symbol, typed value with units, slider with paper / critical marks, range. */
function ParamRow({
  p,
  value,
  paper,
  critical,
  onChange,
}: {
  p: Parameter
  value: number
  paper: number | undefined
  critical: CriticalValue[]
  onChange: (v: number) => void
}) {
  const [note, setNote] = useState<string | null>(null)
  const at = (v: number) => (p.max > p.min ? Math.min(1, Math.max(0, (v - p.min) / (p.max - p.min))) : 0)
  const inRange = (v: number) => v >= p.min && v <= p.max
  const units = p.units && p.units !== 'dimensionless' ? p.units : ''
  const changed = paper !== undefined && value !== paper
  // Shown to 6 digits; leaving the field untouched never rounds the real value.
  const shown = String(Number(value.toPrecision(6)))

  const set = (v: number) => {
    setNote(null)
    onChange(v)
  }
  const commit = (el: HTMLInputElement) => {
    const raw = el.value.trim()
    if (raw === shown) return setNote(null)
    const v = Number(raw)
    if (raw !== '' && Number.isFinite(v) && inRange(v)) return set(v)
    el.value = shown
    setNote(`Enter a number from ${fmt(p.min)} to ${fmt(p.max)}. To go further, change the range in Details, Edit.`)
  }

  return (
    <div className={`slider-row${changed ? ' changed' : ''}`}>
      <div className="slider-label">
        <Symbol name={p.name} />
        <span className="slider-value">
          {changed && <Revert to={`${fmt(paper)}${units ? ` ${units}` : ''}`} what={p.name} onClick={() => set(paper)} />}
          <input
            type="text"
            inputMode="decimal"
            className="readout"
            aria-label={`${p.name} value`}
            defaultValue={shown}
            key={shown}
            onBlur={(e) => commit(e.target)}
            onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
          />
          {units && <span className="unit">{units}</span>}
        </span>
      </div>
      {p.description && <div className="slider-desc">{p.description}</div>}
      <div className="track" style={{ '--fill': `calc(7px + ${at(value)} * (100% - 14px))` } as CSSProperties}>
        {paper !== undefined && inRange(paper) && (
          <span className="mark mark-paper" style={{ '--at': at(paper) } as CSSProperties} />
        )}
        {critical.map((c) => (
          <span key={c.quantity}>
            {inRange(c.paper) && <span className="mark mark-threshold" style={{ '--at': at(c.paper) } as CSSProperties} />}
            {c.computed !== null && inRange(c.computed) && (
              <span className="mark mark-computed" style={{ '--at': at(c.computed) } as CSSProperties} />
            )}
          </span>
        ))}
        <input
          type="range"
          aria-label={p.name}
          min={p.min}
          max={p.max}
          step={sliderStep(p.min, p.max)}
          value={value}
          onChange={(e) => set(Number(e.target.value))}
        />
      </div>
      <div className="slider-range">
        <span>{fmt(p.min)}</span>
        <span>{fmt(p.max)}</span>
      </div>
      {(changed || critical.length > 0) && (
        <div className="mark-key">
          {changed && (
            <span className="key-paper">
              paper <span className="mono">{fmt(paper)}</span>
            </span>
          )}
          {critical.map((c) => (
            <span key={c.quantity} className="key-threshold" title={c.quantity}>
              critical <span className="mono">{Number(c.paper.toPrecision(6))}</span>
              {!inRange(c.paper) && ' (off this range)'}
              {c.computed !== null && (
                <span className="key-computed">
                  {' '}
                  computed <span className="mono">{Number(c.computed.toPrecision(6))}</span>
                </span>
              )}
            </span>
          ))}
        </div>
      )}
      {note && <div className="range-note">{note}</div>}
    </div>
  )
}

export default function ParamSliders({
  spec,
  params,
  initial,
  tEnd,
  paper,
  critical,
  onParam,
  onInitial,
  onTEnd,
  onReset,
  onCollapse,
}: SliderProps) {
  const tStart = spec.time_span?.t_start ?? 0
  const isMap = spec.kind === 'map'
  const anyChanged =
    spec.parameters.some((p) => p.name in paper.params && (params[p.name] ?? p.default) !== paper.params[p.name]) ||
    spec.state_variables.some((s) => s.name in paper.initial && (initial[s.name] ?? s.initial_value) !== paper.initial[s.name]) ||
    tEnd !== paper.tEnd
  const unitOf = (u: string | null | undefined) => (u && u !== 'dimensionless' ? u : '')

  return (
    <section className="rail-section">
      <div className="rail-head">
        <h2>Parameters</h2>
        <div className="rail-head-actions">
          <button className="small-btn" onClick={onReset} disabled={!anyChanged} title="Set every slider, initial value and the run length back to the paper's values">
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

      {spec.parameters.map((p) => (
        <ParamRow
          key={p.name}
          p={p}
          value={params[p.name] ?? p.default}
          paper={paper.params[p.name]}
          critical={critical.filter((c) => c.parameter === p.name)}
          onChange={(v) => onParam(p.name, v)}
        />
      ))}

      {spec.kind === 'eigen' ? (
        <p className="muted small">
          An eigenvalue problem has no initial conditions or run length: each slider change solves for the{' '}
          {spec.eigen?.n_modes ?? 6} lowest modes again.
        </p>
      ) : (
        <>
          <h3>{spec.kind === 'pde1d' || spec.kind === 'network' ? 'Run length' : 'Initial conditions'}</h3>
          <div className="ic-grid">
            {spec.state_variables.map((s) => {
              const v = initial[s.name] ?? s.initial_value
              const from = paper.initial[s.name]
              const changed = from !== undefined && v !== from
              return (
                <div key={s.name} className={`ic${changed ? ' changed' : ''}`} title={s.description}>
                  <span className="ic-name">
                    <span className="mono">{isMap ? `${s.name}[0]` : `${s.name}(0)`}</span>
                    {changed && <Revert to={fmt(from)} what={`${s.name}(0)`} onClick={() => onInitial(s.name, from)} />}
                  </span>
                  <NumberField label={`${s.name} initial value`} value={v} onChange={(x) => onInitial(s.name, x)} />
                  {unitOf(s.units) && <span className="unit">{s.units}</span>}
                </div>
              )
            })}
            <div className={`ic${tEnd !== paper.tEnd ? ' changed' : ''}`}>
              <span className="ic-name">
                <span className="mono">{isMap ? 'iterations' : `${spec.independent_var} end`}</span>
                {tEnd !== paper.tEnd && <Revert to={fmt(paper.tEnd)} what="run length" onClick={() => onTEnd(paper.tEnd)} />}
              </span>
              <NumberField
                label="run length"
                value={tEnd}
                min={tStart}
                onChange={(v) => {
                  // A map runs a whole number of iterations, at most 20000.
                  const w = isMap ? Math.min(Math.round(v), tStart + 20000) : v
                  if (w > tStart) onTEnd(w)
                }}
              />
              {!isMap && unitOf(spec.time_units) && <span className="unit">{spec.time_units}</span>}
            </div>
          </div>
        </>
      )}
    </section>
  )
}
