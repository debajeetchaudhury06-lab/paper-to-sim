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
}

export interface ValidationTarget {
  quantity: string
  expected_value: number | null
  units: string
  tolerance: number | null
  location_in_paper: string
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
  validation_target: ValidationTarget | null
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
}

export interface ExtractResponse {
  spec: ModelSpec
  attempts: number
  model: string
  usage: { input_tokens: number; output_tokens: number }
  warnings: string[]
}

/** Where the currently loaded spec came from. */
export type SpecSource =
  | { kind: 'pdf'; fileName: string; meta: ExtractResponse }
  | { kind: 'json'; fileName: string }
  | { kind: 'example'; fileName: string }
