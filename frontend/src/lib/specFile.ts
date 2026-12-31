import type { Citation, ModelSpec } from '../types'

export type RawSpec = ModelSpec & {
  validation_target?: ModelSpec['validation_targets'][number] | null
  /** Written by our own export when something was changed: the spec as it came from the paper. */
  original?: RawSpec | null
}

/** Fill in fields that older saved specs do not have. */
export function normalizeSpec(raw: RawSpec): ModelSpec {
  const { validation_target, original: _original, ...s } = raw
  const targets = s.validation_targets ?? (validation_target ? [validation_target] : [])
  return {
    ...s,
    kind: s.kind ?? 'ode',
    pde: s.pde ?? null,
    hamiltonian: s.hamiltonian ?? null,
    events: s.events ?? [],
    threshold_checks: s.threshold_checks ?? [],
    history: s.history ?? [],
    noise: s.noise ?? [],
    ensemble: s.ensemble ?? null,
    eigen: s.eigen ?? null,
    network: s.network ?? null,
    paper: s.paper
      ? {
          ...s.paper,
          title: s.paper.title ?? null,
          year: s.paper.year ?? null,
          venue: s.paper.venue ?? null,
          question: s.paper.question ?? null,
          conclusion: s.paper.conclusion ?? null,
          authors: s.paper.authors ?? [],
          background: s.paper.background ?? [],
          method: s.paper.method ?? [],
          results: s.paper.results ?? [],
          figures: s.paper.figures ?? [],
          limitations: s.paper.limitations ?? [],
          covered: s.paper.covered ?? [],
          not_covered: s.paper.not_covered ?? [],
        }
      : null,
    assumptions: (s.assumptions ?? []).map((a) => ({ ...a, reviewed: a.reviewed ?? false })),
    reference_curves: s.reference_curves ?? [],
    conserved: s.conserved ?? [],
    nonnegative: s.nonnegative ?? [],
    validation_targets: targets.map((t) => ({
      ...t,
      expression: t.expression ?? null,
      metric: t.metric ?? null,
      at_time: t.at_time ?? null,
      tolerance_reason: t.tolerance_reason ?? null,
      at_x: t.at_x ?? null,
      t_window: t.t_window ?? null,
      level: t.level ?? null,
      printed_value: t.printed_value ?? null,
      event: t.event ?? null,
      statistic: t.statistic ?? null,
      mode: t.mode ?? null,
      source: t.source ?? null,
      axis_range: t.axis_range ?? null,
    })),
  }
}

/** JSON of the spec without citations: they never change the simulation. */
export const modelJson = (s: object) => JSON.stringify(s, (k, v) => (k === 'citation' ? undefined : v))

/**
 * What goes in the exported file. Slider positions become the defaults, so a changed value must not
 * keep a "verified" quote that states a different number: its check result is dropped. The paper's
 * own spec travels along, so the file still knows (and can restore) every original value.
 */
export function exportable(current: ModelSpec, original: ModelSpec | null): RawSpec {
  if (!original || modelJson(current) === modelJson(original)) return current
  const clean = <T extends { citation?: Citation | null }>(items: T[], from: T[], id: keyof T, value: keyof T) =>
    items.map((x) => {
      const was = from.find((y) => y[id] === x[id])
      return x.citation && was && was[value] !== x[value] ? { ...x, citation: { ...x.citation, check: null } } : x
    })
  return {
    ...current,
    state_variables: clean(current.state_variables, original.state_variables, 'name', 'initial_value'),
    parameters: clean(current.parameters, original.parameters, 'name', 'default'),
    validation_targets: clean(current.validation_targets, original.validation_targets, 'quantity', 'expected_value'),
    threshold_checks: clean(current.threshold_checks, original.threshold_checks, 'quantity', 'expected_value'),
    original,
  }
}

export function slug(title: string): string {
  return (
    title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '')
      .slice(0, 50) || 'model'
  )
}
