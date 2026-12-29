import { useEffect, useState } from 'react'
import type { Theme } from './types'

const KEY = 'p2s-theme'

/** Dark by default; remembers the choice per browser when storage is available. index.html applies
 * the saved choice before the first paint, so a light-theme user never sees a dark flash. */
export function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      const saved = localStorage.getItem(KEY)
      if (saved === 'light' || saved === 'dark') return saved
    } catch {
      /* storage blocked: fall back to the default */
    }
    return 'dark'
  })

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    try {
      localStorage.setItem(KEY, theme)
    } catch {
      /* ignore */
    }
  }, [theme])

  return [theme, () => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))]
}

/**
 * Colors for plots. Plotly draws to SVG and WebGL and cannot read CSS variables, so the few colors it
 * shares with the page (bg, text, accent, brass, pass, fail) are repeated here from styles.css.
 * Keep the two in step.
 *
 * Brass is reserved for reference marks: thresholds, eigenvalue levels, and the paper's own values.
 * No data series uses it, so a brass mark always means "compare against this".
 */
export interface PlotPalette {
  bg: string
  raised: string
  text: string
  muted: string
  grid: string
  gridMinor: string
  /** Opaque: WebGL axes ignore transparency. */
  grid3d: string
  zero: string
  frame: string
  faint: string // thin helper lines: diagonals, initial profiles, trajectories under markers
  brass: string
  pass: string
  fail: string
  series: string[]
  /** Low to high, for time along a trajectory: every step stays visible on the background. */
  time: [number, string][]
  /** Low to high for one-signed fields. */
  sequential: [number, string][]
  /** Negative, zero, positive for signed fields. */
  diverging: [number, string][]
  /** For phases: starts and ends on the same color, because 0 and 2π are the same angle. */
  cyclic: [number, string][]
  /** Low to high for single dots: no step comes close to the background. */
  dots: [number, string][]
}

export const PALETTES: Record<Theme, PlotPalette> = {
  // "Cherenkov Observatory"
  dark: {
    bg: '#0c1524',
    raised: '#1a2940',
    text: '#d9e4ef',
    muted: '#8fa5bd',
    grid: 'rgba(130,170,210,0.17)',
    gridMinor: 'rgba(130,170,210,0.065)',
    grid3d: '#22354e',
    zero: 'rgba(130,170,210,0.38)',
    frame: '#34506f',
    faint: 'rgba(143,165,189,0.5)',
    brass: '#e2ab4f',
    pass: '#63cf90',
    fail: '#f27d72',
    series: ['#4fd0f5', '#f08c80', '#7fd6a0', '#b7a4f7', '#ea94c4', '#8db0ff', '#c6d274', '#5ec8b4'],
    time: [[0, '#2f6ba6'], [0.35, '#2fa3d6'], [0.7, '#6fdcf8'], [1, '#effbff']],
    sequential: [[0, '#0c1524'], [0.25, '#14406b'], [0.5, '#1f7fb5'], [0.75, '#4fd0f5'], [1, '#f1fbff']],
    diverging: [[0, '#6fdcf8'], [0.25, '#2077a8'], [0.5, '#16233a'], [0.75, '#a4524d'], [1, '#ffb3a8']],
    cyclic: [[0, '#16233a'], [0.25, '#2a8fc7'], [0.5, '#eef6fd'], [0.75, '#c65f55'], [1, '#16233a']],
    dots: [[0, '#3f8cff'], [0.5, '#d9e4ef'], [1, '#f27d72']],
  },
  // "Sunlit Lab Notebook"
  light: {
    bg: '#fbf7ec',
    raised: '#fffdf6',
    text: '#22303f',
    muted: '#5f6872',
    grid: 'rgba(52,98,155,0.22)',
    gridMinor: 'rgba(52,98,155,0.095)',
    grid3d: '#cdd4d6',
    zero: 'rgba(34,48,63,0.45)',
    frame: '#8d9cae',
    faint: 'rgba(95,104,114,0.6)',
    brass: '#96600a',
    pass: '#256b3c',
    fail: '#a8322a',
    series: ['#1b4f94', '#b13f30', '#2c7848', '#6a48a2', '#a03a76', '#0e7687', '#676d12', '#4b5c74'],
    time: [[0, '#9db6d6'], [0.35, '#5a89c0'], [0.7, '#1b4f94'], [1, '#0d2442']],
    sequential: [[0, '#fbf7ec'], [0.25, '#c3d3e4'], [0.5, '#739cc9'], [0.75, '#2a62a8'], [1, '#0d2442']],
    diverging: [[0, '#1b4f94'], [0.25, '#86a8d0'], [0.5, '#fbf7ec'], [0.75, '#dd9a8c'], [1, '#a8322a']],
    cyclic: [[0, '#fbf7ec'], [0.25, '#5a89c0'], [0.5, '#1c2836'], [0.75, '#b85a4c'], [1, '#fbf7ec']],
    dots: [[0, '#1b4f94'], [0.5, '#8a8f96'], [1, '#a8322a']],
  },
}

/** Fixed-point stability, the same meaning in every plot. */
export function stabilityColors(theme: Theme) {
  const p = PALETTES[theme]
  return { stable: p.pass, unstable: p.fail, marginal: p.brass, unknown: p.muted } as const
}
