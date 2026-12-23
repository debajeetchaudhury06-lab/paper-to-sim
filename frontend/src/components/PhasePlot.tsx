import type { AnalysisResult, ModelSpec, SimulateResponse, Theme } from '../types'
import { plotBase } from '../theme'
import Plot from './Plot'

interface Props {
  spec: ModelSpec
  result: SimulateResponse
  theme: Theme
  x: string
  y: string
  z: string // '' means 2D
  analysis: AnalysisResult | null
}

const FP_STYLE = {
  stable: { color: '#22c55e', symbol: 'circle' },
  unstable: { color: '#ef4444', symbol: 'x' },
  marginal: { color: '#f59e0b', symbol: 'diamond' },
  unknown: { color: '#94a3b8', symbol: 'circle-open' },
} as const

export default function PhasePlot({ spec, result, theme, x, y, z, analysis }: Props) {
  const base = plotBase(theme)
  // For a map, the orbit is a set of points: joining them would draw lines across the attractor.
  const isMap = spec.kind === 'map'
  // Color the trajectory by time so the direction of motion is visible.
  const colorscale = theme === 'dark' ? 'Plasma' : 'Viridis'
  // Fixed points as markers: where the flow would rest, colored by stability.
  const fps = analysis?.autonomous ? analysis.fixed_points : []
  const fpTraces = (dims: 2 | 3) =>
    (['stable', 'unstable', 'marginal', 'unknown'] as const)
      .map((stab) => {
        const pts = fps.filter((p) => p.stability === stab)
        if (pts.length === 0) return null
        const st = FP_STYLE[stab]
        return {
          x: pts.map((p) => p.coords[x]),
          y: pts.map((p) => p.coords[y]),
          ...(dims === 3 ? { z: pts.map((p) => p.coords[z]) } : {}),
          type: dims === 3 ? 'scatter3d' : 'scatter',
          mode: 'markers',
          name: stab === 'unknown' ? 'equilibrium' : `${stab} fixed point`,
          text: pts.map((p) => p.classification),
          hovertemplate: `%{text}<br>${x}=%{x:.4g}<br>${y}=%{y:.4g}${dims === 3 ? `<br>${z}=%{z:.4g}` : ''}<extra></extra>`,
          marker: {
            color: st.color,
            symbol: st.symbol,
            size: dims === 3 ? 6 : 11,
            line: { color: theme === 'dark' ? '#0b1020' : '#ffffff', width: 1.5 },
          },
        }
      })
      .filter(Boolean) as Record<string, unknown>[]

  const common = {
    autosize: true,
    paper_bgcolor: base.paper_bgcolor,
    plot_bgcolor: base.plot_bgcolor,
    font: base.font,
    hoverlabel: base.hoverlabel,
    uirevision: `${spec.title}-${z ? '3d' : '2d'}`,
    showlegend: false,
  }

  if (z) {
    return (
      <Plot
        data={[
          {
            x: result.states[x],
            y: result.states[y],
            z: result.states[z],
            type: 'scatter3d',
            mode: isMap ? 'markers' : 'lines',
            ...(isMap
              ? { marker: { color: result.t, colorscale, size: 1.8 } }
              : { line: { color: result.t, colorscale, width: 3 } }),
            hovertemplate: `${x}=%{x:.3g}<br>${y}=%{y:.3g}<br>${z}=%{z:.3g}<extra></extra>`,
          },
          ...fpTraces(3),
        ]}
        layout={{
          ...common,
          margin: { l: 0, r: 0, t: 0, b: 0 },
          scene: {
            xaxis: { ...base.scene.xaxis, title: { text: x } },
            yaxis: { ...base.scene.yaxis, title: { text: y } },
            zaxis: { ...base.scene.zaxis, title: { text: z } },
            aspectmode: 'cube',
          },
        }}
        config={{ responsive: true, displaylogo: false }}
        style={{ width: '100%', height: '100%' }}
        useResizeHandler
      />
    )
  }

  return (
    <Plot
      data={[
        {
          x: result.states[x],
          y: result.states[y],
          type: 'scatter',
          mode: isMap ? 'markers' : 'lines+markers',
          // Markers carry the time coloring; the thin line keeps the path readable.
          line: { color: theme === 'dark' ? 'rgba(148,163,184,0.35)' : 'rgba(100,116,139,0.35)', width: 1 },
          marker: { color: result.t, colorscale, size: isMap ? 2 : 2.5 },
          hovertemplate: `${x}=%{x:.3g}<br>${y}=%{y:.3g}<extra></extra>`,
        },
        ...fpTraces(2),
      ]}
      layout={{
        ...common,
        margin: { l: 64, r: 16, t: 16, b: 48 },
        xaxis: { ...base.axis, title: { text: x } },
        yaxis: { ...base.axis, title: { text: y } },
      }}
      config={{ responsive: true, displaylogo: false }}
      style={{ width: '100%', height: '100%' }}
      useResizeHandler
    />
  )
}
