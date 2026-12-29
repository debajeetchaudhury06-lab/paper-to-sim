import { useMemo } from 'react'
import { fmt } from '../format'
import { detailLength, isCoarse, isPhase, orderBy, orderParameter, robustRange, TAU, wrap } from '../lib/network'
import { plotBase, withUnits } from '../lib/plotLayout'
import type { ModelSpec, NetworkOutput, Theme } from '../types'
import Plot from './Plot'
import TimeScrubber, { usePlayer } from './TimeScrubber'

interface Props {
  spec: ModelSpec
  net: NetworkOutput
  theme: Theme
  field: string
}

const unitsOf = (spec: ModelSpec, field: string) => spec.network?.fields.find((f) => f.name === field)?.units ?? ''

/** Every node against time. `sortBy`: '' for node number, or a node parameter such as omega. */
export function NodeHeatmap({ spec, net, theme, field, sortBy }: Props & { sortBy: string }) {
  const base = plotBase(theme)
  const units = unitsOf(spec, field)
  const phase = isPhase(units)
  const sortValues = sortBy ? net.node_parameters[sortBy] : undefined
  const rows = net.fields[field]

  const { z, labels, signed, limit } = useMemo(() => {
    const order = orderBy(net.size, sortValues)
    let lo = Infinity
    let hi = -Infinity
    const z = order.map((n) =>
      rows.map((row) => {
        const v = phase ? wrap(row[n]) : row[n]
        if (v < lo) lo = v
        if (v > hi) hi = v
        return v
      }),
    )
    const labels = order.map((n) => `node ${n + 1}${sortValues ? `, ${sortBy} = ${fmt(sortValues[n])}` : ''}`)
    return { z, labels, signed: lo < 0 && hi > 0, limit: Math.max(-lo, hi) }
  }, [net.size, rows, sortValues, sortBy, phase])

  const p = base.palette
  const color = phase
    ? { colorscale: p.cyclic, zmin: 0, zmax: TAU }
    : signed
      ? { colorscale: p.diverging, zmin: -limit, zmax: limit }
      : { colorscale: p.sequential }
  const bar = phase ? { tickvals: [0, TAU / 4, TAU / 2, (3 * TAU) / 4, TAU], ticktext: ['0', 'π/2', 'π', '3π/2', '2π'] } : {}

  return (
    <Plot
      data={[
        {
          type: 'heatmap',
          x: net.t,
          y: labels.map((_, i) => i + 1),
          z,
          ...color,
          text: labels.map((l) => net.t.map(() => l)),
          colorbar: { title: { text: phase ? `${field} (mod 2π)` : withUnits(field, units) }, thickness: 14, ...bar },
          hovertemplate: `%{text}<br>${spec.independent_var} = %{x:.4g}<br>${field} = %{z:.4g}<extra></extra>`,
        },
      ]}
      layout={{
        ...base.layout,
        margin: { l: 64, r: 16, t: 16, b: 48 },
        xaxis: base.axis(withUnits(spec.independent_var, spec.time_units)),
        yaxis: base.axis(sortBy ? `node, sorted by ${sortBy}` : 'node'),
        uirevision: `${spec.title}-nodes-${field}-${sortBy}-${net.t[0]}`,
      }}
    />
  )
}

const CIRCLE = Array.from({ length: 181 }, (_, i) => (i * TAU) / 180)

/** Every oscillator as a dot at its phase, with the order parameter as an arrow from the centre. */
export function PhaseCircle({ spec, net, theme, field, colorBy }: Props & { colorBy: string }) {
  const base = plotBase(theme)
  const p = base.palette
  const player = usePlayer(net.t.length)
  const phases = net.fields[field][player.index] ?? net.fields[field][0]
  const { r, psi } = orderParameter(phases)
  const values = colorBy ? net.node_parameters[colorBy] : undefined
  const range = useMemo(() => (values ? robustRange(values) : null), [values])
  const colorUnits = spec.network?.node_parameters.find((q) => q.name === colorBy)?.units
  const tip = [r * Math.cos(psi), r * Math.sin(psi)]
  const axis = { visible: false, range: [-1.25, 1.25], fixedrange: true }

  return (
    <div className="profile-wrap">
      <div className="profile-plot">
        <Plot
          data={[
            {
              x: CIRCLE.map(Math.cos),
              y: CIRCLE.map(Math.sin),
              type: 'scatter',
              mode: 'lines',
              line: { color: p.frame, width: 1 },
              hoverinfo: 'skip',
            },
            {
              x: phases.map(Math.cos),
              y: phases.map(Math.sin),
              type: 'scatter',
              mode: 'markers',
              text: phases.map(
                (th, i) => `node ${i + 1}<br>${field} = ${fmt(wrap(th))}${values ? `<br>${colorBy} = ${fmt(values[i])}` : ''}`,
              ),
              hovertemplate: '%{text}<extra></extra>',
              marker: {
                size: net.size > 300 ? 7 : 11,
                opacity: 0.75,
                line: { color: p.bg, width: 0.5 },
                ...(values && range
                  ? {
                      color: values,
                      cmin: range[0],
                      cmax: range[1],
                      colorscale: p.dots,
                      colorbar: { title: { text: withUnits(colorBy, colorUnits) }, thickness: 14 },
                    }
                  : { color: base.colors[0] }),
              },
            },
          ]}
          layout={{
            ...base.layout,
            showlegend: false,
            margin: { l: 8, r: 8, t: 8, b: 8 },
            xaxis: { ...axis, scaleanchor: 'y' },
            yaxis: axis,
            annotations: [
              {
                x: tip[0],
                y: tip[1],
                ax: 0,
                ay: 0,
                xref: 'x',
                yref: 'y',
                axref: 'x',
                ayref: 'y',
                showarrow: r > 0.02,
                arrowhead: 2,
                arrowwidth: 3,
                arrowcolor: p.text,
                text: '',
              },
              {
                xref: 'paper',
                yref: 'paper',
                x: 0.02,
                y: 0.98,
                showarrow: false,
                align: 'left',
                text: `r = ${r.toFixed(3)}`,
                font: { size: 18, color: p.text },
              },
            ],
          }}
        />
      </div>
      <TimeScrubber player={player} times={net.t} label={spec.independent_var} units={spec.time_units} />
    </div>
  )
}

