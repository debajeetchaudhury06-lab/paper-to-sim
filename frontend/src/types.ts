// Mirrors backend/app/schemas.py. Keep the two in sync.

export interface StateVariable {
  name: string
  description: string
  units: string
  initial_value: number
}

export interface Parameter {
  name: string
  description: string
  units: string
  default: number
  min: number
  max: number
}

export interface Equation {
  state: string
  rhs: string
}

export interface TimeSpan {
  t_start: number
  t_end: number
  n_points: number
}

export interface SolverHints {
  stiff: boolean
  method: string | null
}

export interface Assumption {
  target: string
  value: string
  reason: string
  reviewed: boolean
}

export const VALIDATION_METRICS = [
  'max',
  'min',
  'time_of_max',
  'time_of_min',
  'first_local_max',
  'time_of_first_local_max',
  'final_value',
  'value_at',
  'equilibrium_value',
  'period',
  'frequency',
  'angular_frequency',
  'amplitude',
  'oscillation_count',
  'growth_rate',
  'decay_rate',
  'time_average',
  'rms',
  'front_speed',
  'lyapunov',
  'orbit_period',
  'event_count',
  'event_rate',
  'mean_event_interval',
  'first_event_time',
  'last_event_time',
] as const
export const EVENT_METRICS = new Set<string>(['event_count', 'event_rate', 'mean_event_interval', 'first_event_time', 'last_event_time'])
export type ValidationMetric = (typeof VALIDATION_METRICS)[number]

export interface ValidationTarget {
  quantity: string
  expected_value: number | null
  units: string
  tolerance: number | null
  tolerance_reason: string | null
  location_in_paper: string
  expression: string | null
  metric: ValidationMetric | null
  at_time: number | null
  at_x: number | null
  t_window: [number, number] | null
  level: number | null
  printed_value: string | null
  event: string | null
}

export interface ValidationResult {
  checkable: boolean
  quantity: string
  units: string
  location_in_paper: string
  at_time: number | null
  note: string
  metric: string | null
  expression: string | null
  expected: number | null
  computed: number | null
  error: number | null
  error_kind: 'relative' | 'absolute' | null
  tolerance: number | null
  loose_tolerance: boolean
  tolerance_reason: string | null
  tolerance_source: 'spec' | 'printed digits' | 'default' | null
  event: string | null
  passed: boolean | null
}

export type ConfidenceLevel = 'high' | 'medium' | 'low'

export interface Confidence {
  level: ConfidenceLevel
  note: string
}

export interface BoundaryCondition {
  type: 'dirichlet' | 'neumann' | 'periodic'
  value: string
}

export interface PDEField {
  name: string
  description: string
  units: string
  initial: string
  left: BoundaryCondition
  right: BoundaryCondition
}

export interface PDESpec {
  space_var: string
  x_min: number
  x_max: number
  n_grid: number
  fields: PDEField[]
  equations: { field: string; rhs: string }[]
}

export interface ModelSpec {
  title: string
  extractable: boolean
  not_extractable_reason: string | null
  kind: 'ode' | 'pde1d' | 'map' | 'hamiltonian'
  hamiltonian: HamiltonianSpec | null
  events: ModelEvent[]
  threshold_checks: ThresholdCheck[]
  pde: PDESpec | null
  independent_var: string
  state_variables: StateVariable[]
  parameters: Parameter[]
  equations: Equation[]
  time_span: TimeSpan | null
  solver_hints: SolverHints
  assumptions: Assumption[]
  validation_targets: ValidationTarget[]
  reference_curves: ReferenceCurve[]
  conserved: ConservedQuantity[]
  nonnegative: string[]
  confidence: Confidence
}

export interface SweepMeasure {
  metric: ValidationMetric
  expression?: string | null
  event?: string | null
  at_time?: number | null
  at_x?: number | null
  t_window?: [number, number] | null
  level?: number | null
}

export interface ThresholdCheck {
  quantity: string
  parameter: string
  search_range: [number, number]
  measure: SweepMeasure
  crosses: number
  direction: 'rising' | 'falling' | 'either'
  t_end: number | null
  samples: number
  expected_value: number
  printed_value: string | null
  units: string
  tolerance: number | null
  tolerance_reason: string | null
  location_in_paper: string
}

