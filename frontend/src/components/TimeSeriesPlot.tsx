import type { ModelSpec, SimulateResponse, Theme } from '../types'
import { plotSeries } from '../lib/series'
import { plotBase, withAlpha, withUnits } from '../lib/plotLayout'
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
  const colors = base.colors
  const series = plotSeries(spec)
  const names = series.map((s) => s.name)
  const unitsOf = (n: string) => series.find((s) => s.name === n)?.units ?? ''
  const yType = logY ? 'log' : 'linear'
  const n = names.length
  // A map's iterates are separate points; a line between them would suggest values that never occur.
  const isMap = spec.kind === 'map'
  const many = result.t.length > 400

  // "Separate" is one figure with stacked, x-linked subplots, so it still fills
  // the plot area and zooming in time zooms every panel together.
  const layout: Record<string, unknown> = {
    ...base.layout,
    margin: { l: 64, r: 16, t: 28, b: 44 },
    showlegend: !separate,
    legend: base.legend,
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
      line: { color: base.palette.grid, width: 1 },
      layer: 'below',
    }))
  }

  // Chaotic motion: past this line, two runs with nearly the same start have parted.
  const fair = result.chaos?.fair_until
  if (fair != null) {
    const end = result.t[result.t.length - 1]
    layout.shapes = [
      ...((layout.shapes as unknown[]) ?? []),
      { type: 'rect', xref: 'x', yref: 'paper', x0: fair, x1: end, y0: 0, y1: 1, fillcolor: withAlpha(base.palette.grid, 0.35), line: { width: 0 }, layer: 'below' },
      { type: 'line', xref: 'x', yref: 'paper', x0: fair, x1: fair, y0: 0, y1: 1, line: { color: base.palette.text, width: 1.2, dash: 'dash' } },
    ]
    layout.annotations = [
      { x: fair, xref: 'x', y: 1, yref: 'paper', xanchor: 'left', yanchor: 'top', xshift: 4, showarrow: false, text: 'too chaotic to compare', font: { size: 11, color: base.palette.text } },
    ]
  }

  if (separate && n > 1) {
    layout.grid = { rows: n, columns: 1, pattern: 'coupled', roworder: 'top to bottom' }
    names.forEach((name, i) => {
      const key = i === 0 ? 'yaxis' : `yaxis${i + 1}`
      const u = unitsOf(name)
      layout[key] = base.axis(withUnits(name, u), { type: yType })
    })
    layout.xaxis = base.axis(withUnits(spec.independent_var, spec.time_units))
  } else {
    layout.xaxis = base.axis(withUnits(spec.independent_var, spec.time_units))
    // One shared unit goes on the axis; mixed units stay in the slider rail and the split view.
    const units = new Set(names.map(unitsOf))
    const shared = units.size === 1 ? [...units][0] : ''
    layout.yaxis = base.axis(withUnits(n === 1 ? names[0] : '', shared).trim() || undefined, { type: yType })
  }

  const axisOf = (i: number) => (separate && n > 1 ? { xaxis: 'x', yaxis: i === 0 ? 'y' : `y${i + 1}` } : {})
  // Stochastic models: the line is the ensemble mean, with a +-1 standard deviation band and a few
  // individual paths, so both the average behaviour and the noise are visible.
  const isSde = spec.kind === 'sde' && Object.keys(result.spread ?? {}).length > 0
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
          fillcolor: withAlpha(c, 0.16),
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
          line: { color: withAlpha(c, 0.22), width: 0.7 },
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
    />
  )
}
