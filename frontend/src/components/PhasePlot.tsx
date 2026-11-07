import { useState } from 'react'
import type { ModelSpec, SimulateResponse } from '../types'
import Plot from './Plot'

interface Props {
  spec: ModelSpec
  result: SimulateResponse
}

export default function PhasePlot({ spec, result }: Props) {
  const names = spec.state_variables.map((s) => s.name)
  const [xVar, setX] = useState(names[0])
  const [yVar, setY] = useState(names[1])
  const [zVar, setZ] = useState<string>(names.length >= 3 ? names[2] : '')

  // If the spec changes and the old picks no longer exist, fall back.
  const x = names.includes(xVar) ? xVar : names[0]
  const y = names.includes(yVar) ? yVar : names[1]
  const z = zVar && names.includes(zVar) ? zVar : ''

  const select = (value: string, onChange: (v: string) => void, allowNone = false) => (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      {allowNone && <option value="">(2D)</option>}
      {names.map((n) => (
        <option key={n} value={n}>
          {n}
        </option>
      ))}
    </select>
  )

  // Color the trajectory by time so the direction of motion is visible.
  const marker = { color: result.t, colorscale: 'Viridis', width: 2 }

  return (
    <section className="card plot-card">
      <div className="summary-head">
        <h2>Phase space</h2>
        <div className="plot-controls">
          <label>x {select(x, setX)}</label>
          <label>y {select(y, setY)}</label>
          {names.length >= 3 && <label>z {select(z, setZ, true)}</label>}
        </div>
      </div>
      {z ? (
        <Plot
          data={[
            {
              x: result.states[x],
              y: result.states[y],
              z: result.states[z],
              type: 'scatter3d',
              mode: 'lines',
              line: marker,
              hoverinfo: 'x+y+z',
            },
          ]}
          layout={{
            autosize: true,
            height: 460,
            margin: { l: 0, r: 0, t: 0, b: 0 },
            scene: { xaxis: { title: { text: x } }, yaxis: { title: { text: y } }, zaxis: { title: { text: z } } },
            uirevision: spec.title,
          }}
          config={{ responsive: true, displaylogo: false }}
          style={{ width: '100%' }}
          useResizeHandler
        />
      ) : (
        <Plot
          data={[
            {
              x: result.states[x],
              y: result.states[y],
              type: 'scatter',
              mode: 'lines',
              line: { color: '#2563eb', width: 1.2 },
            },
          ]}
          layout={{
            autosize: true,
            height: 420,
            margin: { l: 60, r: 20, t: 10, b: 45 },
            xaxis: { title: { text: x } },
            yaxis: { title: { text: y } },
            uirevision: spec.title,
          }}
          config={{ responsive: true, displaylogo: false }}
          style={{ width: '100%' }}
          useResizeHandler
        />
      )}
    </section>
  )
}