export interface ThresholdResult {
  quantity: string
  parameter: string
  expected: number
  found: boolean
  value: number | null
  uncertainty: number | null
  error: number | null
  tolerance: number | null
  passed: boolean | null
  note: string
  coarse: [number, number | null][]
}

export interface SweepRequest {
  spec: ModelSpec
  parameter: string
  low: number
  high: number
  n: number
  mode: 'bifurcation' | 'measure'
  variable?: string | null
  measure?: SweepMeasure | null
  params: Record<string, number>
  initial: Record<string, number>
  t_end?: number | null
}

export interface SweepPoint {
  value: number
  y?: number
  points?: number[]
  error?: string
}

export type SweepMessage =
  | { type: 'points'; points: SweepPoint[]; done: number; total: number }
  | { type: 'done'; elapsed: number; stopped: string; done: number; total: number }

export interface ModelEvent {
  name: string
  condition: string
  direction: 'rising' | 'falling' | 'both'
  reset: { state: string; value: string }[]
  terminal: boolean
}

export interface HamiltonianSpec {
  H: string
  pairs: { q: string; p: string }[]
  section: { variable: string; value: number } | null
}

export interface PoincareData {
  section: string
  axes: [string, string]
  x: number[]
  y: number[]
  t: number[]
}

export interface ConservedQuantity {
  label: string
  expression: string
  tolerance: number
}

export interface SanityResult {
  kind: 'conservation' | 'nonnegative' | 'grid_refinement'
  label: string
  passed: boolean | null
  value: number | null
  tolerance: number | null
  note: string
}

export interface SimulateRequest {
  spec: ModelSpec
  params: Record<string, number>
  initial: Record<string, number>
  t_end?: number
  n_points?: number
  refine_check?: boolean
}

export interface SimulateResponse {
  success: boolean
  message: string
  t: number[]
  states: Record<string, number[]>
  params_used: Record<string, number>
  initial_used: Record<string, number>
  validations: ValidationResult[]
  analysis: AnalysisResult | null
  curves: CurveComparison[]
  x: number[]
  fields: Record<string, number[][]>
  sanity: SanityResult[]
  cobweb: { x: number[]; fx: number[] } | null
  energy: number[]
  poincare: PoincareData | null
  derived_equations: Equation[]
  events: Record<string, number[]>
}

export interface ReferenceCurve {
  label: string
  expression: string
  points: [number, number][]
  kind: 'digitized' | 'formula' | 'table'
  tolerance?: number | null
  source: string
  at_x?: number | null
  at_time?: number | null
}

export interface CurveComparison {
  label: string
  expression: string
  kind: string
  source: string
  checkable: boolean
  note: string
  nrmse: number | null
  verdict: 'close' | 'fair' | 'poor' | null
  points_used: number
  paper_t: number[]
  paper_y: number[]
  sim_y: (number | null)[]
  axis: 't' | 'x'
  sim_axis: number[]
  is_check: boolean
  passed: boolean | null
  tolerance: number | null
  max_error: number | null
}

export interface FixedPoint {
  coords: Record<string, number>
  eigenvalues: [number, number][]
  classification: string
  stability: 'stable' | 'unstable' | 'marginal'
  hyperbolic: boolean
}

export interface AnalysisResult {
  autonomous: boolean
  state_order: string[]
  jacobian: string[][]
  fixed_points: FixedPoint[]
  continuum: boolean
  discrete: boolean
  note: string
}

export interface ExtractResponse {
  spec: ModelSpec
  attempts: number
  model: string
  usage: { input_tokens: number; output_tokens: number }
  warnings: string[]
  attempt_errors: string[]
}

export interface ExampleInfo {
  id: string
  title: string
  extractable: boolean
}

/** Where the currently loaded spec came from. */
export type SpecSource =
  | { kind: 'pdf'; fileName: string; meta: ExtractResponse }
  | { kind: 'json'; fileName: string }
  | { kind: 'example'; fileName: string }

export type Theme = 'dark' | 'light'

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
}

export interface AskResponse {
  answer: string
  model: string
  usage: { input_tokens: number; output_tokens: number }
}
