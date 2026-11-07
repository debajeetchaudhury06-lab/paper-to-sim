import { useEffect, useState } from 'react'
import type { Theme } from './types'

const KEY = 'p2s-theme'

/** Dark by default; remembers the choice per browser when storage is available. */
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

/** Trace colors that stay readable on both backgrounds. */
export const SERIES_COLORS = {
  dark: ['#60a5fa', '#f87171', '#4ade80', '#c084fc', '#fb923c', '#22d3ee', '#facc15', '#f472b6'],
  light: ['#2563eb', '#dc2626', '#16a34a', '#9333ea', '#ea580c', '#0891b2', '#ca8a04', '#db2777'],
}

/** Shared Plotly layout pieces so every plot matches the app theme. */
export function plotBase(theme: Theme) {
  const dark = theme === 'dark'
  const grid = dark ? '#243042' : '#e5e7eb'
  const text = dark ? '#cbd5e1' : '#374151'
  const axis = { gridcolor: grid, zerolinecolor: dark ? '#3b4a61' : '#cbd5e1', linecolor: grid, color: text }
  return {
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)',
    font: { color: text, family: 'Inter, system-ui, sans-serif', size: 12 },
    axis,
    scene: {
      xaxis: { ...axis, backgroundcolor: 'rgba(0,0,0,0)', showbackground: false },
      yaxis: { ...axis, backgroundcolor: 'rgba(0,0,0,0)', showbackground: false },
      zaxis: { ...axis, backgroundcolor: 'rgba(0,0,0,0)', showbackground: false },
    },
    hoverlabel: { bgcolor: dark ? '#1e293b' : '#ffffff', font: { color: text } },
  }
}
