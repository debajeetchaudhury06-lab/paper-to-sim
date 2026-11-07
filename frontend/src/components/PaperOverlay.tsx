import type { CurveComparison, ModelSpec, SimulateResponse, Theme } from '../types'
import { plotBase, SERIES_COLORS } from '../theme'
import Plot from './Plot'

interface Props {
  spec: ModelSpec
  result: SimulateResponse
  theme: Theme
}

const VERDICT_COLOR = { close: 'var(--pass)', fair: 'var(--partial)', poor: 'var(--fail)' } as const

function title(c: CurveComparison) {
  const what = c.kind === 'digitized' ? 'read off a figure' : c.kind === 'table' ? 'table in the paper' : 'closed-form formula'
  return `${c.label} (${what})`
}

/** Simulation (line) vs the paper's own curve (points), one panel per reference curve. */
export default function PaperOverlay({ spec, result, theme }: Props) {
  const base = plotBase(theme)
  const colors = SERIES_COLORS[theme]
  const curves = result.curves
  const n = curves.length

  const layout: Record<string, unknown> = {
    autosize: true,
    margin: { l: 64, r: 16, t: 34, b: 44 },
    paper_bgcolor: base.paper_bgcolor,
    plot_bgcolor: base.plot_bgcolor,
    font: base.font,
    hoverlabel: base.hoverlabel,
    legend: { orientation: 'h', x: 0, y: 1.08 },
    uirevision: `${spec.title}-overlay`,
    hovermode: 'closest',
    grid: n > 1 ? { rows: n, columns: 1, pattern: 'independent', roworder: 'top to bottom' } : undefined,
  }
  const data: Record<string, unknown>[] = []
  curves.forEach((c, i) => {
    const xa = i === 0 ? 'x' : `x${i + 1}`
    const ya = i === 0 ? 'y' : `y${i + 1}`
    const xName = c.axis === 'x' ? (spec.pde?.space_var ?? 'x') : spec.independent_var
    layout[i === 0 ? 'xaxis' : `xaxis${i + 1}`] = { ...base.axis, title: { text: xName } }
    layout[i === 0 ? 'yaxis' : `yaxis${i + 1}`] = { ...base.axis, title: { text: c.expression } }
    data.push({
      x: c.sim_axis?.length ? c.sim_axis : result.t,
      y: c.sim_y,
      type: 'scatter',
      mode: 'lines',
      name: `simulation: ${c.expression}`,
      line: { color: colors[0], width: 2.2 },
      xaxis: xa,
      yaxis: ya,
      showlegend: i === 0,
    })
    data.push({
      x: c.paper_t,
      y: c.paper_y,
      type: 'scatter',
      mode: 'markers',
      name: 'paper',
      marker: {
        color: 'rgba(0,0,0,0)',
        size: 8,
        line: { color: colors[1], width: 2 },
        symbol: c.kind === 'digitized' ? 'circle' : c.kind === 'table' ? 'square' : 'diamond',
      },
      xaxis: xa,
      yaxis: ya,
      showlegend: i === 0,
    })
  })

  return (
    <div className="overlay">
      <div className="overlay-scores">
        {curves.map((c, i) => (
          <div key={i} className="overlay-score">
            <div className="small">{title(c)}</div>
            {c.checkable && c.is_check ? (
              <div>
                <strong style={{ color: c.passed ? 'var(--pass)' : 'var(--fail)' }}>
                  {c.passed ? '✓ table matches' : '✗ table differs'}
                </strong>{' '}
                <span className="muted small">
                  RMS error {((c.nrmse ?? 0) * 100).toFixed(1)}% (tol {((c.tolerance ?? 0) * 100).toFixed(1)}%) · {c.points_used} rows · {c.source}
                </span>
              </div>
            ) : c.checkable ? (
              <div>
                <strong style={{ color: VERDICT_COLOR[c.verdict ?? 'poor'] }}>
                  {c.verdict} match
                </strong>{' '}
                <span className="muted small">
                  curve error {((c.nrmse ?? 0) * 100).toFixed(1)}% of the curve's height · {c.points_used} points · {c.source}
                </span>
              </div>
            ) : (
              <div className="muted small">Not compared: {c.note}</div>
            )}
            {c.checkable && c.note && <div className="muted small">{c.note}</div>}
          </div>
        ))}
      </div>
      <div className="overlay-plot">
        <Plot data={data} layout={layout} config={{ responsive: true, displaylogo: false }} style={{ width: '100%', height: '100%' }} useResizeHandler />
      </div>
    </div>
  )
}
