// react-plotly.js's default export pulls in the full, unminified plotly.js.
// The factory lets us hand it the prebuilt minified bundle instead.
import { useEffect, useRef } from 'react'
import createPlotlyComponent from 'react-plotly.js/factory'
import Plotly from 'plotly.js-dist-min'

const PlotlyComponent = createPlotlyComponent(Plotly)
// Plotly's "Share chart" button uploads the data to Plotly's own cloud. Nothing here should leave the site that way.
const CONFIG = { responsive: false, displaylogo: false, modeBarButtonsToRemove: ['sendChartToCloud'], plotlyServerURL: '' }

interface Props {
  data: Record<string, unknown>[]
  layout: Record<string, unknown>
}

/**
 * Plotly figure that fills its parent and follows the parent's size. Plotly itself only listens for
 * window resizes, but here the plot also changes size when the drawer docks or the rail collapses.
 */
export default function Plot({ data, layout }: Props) {
  const host = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const el = host.current
    if (!el) return
    let frame = 0
    const ro = new ResizeObserver(() => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const gd = el.querySelector<HTMLElement>('.js-plotly-plot')
        // A hidden tab has no size; Plotly refuses to resize into it.
        if (gd && gd.clientWidth > 0 && gd.clientHeight > 0) void Plotly.Plots.resize(gd)
      })
    })
    ro.observe(el)
    return () => {
      cancelAnimationFrame(frame)
      ro.disconnect()
    }
  }, [])

  return (
    <div ref={host} className="plot-fill">
      <PlotlyComponent data={data} layout={layout} config={CONFIG} style={{ width: '100%', height: '100%' }} />
    </div>
  )
}
