import type { AnalysisResult, ModelSpec, SimulateResponse, Theme } from '../types'
import { plotBase, SERIES_COLORS } from '../theme'
import Plot from './Plot'

interface Props {
  spec: ModelSpec
  result: SimulateResponse
  theme: Theme
  part: 'first' | 'last'
  steps: number
  analysis: AnalysisResult | null
}

/**
 * Cobweb diagram for a 1D map: the curve f(x), the diagonal y = x, and the orbit drawn as a
 * staircase (x_n, x_n) -> (x_n, x_{n+1}) -> (x_{n+1}, x_{n+1}). Fixed points are where the curve
 * crosses the diagonal. f(x) comes from the backend, so the browser never evaluates the equation.
 */
export default function CobwebPlot({ spec, result, theme, part, steps, analysis }: Props) {
  const base = plotBase(theme)
  const colors = SERIES_COLORS[theme]
  const name = spec.state_variables[0].name
  const orbit = result.states[name]
  const cob = result.cobweb!

  const n = Math.min(steps, orbit.length - 1)
  const start = part === 'first' ? 0 : orbit.length - 1 - n
  const sx: number[] = []
  const sy: number[] = []
  for (let i = start; i < start + n; i++) {
    sx.push(orbit[i], orbit[i], orbit[i + 1])
    sy.push(orbit[i], orbit[i + 1], orbit[i + 1])
  }

  // Both axes span the orbit's range (the backend pads it by 10%); f(x) outside that is clipped.
  const lo = cob.x[0]
  const hi = cob.x[cob.x.length - 1]
  const fps = analysis?.fixed_points ?? []
  const stableColor = { stable: '#22c55e', unstable: '#ef4444', marginal: '#f59e0b', unknown: '#94a3b8' } as const

  return (
    <Plot
      data={[
        {
          x: [lo, hi],
          y: [lo, hi],
          type: 'scatter',
          mode: 'lines',
          name: `${name}[n+1] = ${name}[n]`,
          line: { color: theme === 'dark' ? 'rgba(148,163,184,0.6)' : 'rgba(100,116,139,0.6)', width: 1, dash: 'dash' },
          hoverinfo: 'skip',
        },
        {
          x: cob.x,
          y: cob.fx,
          type: 'scatter',
          mode: 'lines',
          name: `f(${name})`,
          line: { color: colors[0], width: 2.2 },
          hovertemplate: `${name}=%{x:.4g}<br>f=%{y:.4g}<extra></extra>`,
        },
        {
          x: sx,
          y: sy,
          type: 'scatter',
          mode: 'lines',
          name: `orbit, ${part} ${n} steps`,
          line: { color: colors[1], width: 1 },
          hoverinfo: 'skip',
        },
        ...(fps.length
          ? [
              {
                x: fps.map((p) => p.coords[name]),
                y: fps.map((p) => p.coords[name]),
                type: 'scatter',
                mode: 'markers',
                name: 'fixed points',
                text: fps.map((p) => p.classification),
                hovertemplate: `%{text}<br>${name}=%{x:.4g}<extra></extra>`,
                marker: {
                  size: 10,
                  color: fps.map((p) => stableColor[p.stability]),
                  line: { color: theme === 'dark' ? '#0b1020' : '#ffffff', width: 1.5 },
                },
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
        uirevision: `${spec.title}-cobweb`,
        xaxis: { ...base.axis, title: { text: `${name}[n]` }, range: [lo, hi] },
        yaxis: { ...base.axis, title: { text: `${name}[n+1]` }, range: [lo, hi], scaleanchor: 'x' },
      }}
      config={{ responsive: true, displaylogo: false }}
      style={{ width: '100%', height: '100%' }}
      useResizeHandler
    />
  )
}
