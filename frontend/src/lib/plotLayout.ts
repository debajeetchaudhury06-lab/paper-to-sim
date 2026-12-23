import { PALETTES } from '../theme'
import type { Theme } from '../types'

const SANS = "'IBM Plex Sans', system-ui, sans-serif"
const MONO = "'IBM Plex Mono', ui-monospace, Consolas, monospace"

/**
 * The one place plot styling lives. Every plot spreads `layout` into its Plotly layout and builds its
 * axes with `axis(title)`, so a theme change, fullscreen view and image export all look the same.
 * The background is a solid color, not transparent, so a downloaded PNG is readable on its own.
 */
export function plotBase(theme: Theme) {
  const p = PALETTES[theme]
  const axisStyle = {
    color: p.text,
    gridcolor: p.grid,
    gridwidth: 1,
    zerolinecolor: p.zero,
    zerolinewidth: 1,
    showline: true,
    mirror: true,
    linecolor: p.frame,
    linewidth: 1,
    ticks: 'outside',
    ticklen: 4,
    tickcolor: p.frame,
    tickfont: { family: MONO, size: 11, color: p.muted },
    // The fine graticule: hairlines between the labelled gridlines.
    minor: { showgrid: true, gridcolor: p.gridMinor, gridwidth: 1 },
    automargin: true,
  }
  const sceneAxis = {
    color: p.text,
    gridcolor: p.grid3d,
    zerolinecolor: p.frame,
    linecolor: p.frame,
    tickfont: { family: MONO, size: 10, color: p.muted },
    showbackground: false,
  }
  return {
    palette: p,
    colors: p.series,
    layout: {
      autosize: true,
      paper_bgcolor: p.bg,
      plot_bgcolor: p.bg,
      font: { color: p.text, family: SANS, size: 12 },
      hoverlabel: { bgcolor: p.raised, bordercolor: p.frame, font: { family: MONO, size: 12, color: p.text } },
      modebar: { bgcolor: 'rgba(0,0,0,0)', color: p.muted, activecolor: p.series[0] },
      margin: { l: 64, r: 16, t: 28, b: 48 },
    },
    legend: { orientation: 'h', x: 0, y: 1.02, yanchor: 'bottom', font: { color: p.text } } as const,
    axis: (title?: string, extra: Record<string, unknown> = {}) => ({
      ...axisStyle,
      ...(title ? { title: { text: title, font: { size: 13 } } } : {}),
      ...extra,
    }),
    sceneAxis: (title: string) => ({ ...sceneAxis, title: { text: title } }),
  }
}

/** "#rrggbb" plus an opacity. */
export function withAlpha(hex: string, a: number): string {
  const v = parseInt(hex.slice(1), 16)
  return `rgba(${(v >> 16) & 255},${(v >> 8) & 255},${v & 255},${a})`
}

/** "theta [rad]"; dimensionless quantities get no bracket. */
export function withUnits(name: string, units: string | null | undefined): string {
  return units && units !== 'dimensionless' ? `${name} [${units}]` : name
}
