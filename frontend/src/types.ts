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
] as const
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
  passed: boolean | null
}

export type ConfidenceLevel = 'high' | 'medium' | 'low'

export interface Confidence {
  level: ConfidenceLevel
  note: string
}

export interface ModelSpec {
  title: string
  extractable: boolean
  not_extractable_reason: string | null
  independent_var: string
  state_variables: StateVariable[]
  parameters: Parameter[]
  equations: Equation[]
  time_span: TimeSpan | null
  solver_hints: SolverHints
  assumptions: Assumption[]
  validation_targets: ValidationTarget[]
  reference_curves: ReferenceCurve[]
  confidence: Confidence
}

export interface SimulateRequest {
  spec: ModelSpec
  params: Record<string, number>
  initial: Record<string, number>
  t_end?: number
  n_points?: number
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
}

export interface ReferenceCurve {
  label: string
  expression: string
  points: [number, number][]
  kind: 'digitized' | 'formula'
  source: string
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
