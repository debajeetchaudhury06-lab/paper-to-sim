import type { ModelSpec, SimulateResponse, Theme } from '../types'
import { plotBase, SERIES_COLORS } from '../theme'
import Plot from './Plot'

interface Props {
  spec: ModelSpec
  result: SimulateResponse
  theme: Theme
  separate: boolean
  logY: boolean
}

export default function TimeSeriesPlot({ spec, result, theme, separate, logY }: Props) {
  const base = plotBase(theme)
  const colors = SERIES_COLORS[theme]
  const names = spec.state_variables.map((s) => s.name)
  const unitsOf = (n: string) => spec.state_variables.find((s) => s.name === n)?.units ?? ''
  const yType = logY ? 'log' : 'linear'
  const n = names.length
  // A map's iterates are separate points; a line between them would suggest values that never occur.
  const isMap = spec.kind === 'map'
  const many = result.t.length > 400

  // "Separate" is one figure with stacked, x-linked subplots, so it still fills
  // the plot area and zooming in time zooms every panel together.
  const layout: Record<string, unknown> = {
    autosize: true,
    margin: { l: 64, r: 16, t: 28, b: 44 },
    paper_bgcolor: base.paper_bgcolor,
    plot_bgcolor: base.plot_bgcolor,
    font: base.font,
    hoverlabel: base.hoverlabel,
    showlegend: !separate,
    legend: { orientation: 'h', x: 0, y: 1.06 },
    uirevision: `${spec.title}-${separate}`,
    hovermode: 'x unified',
  }

  // Events (impacts, spikes, switches): faint vertical lines at the times they fired.
  const eventTimes = Object.values(result.events ?? {}).flat()
  if (eventTimes.length > 0 && eventTimes.length <= 400) {
    layout.shapes = eventTimes.map((t) => ({
      type: 'line',
      xref: 'x',
      yref: 'paper',
      x0: t,
      x1: t,
      y0: 0,
      y1: 1,
      line: { color: theme === 'dark' ? 'rgba(148,163,184,0.18)' : 'rgba(100,116,139,0.18)', width: 1 },
      layer: 'below',
    }))
  }

  if (separate && n > 1) {
    layout.grid = { rows: n, columns: 1, pattern: 'coupled', roworder: 'top to bottom' }
    names.forEach((name, i) => {
      const key = i === 0 ? 'yaxis' : `yaxis${i + 1}`
      const u = unitsOf(name)
      layout[key] = {
        ...base.axis,
        type: yType,
        title: { text: u && u !== 'dimensionless' ? `${name} [${u}]` : name, font: { size: 12 } },
      }
    })
    layout.xaxis = { ...base.axis, title: { text: spec.independent_var } }
  } else {
    layout.xaxis = { ...base.axis, title: { text: spec.independent_var } }
    layout.yaxis = { ...base.axis, type: yType }
  }

  const axisOf = (i: number) => (separate && n > 1 ? { xaxis: 'x', yaxis: i === 0 ? 'y' : `y${i + 1}` } : {})
  // Stochastic models: the line is the ensemble mean, with a +-1 standard deviation band and a few
  // individual paths, so both the average behaviour and the noise are visible.
  const isSde = spec.kind === 'sde' && Object.keys(result.spread ?? {}).length > 0
  const alpha = (hex: string, a: number) => {
    const v = parseInt(hex.slice(1), 16)
    return `rgba(${(v >> 16) & 255},${(v >> 8) & 255},${v & 255},${a})`
  }
  const data: Record<string, unknown>[] = []
  names.forEach((name, i) => {
    const c = colors[i % colors.length]
    if (isSde) {
      const m = result.states[name]
      const sd = result.spread[name]
      data.push(
        {
          x: result.t,
          y: m.map((v, k) => v - sd[k]),
          type: 'scatter',
          mode: 'lines',
          line: { width: 0, color: c },
          hoverinfo: 'skip',
          showlegend: false,
          ...axisOf(i),
        },
        {
          x: result.t,
          y: m.map((v, k) => v + sd[k]),
          type: 'scatter',
          mode: 'lines',
          fill: 'tonexty',
          fillcolor: alpha(c, 0.16),
          line: { width: 0, color: c },
          name: `${name} ± 1σ`,
          hoverinfo: 'skip',
          ...axisOf(i),
        },
        ...(result.samples[name] ?? []).map((path, j) => ({
          x: result.t,
          y: path,
          type: 'scatter',
          mode: 'lines',
          line: { color: alpha(c, 0.22), width: 0.7 },
          name: `${name} sample paths`,
          legendgroup: `${name}-samples`,
          showlegend: j === 0,
          hoverinfo: 'skip',
          ...axisOf(i),
        })),
      )
    }
    data.push({
      x: result.t,
      y: result.states[name],
      type: 'scatter',
      mode: isMap ? (many ? 'markers' : 'lines+markers') : 'lines',
      name: isSde ? `${name} (mean of ${result.paths} paths)` : name,
      line: { color: c, width: isMap ? 0.6 : isSde ? 2.2 : 1.7 },
      ...(isMap ? { marker: { color: c, size: many ? 2.5 : 5 } } : {}),
      ...axisOf(i),
    })
  })

  return (
    <Plot
      data={data}
      layout={layout}
      config={{ responsive: true, displaylogo: false }}
      style={{ width: '100%', height: '100%' }}
      useResizeHandler
    />
  )
}
