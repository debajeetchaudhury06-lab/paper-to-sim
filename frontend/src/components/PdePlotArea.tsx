import { useEffect, useMemo, useRef, useState } from 'react'
import type { ModelSpec, SimulateResponse, Theme } from '../types'
import { fmt } from '../format'
import { plotBase, SERIES_COLORS } from '../theme'
import PaperOverlay from './PaperOverlay'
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

type Tab = 'heatmap' | 'profile' | 'surface' | 'probe' | 'paper' | 'sweep'

const MAX_SURFACE = 120 // per axis; keeps the WebGL surface responsive

function stride(n: number, max: number) {
  return Math.max(1, Math.ceil(n / max))
}

/** Plots for 1D PDE models: x-t heatmap, animated profile, 3D surface, probe time series. */
export default function PdePlotArea({ spec, result, theme, simulating, status, simError, params, initial, tEnd }: Props) {
  const pde = spec.pde!
  const fieldNames = pde.fields.map((f) => f.name)
  const [tab, setTab] = useState<Tab>('heatmap')
  const [field, setField] = useState(fieldNames[0])
  const [ti, setTi] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [probeX, setProbeX] = useState((pde.x_min + pde.x_max) / 2)
  const hostRef = useRef<HTMLDivElement>(null)
  const [fullscreen, setFullscreen] = useState(false)
  const base = plotBase(theme)
  const colors = SERIES_COLORS[theme]
  const xv = pde.space_var
  const tv = spec.independent_var
  const hasCurves = spec.reference_curves.length > 0

  // New model: reset view state.
  useEffect(() => {
    setField(fieldNames[0])
    setTi(0)
    setPlaying(false)
    setProbeX((pde.x_min + pde.x_max) / 2)
    setTab((t) => (t === 'paper' && !hasCurves ? 'heatmap' : t))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [spec.title])

  const nT = result?.t.length ?? 0
  useEffect(() => {
    if (ti >= nT && nT > 0) setTi(nT - 1)
  }, [nT, ti])

  // Play: step through saved times at about 30 frames per second, looping.
  useEffect(() => {
    if (!playing || nT === 0) return
    const step = Math.max(1, Math.round(nT / 150))
    const id = setInterval(() => setTi((i) => (i + step >= nT ? 0 : i + step)), 33)
    return () => clearInterval(id)
  }, [playing, nT])

  useEffect(() => {
    const onChange = () => setFullscreen(document.fullscreenElement === hostRef.current)
    document.addEventListener('fullscreenchange', onChange)
    return () => document.removeEventListener('fullscreenchange', onChange)
  }, [])

  const Z = result?.fields[field] ?? []
  const [zMin, zMax] = useMemo(() => {
    let lo = Infinity
    let hi = -Infinity
    for (const row of Z) for (const v of row) {
      if (v < lo) lo = v
      if (v > hi) hi = v
    }
    const pad = (hi - lo) * 0.05 || 1
    return [lo - pad, hi + pad]
  }, [Z])
  const diverging = zMin < 0 && zMax > 0
  const colorscale = diverging ? 'RdBu' : theme === 'dark' ? 'Inferno' : 'Viridis'
  const probeIndex = useMemo(() => {
    if (!result) return 0
    let best = 0
    result.x.forEach((x, i) => {
      if (Math.abs(x - probeX) < Math.abs(result.x[best] - probeX)) best = i
    })
    return best
  }, [result, probeX])

  const common = {
    autosize: true,
    paper_bgcolor: base.paper_bgcolor,
    plot_bgcolor: base.plot_bgcolor,
    font: base.font,
    hoverlabel: base.hoverlabel,
  }

  let plot: React.ReactNode = null
  if (result) {
    if (tab === 'heatmap') {
      plot = (
        <Plot
          data={[
            {
              type: 'heatmap',
              x: result.x,
              y: result.t,
              z: Z,
              colorscale,
              zmid: diverging ? 0 : undefined,
              colorbar: { title: { text: field }, thickness: 14 },
              hovertemplate: `${xv}=%{x:.3g}<br>${tv}=%{y:.3g}<br>${field}=%{z:.4g}<extra></extra>`,
            },
          ]}
          layout={{
            ...common,
            margin: { l: 64, r: 16, t: 16, b: 48 },
            xaxis: { ...base.axis, title: { text: xv } },
            yaxis: { ...base.axis, title: { text: tv } },
            uirevision: `${spec.title}-heat-${field}`,
          }}
          config={{ responsive: true, displaylogo: false }}
          style={{ width: '100%', height: '100%' }}
          useResizeHandler
        />
      )
    } else if (tab === 'profile') {
      plot = (
        <div className="profile-wrap">
          <div className="profile-plot">
            <Plot
              data={[
                {
                  x: result.x,
                  y: Z[0],
                  type: 'scatter',
                  mode: 'lines',
                  name: `${tv} = ${fmt(result.t[0])}`,
                  line: { color: theme === 'dark' ? 'rgba(148,163,184,0.45)' : 'rgba(100,116,139,0.5)', width: 1.5, dash: 'dot' },
                },
                ...fieldNames.map((n, k) => ({
                  x: result.x,
                  y: result.fields[n][Math.min(ti, nT - 1)],
                  type: 'scatter',
                  mode: 'lines',
                  name: n,
                  visible: n === field || fieldNames.length === 1 ? true : 'legendonly',
                  line: { color: colors[k % colors.length], width: 2.4 },
                })),
              ]}
              layout={{
                ...common,
                margin: { l: 64, r: 16, t: 28, b: 48 },
                xaxis: { ...base.axis, title: { text: xv } },
                yaxis: { ...base.axis, title: { text: field }, range: [zMin, zMax] },
                legend: { orientation: 'h', x: 0, y: 1.08 },
                uirevision: `${spec.title}-profile`,
              }}
              config={{ responsive: true, displaylogo: false }}
              style={{ width: '100%', height: '100%' }}
              useResizeHandler
            />
          </div>
          <div className="scrubber">
            <button className="icon-btn" onClick={() => setPlaying((p) => !p)} title={playing ? 'Pause' : 'Play'}>
              {playing ? '❚❚' : '▶'}
            </button>
            <input
              type="range"
              min={0}
              max={Math.max(0, nT - 1)}
              value={Math.min(ti, nT - 1)}
              onChange={(e) => {
                setPlaying(false)
                setTi(Number(e.target.value))
              }}
            />
            <span className="mono scrub-label">
              {tv} = {fmt(result.t[Math.min(ti, nT - 1)])}
            </span>
          </div>
        </div>
      )
    } else if (tab === 'surface') {
      const sx = stride(result.x.length, MAX_SURFACE)
      const st = stride(nT, MAX_SURFACE)
      const xs = result.x.filter((_, i) => i % sx === 0)
      const ts = result.t.filter((_, i) => i % st === 0)
      const zs = Z.filter((_, i) => i % st === 0).map((row) => row.filter((_, j) => j % sx === 0))
      plot = (
        <Plot
          data={[
            {
              type: 'surface',
              x: xs,
              y: ts,
              z: zs,
              colorscale,
              showscale: false,
              hovertemplate: `${xv}=%{x:.3g}<br>${tv}=%{y:.3g}<br>${field}=%{z:.4g}<extra></extra>`,
            },
          ]}
          layout={{
            ...common,
            margin: { l: 0, r: 0, t: 0, b: 0 },
            scene: {
              xaxis: { ...base.scene.xaxis, title: { text: xv } },
              yaxis: { ...base.scene.yaxis, title: { text: tv } },
              zaxis: { ...base.scene.zaxis, title: { text: field } },
              aspectmode: 'manual',
              aspectratio: { x: 1.4, y: 1.4, z: 0.7 },
            },
            uirevision: `${spec.title}-surface`,
          }}
          config={{ responsive: true, displaylogo: false }}
          style={{ width: '100%', height: '100%' }}
          useResizeHandler
        />
      )
    } else if (tab === 'probe') {
      plot = (
        <div className="profile-wrap">
          <div className="profile-plot">
            <Plot
              data={fieldNames.map((n, k) => ({
                x: result.t,
                y: result.fields[n].map((row) => row[probeIndex]),
                type: 'scatter',
                mode: 'lines',
                name: n,
                line: { color: colors[k % colors.length], width: 2 },
              }))}
              layout={{
                ...common,
                margin: { l: 64, r: 16, t: 28, b: 48 },
                xaxis: { ...base.axis, title: { text: tv } },
                yaxis: { ...base.axis },
                legend: { orientation: 'h', x: 0, y: 1.08 },
                hovermode: 'x unified',
                uirevision: `${spec.title}-probe`,
              }}
              config={{ responsive: true, displaylogo: false }}
              style={{ width: '100%', height: '100%' }}
              useResizeHandler
            />
          </div>
          <div className="scrubber">
            <span className="muted small">probe at</span>
            <input
              type="range"
              min={pde.x_min}
              max={pde.x_max}
              step={(pde.x_max - pde.x_min) / 400}
              value={probeX}
              onChange={(e) => setProbeX(Number(e.target.value))}
            />
            <span className="mono scrub-label">
              {xv} = {fmt(result.x[probeIndex])}
            </span>
          </div>
        </div>
      )
    } else if (hasCurves) {
      plot = <PaperOverlay spec={spec} result={result} theme={theme} />
    }
  }

  const tabs: { id: Tab; label: string; show: boolean }[] = [
    { id: 'heatmap', label: 'Heatmap', show: true },
    { id: 'profile', label: 'Profile ▶', show: true },
    { id: 'surface', label: 'Surface 3D', show: true },
    { id: 'probe', label: 'Probe', show: true },
    { id: 'paper', label: 'vs Paper', show: hasCurves },
    { id: 'sweep', label: 'Sweep', show: spec.parameters.length > 0 },
  ]
  const [sweepOpened, setSweepOpened] = useState(false)
  useEffect(() => {
    if (tab === 'sweep') setSweepOpened(true)
  }, [tab])

  return (
    <div className="stage-inner" ref={hostRef}>
      <div className="tabbar">
        <div className="tabs" role="tablist">
          {tabs
            .filter((t) => t.show)
            .map((t) => (
              <button key={t.id} role="tab" className={tab === t.id ? 'tab active' : 'tab'} onClick={() => setTab(t.id)}>
                {t.label}
              </button>
            ))}
        </div>
        <div className="tab-tools">
          {fieldNames.length > 1 && ['heatmap', 'profile', 'surface'].includes(tab) && (
            <label>
              field
              <select value={field} onChange={(e) => setField(e.target.value)}>
                {fieldNames.map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
          )}
          <span className="muted">
            {pde.n_grid} points on [{fmt(pde.x_min)}, {fmt(pde.x_max)}]
          </span>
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
