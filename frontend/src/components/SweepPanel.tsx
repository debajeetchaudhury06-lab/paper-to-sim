import { useEffect, useMemo, useRef, useState } from 'react'
import { streamSweep } from '../api'
import { plotBase, SERIES_COLORS } from '../theme'
import type { ModelSpec, SweepMeasure, SweepPoint, Theme, ValidationMetric } from '../types'
import { EVENT_METRICS, VALIDATION_METRICS } from '../types'
import NumberField from './NumberField'
import Plot from './Plot'

interface Props {
  spec: ModelSpec
  theme: Theme
  params: Record<string, number>
  initial: Record<string, number>
  tEnd: number
}

type Mode = 'bifurcation' | 'measure'

const METRIC_NAMES: Partial<Record<ValidationMetric, string>> = {
  max: 'maximum',
  min: 'minimum',
  final_value: 'final value',
  amplitude: 'amplitude',
  period: 'period',
  frequency: 'frequency',
  time_average: 'time average',
  rms: 'RMS',
  growth_rate: 'growth rate',
  time_of_max: 'time of maximum',
  lyapunov: 'Lyapunov exponent',
  orbit_period: 'orbit period',
  event_count: 'event count',
  event_rate: 'event rate',
  mean_event_interval: 'mean event interval',
  first_event_time: 'first event time',
  front_speed: 'front speed',
}

/**
 * Run the model at many values of one parameter and plot either a bifurcation diagram (the values a
 * variable keeps visiting after the transient) or one measured quantity. Every other parameter and
 * initial value stays at its current setting. Results stream in as the backend finishes each chunk.
 */