/** One field along the node numbers, moving in time: the shape of a spring chain. */
export function NodeProfile({ spec, net, theme, field }: Props) {
  const base = plotBase(theme)
  const p = base.palette
  const player = usePlayer(net.t.length)
  const rows = net.fields[field]
  const units = unitsOf(spec, field)
  const range = useMemo(() => {
    let lo = Infinity
    let hi = -Infinity
    for (const row of rows)
      for (const v of row) {
        if (v < lo) lo = v
        if (v > hi) hi = v
      }
    const pad = (hi - lo) * 0.08 || 1
    return [lo - pad, hi + pad]
  }, [rows])

  // x[0] and x[N+1] read 0 with fixed ends: draw them, so the walls are visible.
  const walls = spec.network?.boundary === 'fixed'
  const nodes = Array.from({ length: net.size }, (_, i) => i + 1)
  const xs = walls ? [0, ...nodes, net.size + 1] : nodes
  const withWalls = (row: number[]) => (walls ? [0, ...row, 0] : row)
  const mode = net.size > 150 ? 'lines' : 'lines+markers'

  return (
    <div className="profile-wrap">
      <div className="profile-plot">
        <Plot
          data={[
            {
              x: xs,
              y: withWalls(rows[0]),
              type: 'scatter',
              mode: 'lines',
              name: `${spec.independent_var} = ${fmt(net.t[0])}`,
              line: { color: p.faint, width: 1.5, dash: 'dot' },
              hoverinfo: 'skip',
            },
            {
              x: xs,
              y: withWalls(rows[player.index] ?? rows[0]),
              type: 'scatter',
              mode,
              name: field,
              line: { color: base.colors[0], width: 2 },
              marker: {
                size: 9,
                color: base.colors[0],
                ...(walls ? { symbol: xs.map((_, i) => (i === 0 || i === xs.length - 1 ? 'square-open' : 'circle')) } : {}),
              },
              hovertemplate: `node %{x}<br>${field} = %{y:.4g}<extra></extra>`,
            },
          ]}
          layout={{
            ...base.layout,
            margin: { l: 64, r: 16, t: 28, b: 48 },
            xaxis: base.axis(walls ? 'node (squares are the walls)' : 'node'),
            yaxis: base.axis(withUnits(field, units), { range }),
            legend: base.legend,
            uirevision: `${spec.title}-node-profile-${field}`,
          }}
        />
      </div>
      <TimeScrubber player={player} times={net.t} label={spec.independent_var} units={spec.time_units} />
    </div>
  )
}

interface DetailProps {
  net: NetworkOutput
  /** The time range asked for, or null for the whole run. */
  window: [number, number] | null
  onWindow: (w: [number, number] | null) => void
  tStart: number
  tEnd: number
  label: string
  busy: boolean
}

/**
 * Per-node values are capped per run, so a long run can have too few frames to show its own
 * oscillations. Then the plots would show false patterns: say so, and offer a shorter range.
 */
export function DetailBar({ net, window, onWindow, tStart, tEnd, label, busy }: DetailProps) {
  const coarse = isCoarse(net)
  if (!coarse && !window) return null
  const shorter = (from: number, length: number): [number, number] => {
    const a = Math.max(tStart, Math.min(from, tEnd - length))
    return [a, Math.min(a + length, tEnd)]
  }
  const length = window ? window[1] - window[0] : 0
  return (
    <div className={`detail-bar${coarse ? ' coarse' : ''}`} role="status">
      <span>
        {coarse && (
          <>
            Only about {fmt(Number((net.frames_per_cycle ?? 0).toPrecision(2)))} frames per oscillation of the fast nodes: patterns
            here can be false.{' '}
          </>
        )}
        {window && (
          <>
            Showing {label} = {fmt(window[0])} to {fmt(window[1])}. Checks still use the whole run.
          </>
        )}
      </span>
      {coarse && (
        <button className="small-btn" disabled={busy} onClick={() => onWindow(shorter(net.t[0], detailLength(net)))}>
          Show {fmt(detailLength(net))} of {label} in detail
        </button>
      )}
      {window && (
        <>
          <button className="small-btn" disabled={busy || window[0] <= tStart} onClick={() => onWindow(shorter(window[0] - length, length))}>
            ◀ Earlier
          </button>
          <button className="small-btn" disabled={busy || window[1] >= tEnd} onClick={() => onWindow(shorter(window[1], length))}>
            Later ▶
          </button>
          <button className="small-btn" disabled={busy} onClick={() => onWindow(null)}>
            Whole run
          </button>
        </>
      )}
    </div>
  )
}
