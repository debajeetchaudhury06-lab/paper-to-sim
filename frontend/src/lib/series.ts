import type { ModelSpec } from '../types'

/** What the time plots draw: the state variables, or a network's observables (it has no single states). */
export function plotSeries(spec: ModelSpec): { name: string; units: string; description: string }[] {
  return spec.kind === 'network' ? (spec.network?.observables ?? []) : spec.state_variables
}