export default function SweepPanel({ spec, theme, params, initial, tEnd }: Props) {
  const isPde = spec.kind === 'pde1d'
  const names = spec.state_variables.map((s) => s.name)
  const firstTarget = spec.validation_targets.find((t) => t.metric && t.metric !== 'equilibrium_value')

  const [param, setParam] = useState(spec.parameters[0]?.name ?? '')
  const pInfo = spec.parameters.find((p) => p.name === param)
  const [low, setLow] = useState(pInfo?.min ?? 0)
  const [high, setHigh] = useState(pInfo?.max ?? 1)
  const [n, setN] = useState(100)
  const isEigen = spec.kind === 'eigen'
  const [mode, setMode] = useState<Mode>(
    isPde || isEigen || spec.events.length > 0 || spec.kind === 'sde' ? 'measure' : 'bifurcation',
  )
  const [eigMode, setEigMode] = useState(1)
  const [variable, setVariable] = useState(names[0] ?? '')
  const [metric, setMetric] = useState<ValidationMetric>(
    spec.kind === 'eigen' ? 'eigenvalue' : (firstTarget?.metric ?? (spec.events.length ? 'event_rate' : 'max')),
  )
  const [expression, setExpression] = useState(firstTarget?.expression ?? names[0] ?? '')
  const [event, setEvent] = useState(spec.events[0]?.name ?? '')
  const isSde = spec.kind === 'sde'
  const [statistic, setStatistic] = useState<'mean' | 'variance' | 'std'>(firstTarget?.statistic ?? 'mean')
  const [points, setPoints] = useState<SweepPoint[]>([])
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [summary, setSummary] = useState('')
  const [ranFor, setRanFor] = useState<{ param: string; mode: Mode; label: string } | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  // A different model makes old results meaningless.
  const modelKey = JSON.stringify({ ...spec, assumptions: [] })
  useEffect(() => {
    abortRef.current?.abort()
    setPoints([])
    setProgress(null)
    setRanFor(null)
    setSummary('')
    setError(null)
  }, [modelKey])

  useEffect(() => () => abortRef.current?.abort(), [])

  const pickParam = (name: string) => {
    setParam(name)
    const p = spec.parameters.find((q) => q.name === name)
    if (p) {
      setLow(p.min)
      setHigh(p.max)
    }
  }

  const metrics = VALIDATION_METRICS.filter((m) => {
    if (isEigen || m === 'eigenvalue') return isEigen && m === 'eigenvalue'
    if (m === 'equilibrium_value' || m === 'value_at' || m === 'time_of_first_local_max' || m === 'first_local_max')
      return false
    if (EVENT_METRICS.has(m)) return spec.events.length > 0
    if (m === 'orbit_period') return spec.kind === 'map'
    if (m === 'front_speed') return isPde
    if (m === 'lyapunov') return !isPde && spec.events.length === 0 && spec.kind !== 'dde' && spec.kind !== 'sde'
    return true
  })
  const isEventMetric = EVENT_METRICS.has(metric)

  const run = async () => {
    abortRef.current?.abort()
    const ctrl = new AbortController()
    abortRef.current = ctrl
    let measure: SweepMeasure | null = null
    if (mode === 'measure') {
      measure = isEigen
        ? { metric: 'eigenvalue', mode: eigMode }
        : isEventMetric
        ? { metric, event }
        : { metric, expression, ...(isPde ? { at_x: firstTarget?.at_x ?? spec.pde?.x_min ?? 0 } : {}) }
      if (metric === 'front_speed') measure.level = firstTarget?.level ?? 0.5
      if (isSde) measure.statistic = statistic
    }
    const label =
      mode === 'bifurcation'
        ? spec.kind === 'map'
          ? `${variable} (iterates after the transient)`
          : `${variable} (local maxima after the transient)`
        : isEigen
          ? `${spec.eigen?.eigenvalue_name ?? 'eigenvalue'} of mode ${eigMode}`
          : `${METRIC_NAMES[metric] ?? metric} of ${isSde && statistic !== 'mean' ? `${statistic} of ` : ''}${
            isEventMetric ? event : expression
          }`
    setPoints([])
    setError(null)
    setSummary('')
    setRunning(true)
    setProgress({ done: 0, total: n })
    setRanFor({ param, mode, label })
    const t0 = performance.now()
    try {
      await streamSweep(
        {
          spec,
          parameter: param,
          low,
          high,
          n,
          mode,
          variable: mode === 'bifurcation' ? variable : null,
          measure,
          params,
          initial,
          t_end: tEnd,
        },
        (m) => {
          if (m.type === 'points') {
            setPoints((prev) => [...prev, ...m.points])
            setProgress({ done: m.done, total: m.total })
          } else {
            setSummary(
              m.stopped || `${m.done} runs in ${m.elapsed.toFixed(1)} s`,
            )
          }
        },
        ctrl.signal,
      )
    } catch (err) {
      if ((err as Error).name !== 'AbortError') setError(err instanceof Error ? err.message : String(err))
      else setSummary(`stopped after ${((performance.now() - t0) / 1000).toFixed(1)} s`)
    } finally {
      if (abortRef.current === ctrl) setRunning(false)
    }
  }

  const stop = () => {
    abortRef.current?.abort()
    setRunning(false)
  }

  const sorted = useMemo(() => [...points].sort((a, b) => a.value - b.value), [points])
  const failed = sorted.filter((p) => p.error)
  const base = plotBase(theme)
  const colors = SERIES_COLORS[theme]
  const current = params[ranFor?.param ?? param] ?? spec.parameters.find((p) => p.name === (ranFor?.param ?? param))?.default

  const data =
    ranFor?.mode === 'bifurcation'
      ? [
          {
            x: sorted.flatMap((p) => (p.points ?? []).map(() => p.value)),
            y: sorted.flatMap((p) => p.points ?? []),
            type: 'scattergl',
            mode: 'markers',
            marker: { color: colors[0], size: 2, opacity: 0.7 },
            hovertemplate: `${ranFor.param}=%{x:.5g}<br>${variable}=%{y:.4g}<extra></extra>`,
          },
        ]
      : [
          {
            x: sorted.filter((p) => p.y !== undefined).map((p) => p.value),
            y: sorted.filter((p) => p.y !== undefined).map((p) => p.y as number),
            type: 'scatter',
            mode: 'lines+markers',
            line: { color: colors[0], width: 1.6 },
            marker: { color: colors[0], size: 4 },
            hovertemplate: `${ranFor?.param ?? param}=%{x:.5g}<br>%{y:.5g}<extra></extra>`,
          },
        ]

  return (
    <div className="sweep">
      <div className="sweep-controls">
        <label>
          <span className="small muted">vary</span>
          <select value={param} onChange={(e) => pickParam(e.target.value)}>
            {spec.parameters.map((p) => (
              <option key={p.name} value={p.name}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="small muted">from</span>
          <NumberField value={low} onChange={(v) => setLow(v)} />
        </label>
        <label>
          <span className="small muted">to</span>
          <NumberField value={high} onChange={(v) => setHigh(v)} />
        </label>
        <label>
          <span className="small muted">values</span>
          <select value={n} onChange={(e) => setN(Number(e.target.value))}>
            {[25, 50, 100, 200].map((k) => (
              <option key={k} value={k}>
                {k}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="small muted">plot</span>
          <select value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
            {!isPde && !isEigen && <option value="bifurcation">bifurcation diagram</option>}
            <option value="measure">a measured quantity</option>
          </select>
        </label>
        {mode === 'bifurcation' ? (
          <label>
            <span className="small muted">of</span>
            <select value={variable} onChange={(e) => setVariable(e.target.value)}>
              {names.map((v) => (
                <option key={v} value={v}>
                  {v}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <>
            <label>
              <span className="small muted">measure</span>
              <select value={metric} onChange={(e) => setMetric(e.target.value as ValidationMetric)}>
                {metrics.map((m) => (
                  <option key={m} value={m}>
                    {METRIC_NAMES[m] ?? m}
                  </option>
                ))}
              </select>
            </label>
            {isEigen && (
              <label>
                <span className="small muted">mode</span>
                <select value={eigMode} onChange={(e) => setEigMode(Number(e.target.value))}>
                  {Array.from({ length: spec.eigen?.n_modes ?? 6 }, (_, i) => i + 1).map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {isSde && (
              <label>
                <span className="small muted">of the</span>
                <select value={statistic} onChange={(e) => setStatistic(e.target.value as 'mean' | 'variance' | 'std')}>
                  <option value="mean">mean</option>
                  <option value="variance">variance</option>
                  <option value="std">std</option>
                </select>
              </label>
            )}
            {isEventMetric ? (
              <label>
                <span className="small muted">of event</span>
                <select value={event} onChange={(e) => setEvent(e.target.value)}>
                  {spec.events.map((ev) => (
                    <option key={ev.name} value={ev.name}>
                      {ev.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : metric !== 'lyapunov' && !isEigen ? (
              <label>
                <span className="small muted">of</span>
                <input className="text mono sweep-expr" value={expression} onChange={(e) => setExpression(e.target.value)} />
              </label>
            ) : null}
          </>
        )}
        {running ? (
          <button onClick={stop}>Stop</button>
        ) : (
          <button className="primary" disabled={!param || !(high > low)} onClick={run}>
            Run sweep
          </button>
        )}
        <span className="muted small sweep-status">
          {running && progress ? `${progress.done} / ${progress.total} runs…` : summary}
          {failed.length > 0 && !running ? ` · ${failed.length} failed` : ''}
        </span>
      </div>

      {error && <div className="warning small">{error}</div>}
      {failed.length > 0 && !running && (
        <div className="muted small sweep-failed" title={failed.map((p) => `${p.value}: ${p.error}`).join('\n')}>
          Gaps: {failed.length} value{failed.length === 1 ? '' : 's'} could not be solved or measured (first:{' '}
          {param} = {failed[0].value.toPrecision(4)}: {failed[0].error}).
        </div>
      )}

      <div className="sweep-plot">
        {ranFor ? (
          <Plot
            data={data}
            layout={{
              autosize: true,
              margin: { l: 64, r: 16, t: 16, b: 48 },
              paper_bgcolor: base.paper_bgcolor,
              plot_bgcolor: base.plot_bgcolor,
              font: base.font,
              hoverlabel: base.hoverlabel,
              showlegend: false,
              uirevision: `${spec.title}-${ranFor.param}-${ranFor.mode}-${ranFor.label}`,
              xaxis: { ...base.axis, title: { text: ranFor.param } },
              yaxis: { ...base.axis, title: { text: ranFor.label } },
              shapes:
                current !== undefined
                  ? [
                      {
                        type: 'line',
                        xref: 'x',
                        yref: 'paper',
                        x0: current,
                        x1: current,
                        y0: 0,
                        y1: 1,
                        line: { color: colors[1], width: 1.2, dash: 'dash' },
                      },
                    ]
                  : [],
              annotations:
                current !== undefined
                  ? [
                      {
                        x: current,
                        y: 1,
                        xref: 'x',
                        yref: 'paper',
                        text: 'current',
                        showarrow: false,
                        yanchor: 'bottom',
                        font: { size: 11, color: colors[1] },
                      },
                    ]
                  : [],
            }}
            config={{ responsive: true, displaylogo: false }}
            style={{ width: '100%', height: '100%' }}
            useResizeHandler
          />
        ) : (
          <div className="sweep-empty muted">
            <p>
              Run the model at many values of one parameter. Every other parameter and initial value stays at its
              current setting.
            </p>
            <p className="small">
              {spec.kind === 'map'
                ? 'Try a bifurcation diagram of the map over its whole parameter range.'
                : spec.events.length
                  ? 'Try measuring the event rate: for a neuron this is its firing rate against input.'
                  : 'A bifurcation diagram plots the peaks the variable keeps reaching; a measured quantity can be any check metric.'}
            </p>
          </div>
        )}
      </div>
    </div>
  )
}
