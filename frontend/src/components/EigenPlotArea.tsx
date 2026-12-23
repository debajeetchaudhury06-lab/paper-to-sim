import { useEffect, useRef, useState, type ReactElement } from 'react'
import { fmt } from '../format'
import { plotBase, SERIES_COLORS } from '../theme'
import type { ModelSpec, SimulateResponse, Theme } from '../types'
import Plot from './Plot'
import SweepPanel from './SweepPanel'

interface Props {
  spec: ModelSpec
  result: SimulateResponse | null
  theme: Theme
  simulating: boolean
  status: string
  simError: string | null
  params: Record<string, number>
  initial: Record<string, number>
  tEnd: number
}

type Tab = 'modes' | 'spectrum' | 'sweep'

/**
 * Plots for eigenvalue problems. For a Schrodinger-type problem (y'' plus a potential, plain weight) the
 * Modes tab draws the potential with each eigenfunction raised to its eigenvalue: the textbook picture of
 * energy levels. Otherwise the mode shapes are stacked. The Spectrum tab shows the eigenvalues against
 * the mode number, with the paper's values where a check gives them directly.
 */
export default function EigenPlotArea({ spec, result, theme, simulating, status, simError, params, initial, tEnd }: Props) {
  const e = spec.eigen!
  const [tab, setTab] = useState<Tab>('modes')
  const [shown, setShown] = useState(Math.min(e.n_modes, 6))
  const hostRef = useRef<HTMLDivElement>(null)
  const [fullscreen, setFullscreen] = useState(false)
  const [sweepOpened, setSweepOpened] = useState(false)
  useEffect(() => {
    if (tab === 'sweep') setSweepOpened(true)
  }, [tab])
  useEffect(() => {
    const onChange = () => setFullscreen(document.fullscreenElement === hostRef.current)
    document.addEventListener('fullscreenchange', onChange)
    return () => document.removeEventListener('fullscreenchange', onChange)
  }, [])

  const base = plotBase(theme)
  const colors = SERIES_COLORS[theme]
  const out = result?.eigen ?? null
  const lam = e.eigenvalue_name
  const fn = e.function

  let plot: ReactElement | null = null
  if (out && tab === 'modes') {
    const k = Math.min(shown, out.values.length)
    const vals = out.values.slice(0, k)
    const ladder = out.potential !== null
    const traces: Record<string, unknown>[] = []
    let yRange: [number, number] | undefined
    if (ladder) {
      // Scale each mode to 40% of the gap to its nearest neighbouring level, so modes never overlap
      // even when levels bunch up (hydrogen: -1/2n^2).
      const gaps = vals.slice(1).map((v, i) => v - vals[i])
      const fallback = Math.abs(vals[0]) || 1
      const localGap = (j: number) => {
        const g = [gaps[j - 1], gaps[j]].filter((x) => x !== undefined && x > 0) as number[]
        return g.length ? Math.min(...g) : fallback
      }
      const first = gaps[0] ?? fallback
      const last = gaps[gaps.length - 1] ?? fallback
      const span = Math.max(...vals) - Math.min(...vals) || fallback
      const lo = Math.min(...vals) - Math.max(0.8 * first, 0.06 * span)
      const hi = Math.max(...vals) + Math.max(1.5 * last, 0.12 * span)
      yRange = [lo, hi]
      traces.push({
        x: out.x,
        y: out.potential,
        type: 'scatter',
        mode: 'lines',
        name: 'potential',
        line: { color: theme === 'dark' ? '#94a3b8' : '#64748b', width: 2 },
        connectgaps: false,
        hovertemplate: `${e.space_var}=%{x:.4g}<br>V=%{y:.4g}<extra></extra>`,
      })
      vals.forEach((v, j) => {
        const y = out.modes[j]
        const amp = Math.max(...y.map(Math.abs)) || 1
        const c = colors[j % colors.length]
        traces.push(
          {
            x: [out.x[0], out.x[out.x.length - 1]],
            y: [v, v],
            type: 'scatter',
            mode: 'lines',
            line: { color: c, width: 1, dash: 'dot' },
            hoverinfo: 'skip',
            showlegend: false,
          },
          {
            x: out.x,
            y: y.map((q) => v + (0.4 * localGap(j) * q) / amp),
            type: 'scatter',
            mode: 'lines',
            name: `${fn}${j + 1}: ${lam} = ${fmt(v)}`,
            line: { color: c, width: 1.8 },
            hovertemplate: `mode ${j + 1}, ${lam} = ${v.toPrecision(7)}<extra></extra>`,
          },
        )
      })
    } else {
      // Stacked mode shapes, each scaled to unit height and labelled with its eigenvalue.
      vals.forEach((v, j) => {
        const y = out.modes[j]
        const amp = Math.max(...y.map(Math.abs)) || 1
        traces.push({
          x: out.x,
          y: y.map((q) => q / amp - 2.4 * j),
          type: 'scatter',
          mode: 'lines',
          name: `mode ${j + 1}: ${lam} = ${fmt(v)}`,
          line: { color: colors[j % colors.length], width: 2 },
          hovertemplate: `mode ${j + 1}, ${lam} = ${v.toPrecision(7)}<extra></extra>`,
        })
      })
    }
    plot = (
      <Plot
        data={traces}
        layout={{
          autosize: true,
          margin: { l: 64, r: 16, t: 28, b: 48 },
          paper_bgcolor: base.paper_bgcolor,
          plot_bgcolor: base.plot_bgcolor,
          font: base.font,
          hoverlabel: base.hoverlabel,
          legend: { orientation: 'v', x: 1, xanchor: 'right', y: 1 },
          uirevision: `${spec.title}-modes-${ladder}`,
          xaxis: { ...base.axis, title: { text: e.space_var } },
          yaxis: ladder
            ? { ...base.axis, title: { text: `${lam} (levels) and V(${e.space_var})` }, range: yRange }
            : { ...base.axis, title: { text: `mode shapes (each scaled to 1)` }, showticklabels: false, zeroline: false },
        }}
        config={{ responsive: true, displaylogo: false }}
        style={{ width: '100%', height: '100%' }}
        useResizeHandler
      />
    )
  } else if (out && tab === 'spectrum') {
    const n = out.values.map((_, i) => i + 1)
    const paper = spec.validation_targets.filter((t) => t.metric === 'eigenvalue' && t.mode && !t.expression)
    plot = (
      <Plot
        data={[
          {
            x: n,
            y: out.values,
            type: 'scatter',
            mode: 'lines+markers',
            name: 'computed',
            line: { color: colors[0], width: 1.4 },
            marker: { color: colors[0], size: 8 },
            hovertemplate: `mode %{x}<br>${lam} = %{y:.7g}<extra></extra>`,
          },
          ...(paper.length
            ? [
                {
                  x: paper.map((t) => t.mode),
                  y: paper.map((t) => t.expected_value),
                  type: 'scatter',
                  mode: 'markers',
                  name: 'paper',
                  marker: { color: colors[1], size: 14, symbol: 'circle-open', line: { width: 2, color: colors[1] } },
                  hovertemplate: `paper: mode %{x}, ${lam} = %{y:.7g}<extra></extra>`,
                },
              ]
            : []),
        ]}
        layout={{
          autosize: true,
          margin: { l: 64, r: 16, t: 28, b: 48 },
          paper_bgcolor: base.paper_bgcolor,
          plot_bgcolor: base.plot_bgcolor,
          font: base.font,
          hoverlabel: base.hoverlabel,
          legend: { orientation: 'h', x: 0, y: 1.06 },
          uirevision: `${spec.title}-spectrum`,
          xaxis: { ...base.axis, title: { text: 'mode' }, dtick: 1 },
          yaxis: { ...base.axis, title: { text: lam } },
        }}
        config={{ responsive: true, displaylogo: false }}
        style={{ width: '100%', height: '100%' }}
        useResizeHandler
      />
    )
  }

  return (
    <div className="stage-inner" ref={hostRef}>
      <div className="tabbar">
        <div className="tabs" role="tablist">
          {(
            [
              ['modes', 'Modes'],
              ['spectrum', 'Spectrum'],
              ['sweep', 'Sweep'],
            ] as const
          )
            .filter(([id]) => id !== 'sweep' || spec.parameters.length > 0)
            .map(([id, label]) => (
              <button key={id} role="tab" className={tab === id ? 'tab active' : 'tab'} onClick={() => setTab(id)}>
                {label}
              </button>
            ))}
        </div>
        <div className="tab-tools">
          {tab === 'modes' && (
            <label>
              show
              <select value={shown} onChange={(ev) => setShown(Number(ev.target.value))}>
                {Array.from({ length: e.n_modes }, (_, i) => i + 1).map((k) => (
                  <option key={k} value={k}>
                    {k} mode{k > 1 ? 's' : ''}
                  </option>
                ))}
              </select>
            </label>
          )}
          {out && tab !== 'sweep' && (
            <span className="muted eigen-values">
              {lam} = {out.values.slice(0, 4).map((v) => fmt(v)).join(', ')}
              {out.values.length > 4 ? ', …' : ''}
            </span>
          )}
          <span className={`run-status ${simError ? 'bad' : ''}`} title={status}>
            {simulating ? <span className="dot pulse" /> : simError ? '⚠ last change failed' : status}
          </span>
          <button
            className="icon-btn"
            onClick={() => (document.fullscreenElement ? document.exitFullscreen() : hostRef.current?.requestFullscreen?.())}
            title={fullscreen ? 'Exit fullscreen' : 'Fullscreen'}
          >
            {fullscreen ? '⤡' : '⤢'}
          </button>
        </div>
      </div>
      {simError && <pre className="sim-error">{simError}</pre>}
      {sweepOpened && (
        <div className="plot-host" style={{ display: tab === 'sweep' ? undefined : 'none' }}>
          <SweepPanel key={`${spec.title}-${spec.kind}`} spec={spec} theme={theme} params={params} initial={initial} tEnd={tEnd} />
        </div>
      )}
      <div className={`plot-host ${simulating ? 'stale' : ''}`} style={{ display: tab === 'sweep' ? 'none' : undefined }}>
        {!result ? (
          <div className="plot-placeholder">
            <span className="dot pulse" /> Solving...
          </div>
        ) : (
          plot
        )}
      </div>
    </div>
  )
}
