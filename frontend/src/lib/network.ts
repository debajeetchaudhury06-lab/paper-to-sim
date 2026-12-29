import type { ModelSpec, NetworkOutput } from '../types'

export const TAU = 2 * Math.PI

/** Fields measured in plain radians are phases: 0 and 2π are the same place. */
export function isPhase(units: string): boolean {
  return ['rad', 'radian', 'radians'].includes(units.trim().toLowerCase())
}

/** Into [0, 2π). */
export function wrap(v: number): number {
  const w = v % TAU
  return w < 0 ? w + TAU : w
}

/** Node numbers (0-based) from the smallest to the largest value; plain order without values. */
export function orderBy(size: number, values?: number[]): number[] {
  const ids = Array.from({ length: size }, (_, i) => i)
  return values ? ids.sort((a, b) => values[a] - values[b] || a - b) : ids
}

/** Mean of e^(iθ): its length is the order parameter r, its angle the mean phase ψ. */
export function orderParameter(phases: number[]): { r: number; psi: number } {
  let c = 0
  let s = 0
  for (const th of phases) {
    c += Math.cos(th)
    s += Math.sin(th)
  }
  return { r: Math.hypot(c, s) / phases.length, psi: Math.atan2(s, c) }
}

/** Color limits that a few extreme nodes (a Lorentzian's tails) cannot stretch: 5th to 95th percentile. */
export function robustRange(values: number[]): [number, number] {
  const s = [...values].sort((a, b) => a - b)
  const at = (q: number) => s[Math.round(q * (s.length - 1))]
  const [lo, hi] = [at(0.05), at(0.95)]
  return hi > lo ? [lo, hi] : [lo - 1, hi + 1]
}

/** Fewer frames than this per oscillation and the picture can show motion that is not there. */
export const MIN_FRAMES_PER_CYCLE = 5

export const isCoarse = (n: NetworkOutput) => n.frames_per_cycle != null && n.frames_per_cycle < MIN_FRAMES_PER_CYCLE

/** How long a time range gives about 15 frames per oscillation. */
export function detailLength(n: NetworkOutput): number {
  const span = n.t[n.t.length - 1] - n.t[0]
  return Number((span * Math.min(1, (n.frames_per_cycle ?? 15) / 15)).toPrecision(2))
}

export function networkTabs(spec: ModelSpec) {
  const fields = spec.network?.fields ?? []
  return { phase: fields.some((f) => isPhase(f.units)), profile: fields.some((f) => !isPhase(f.units)) }
}
