import { useState } from 'react'
import type { ModelSpec, SimulateResponse } from '../types'
import Plot from './Plot'

interface Props {
  spec: ModelSpec
  result: SimulateResponse
}

const COLORS = ['#2563eb', '#dc2626', '#16a34a', '#9333ea', '#ea580c', '#0891b2', '#ca8a04', '#db2777']

export default function TimeSeriesPlot({ spec, result }: Props) {
  // States in very different units (e.g. 32000 susceptibles vs 5 infected)
  // are unreadable on one axis, so offer one panel per state.
  const [separate, setSeparate] = useState(false)
  const [logY, setLogY] = useState(false)

  const names = spec.state_variables.map((s) => s.name)
  const unitsOf = (n: string) => spec.state_variables.find((s) => s.name === n)?.units ?? ''
  const tLabel = spec.independent_var
  const yType = logY ? 'log' : 'linear'

  const controls = (
    <div className="plot-controls">
      <label>
        <input type="checkbox" checked={separate} onChange={(e) => setSeparate(e.target.checked)} /> one panel per
        variable
      </label>
      <label>
        <input type="checkbox" checked={logY} onChange={(e) => setLogY(e.target.checked)} /> log y
      </label>
    </div>
  )

  if (!separate) {
    return (
      <section className="card plot-card">
        <div className="summary-head">
          <h2>Time series</h2>
          {controls}
        </div>
        <Plot
          data={names.map((n, i) => ({
            x: result.t,
            y: result.states[n],
            type: 'scatter',
            mode: 'lines',
            name: n,
            line: { color: COLORS[i % COLORS.length], width: 1.6 },
          }))}
          layout={{
            autosize: true,
            height: 380,
            margin: { l: 60, r: 20, t: 10, b: 45 },
            xaxis: { title: { text: tLabel } },
            yaxis: { type: yType },
            legend: { orientation: 'h', y: 1.08 },
            uirevision: spec.title, // keep the user's zoom while sliders move
          }}
          config={{ responsive: true, displaylogo: false }}
          style={{ width: '100%' }}
          useResizeHandler
        />
      </section>
    )
  }

  return (
    <section className="card plot-card">
      <div className="summary-head">
        <h2>Time series</h2>
        {controls}
      </div>
      {names.map((n, i) => (
        <Plot
          key={n}
          data={[
            {
              x: result.t,
              y: result.states[n],
              type: 'scatter',
              mode: 'lines',
              name: n,
              line: { color: COLORS[i % COLORS.length], width: 1.6 },
            },
          ]}
          layout={{
            autosize: true,
            height: 200,
            margin: { l: 60, r: 20, t: 8, b: 35 },
            xaxis: { title: { text: i === names.length - 1 ? tLabel : '' } },
            yaxis: { type: yType, title: { text: unitsOf(n) ? `${n} [${unitsOf(n)}]` : n } },
            showlegend: false,
            uirevision: `${spec.title}-${n}`,
          }}
          config={{ responsive: true, displaylogo: false }}
          style={{ width: '100%' }}
          useResizeHandler
        />
      ))}
    </section>
  )
}
