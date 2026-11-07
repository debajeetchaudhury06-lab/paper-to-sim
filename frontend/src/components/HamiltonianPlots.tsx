import type { ModelSpec, SimulateResponse, Theme } from '../types'
import { plotBase, SERIES_COLORS } from '../theme'
import Plot from './Plot'

interface Props {
  spec: ModelSpec
  result: SimulateResponse
  theme: Theme
}

/**
 * Poincaré section: where the orbit pierces the section (e.g. x = 0, x increasing), in the
 * remaining (q, p) plane. A regular orbit traces a closed curve; a chaotic one fills an area.
 * Crossings are found by the backend at every integrator step, not from the saved points.
 */
export function PoincarePlot({ spec, result, theme }: Props) {
  const base = plotBase(theme)
  const pc = result.poincare!
  const colorscale = theme === 'dark' ? 'Plasma' : 'Viridis'
  return (
    <div className="overlay">
      <div className="overlay-scores">
        <div className="overlay-score">
          <div className="small">
            Section <span className="mono">{pc.section}</span>: {pc.x.length} crossings, colored by time.
          </div>
          <div className="muted small">
            A closed curve means a regular (quasi-periodic) orbit; a scattered cloud means chaos. Change the initial
            values to put the orbit somewhere else at the same or a different energy.
          </div>
        </div>
      </div>
      <div className="overlay-plot">
        <Plot
          data={[
            {
              x: pc.x,
              y: pc.y,
              type: 'scatter',
              mode: 'markers',
              marker: { color: pc.t, colorscale, size: 3.5 },
              hovertemplate: `${pc.axes[0]}=%{x:.4g}<br>${pc.axes[1]}=%{y:.4g}<extra></extra>`,
            },
          ]}
          layout={{
            autosize: true,
            margin: { l: 64, r: 16, t: 16, b: 48 },
            paper_bgcolor: base.paper_bgcolor,
            plot_bgcolor: base.plot_bgcolor,
            font: base.font,
            hoverlabel: base.hoverlabel,
            showlegend: false,
            uirevision: `${spec.title}-poincare`,
            xaxis: { ...base.axis, title: { text: pc.axes[0] } },
            yaxis: { ...base.axis, title: { text: pc.axes[1] } },
          }}
          config={{ responsive: true, displaylogo: false }}
          style={{ width: '100%', height: '100%' }}
          useResizeHandler
        />
      </div>
    </div>
  )
}

/** Energy error (H(t) − H(0)) / |H(0)| over the run: bounded oscillation, no drift. */
export function EnergyPlot({ spec, result, theme }: Props) {
  const base = plotBase(theme)
  const colors = SERIES_COLORS[theme]
  const E = result.energy
  const e0 = E[0]
  const scale = Math.abs(e0) > 1e-12 ? Math.abs(e0) : 1
  const rel = E.map((e) => (e - e0) / scale)
  const worst = rel.reduce((m, v) => Math.max(m, Math.abs(v)), 0)
  return (
    <div className="overlay">
      <div className="overlay-scores">
        <div className="overlay-score">
          <div className="small">
            H(0) = <span className="mono">{e0.toPrecision(6)}</span>. Largest relative change at the saved times:{' '}
            <span className="mono">{worst.toExponential(1)}</span>.
          </div>
          <div className="muted small">
            A symplectic integrator keeps this error bounded (it wobbles but does not grow), so long runs and Poincaré
            sections stay on the right energy surface. A general-purpose solver lets it drift.
          </div>
        </div>
      </div>
      <div className="overlay-plot">
        <Plot
          data={[
            {
              x: result.t,
              y: rel,
              type: 'scatter',
              mode: 'lines',
              line: { color: colors[0], width: 1.4 },
              hovertemplate: `${spec.independent_var}=%{x:.4g}<br>ΔH/|H₀|=%{y:.2e}<extra></extra>`,
            },
          ]}
          layout={{
            autosize: true,
            margin: { l: 80, r: 16, t: 16, b: 48 },
            paper_bgcolor: base.paper_bgcolor,
            plot_bgcolor: base.plot_bgcolor,
            font: base.font,
            hoverlabel: base.hoverlabel,
            showlegend: false,
            uirevision: `${spec.title}-energy`,
            xaxis: { ...base.axis, title: { text: spec.independent_var } },
            yaxis: { ...base.axis, title: { text: '(H − H₀) / |H₀|' }, exponentformat: 'e' },
          }}
          config={{ responsive: true, displaylogo: false }}
          style={{ width: '100%', height: '100%' }}
          useResizeHandler
        />
      </div>
    </div>
  )
}
