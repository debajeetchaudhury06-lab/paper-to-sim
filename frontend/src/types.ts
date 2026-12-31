// Mirrors backend/app/schemas.py. Keep the two in sync.

/** Result of looking a citation's quote up in the PDF text. Set by the backend, never by Claude. */
export interface CitationCheck {
  status: 'verified' | 'page_corrected' | 'not_found' | 'no_text_layer'
  found_page: number | null
  score: number
  /** False: the quote is real but does not contain the number it is cited for. */
  value_in_quote?: boolean | null
}

/** Where in the paper an item comes from. page_number counts PDF file pages from 1. */
export interface Citation {
  page_number: number
  location_label: string | null
  quote_snippet: string
  check?: CitationCheck | null
}

export interface CitationReport {
  pages: number
  text_layer: boolean
  total: number
  verified: number
  page_corrected: number
  not_found: number
  value_missing?: number
}

export interface StateVariable {
  name: string
  description: string
  units: string
  initial_value: number
  printed_value?: string | null
  exact?: boolean | null
  citation?: Citation | null
}

export interface Parameter {
  name: string
  description: string
  units: string
  default: number
  min: number
  max: number
  printed_value?: string | null
  exact?: boolean | null
  citation?: Citation | null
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
  citation?: Citation | null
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
  'spectral_peak',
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
  'eigenvalue',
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
  statistic: 'mean' | 'variance' | 'std' | null
  mode: number | null
  source?: 'text' | 'table' | 'figure' | null
  axis_range?: number[] | null
  citation?: Citation | null
}

export type NumberLevel = 'text' | 'quote' | 'scan' | 'figure' | 'none' | 'unchecked'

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
  /** Where the paper's number came from. Null: a model with no sources at all. */
  level: NumberLevel | null
  level_text: string
  /** Does this check count in the score? */
  counted: boolean
  /** Figure values: the range compared with, and whether the simulation is inside it. */
  band: [number, number] | null
  in_band: boolean | null
  /** False: a late value of a chaotic run. No pass, no fail. */
  comparable: boolean
  tolerance: number | null
  loose_tolerance: boolean
  tolerance_reason: string | null
  tolerance_source: 'spec' | 'printed digits' | 'default' | null
  event: string | null
  mode: number | null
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
  citation?: Citation | null
  left: BoundaryCondition
  right: BoundaryCondition
}

export interface PDESpec {
  space_var: string
  space_units?: string | null
  x_min: number
  x_max: number
  n_grid: number
  fields: PDEField[]
  equations: { field: string; rhs: string }[]
}

/** One statement about the paper, with the passage it rests on. */
export interface PaperPoint {
  text: string
  citation?: Citation | null
}

/** What the whole paper says. Explanation only: nothing here is simulated. */
export interface PaperSummary {
  title: string | null
  authors: string[]
  year: number | null
  venue: string | null
  question: PaperPoint | null
  background: PaperPoint[]
  method: PaperPoint[]
  results: PaperPoint[]
  figures: (PaperPoint & { label: string })[]
  limitations: PaperPoint[]
  conclusion: PaperPoint | null
  covered: string[]
  not_covered: string[]
}

export interface ModelSpec {
  title: string
  extractable: boolean
  not_extractable_reason: string | null
  kind: 'ode' | 'pde1d' | 'map' | 'hamiltonian' | 'dde' | 'sde' | 'eigen' | 'network'
  network: NetworkSpec | null
  eigen: EigenSpec | null
  history: { state: string; rhs: string }[]
  noise: { state: string; rhs: string }[]
  ensemble: { paths: number; seed: number; substeps: number } | null
  hamiltonian: HamiltonianSpec | null
  events: ModelEvent[]
  threshold_checks: ThresholdCheck[]
  pde: PDESpec | null
  independent_var: string
  time_units?: string | null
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
  paper: PaperSummary | null
}

/** One number per node: exactly one of the three is set. */
export interface NodeValues {
  values?: number[] | null
  expr?: string | null
  dist?: { type: 'normal' | 'lorentzian' | 'uniform'; a: string; b: string; sampling?: string; seed?: number } | null
}

export interface NetworkCoupling {
  name: string
  topology: 'all_to_all' | 'ring' | 'chain' | 'lattice2d' | 'matrix' | 'edges'
  neighbors: number
  rows?: number | null
  cols?: number | null
  periodic: boolean
  matrix?: number[][] | null
  edges?: number[][] | null
  directed: boolean
  normalize: 'none' | 'size' | 'degree'
  units: string
  citation?: Citation | null
}

/** N identical coupled units: one equation per field, written for node `index`. */
export interface NetworkSpec {
  size: number
  size_name: string
  index: string
  boundary: 'periodic' | 'fixed' | 'free'
  fields: { name: string; description: string; units: string; initial: NodeValues; citation?: Citation | null }[]
  node_parameters: { name: string; description: string; units: string; value: NodeValues; citation?: Citation | null }[]
  couplings: NetworkCoupling[]
  equations: Equation[]
  observables: { name: string; description: string; units: string; expression: string }[]
}

/** Per-node results; `t` is a thinned copy of the run's times. */
export interface NetworkOutput {
  size: number
  t: number[]
  fields: Record<string, number[][]>
  node_parameters: Record<string, number[]>
  /** Frames per oscillation of a fast node; null if nothing oscillates. */
  frames_per_cycle?: number | null
}

export interface EigenSpec {
  space_var: string
  space_units?: string | null
  function: string
  eigenvalue_name: string
  x_min: number
  x_max: number
  A: { order: number; coef: string }[]
  B: { order: number; coef: string }[]
  left: { type: string }
  right: { type: string }
  n_grid: number | null
  n_modes: number
}

export interface EigenOutput {
  x: number[]
  values: number[]
  modes: number[][]
  potential: (number | null)[] | null
  dropped: number
}

export interface SweepMeasure {
  metric: ValidationMetric
  expression?: string | null
  event?: string | null
  at_time?: number | null
  at_x?: number | null
  t_window?: [number, number] | null
  level?: number | null
  statistic?: 'mean' | 'variance' | 'std' | null
  mode?: number | null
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
  citation?: Citation | null
}

export interface DiagnosisTest {
  id: 'sliders' | 'solver' | 'rounding' | 'start' | 'method'
  title: string
  status: 'can_explain' | 'partly' | 'not_enough' | 'not_tested'
  text: string
  low: number | null
  high: number | null
  witness: Record<string, number>
  runs: number
}

/** Possible reasons for one failed check. Never changes the check's result. */
export interface Diagnosis {
  check: number
  quantity: string
  expected: number | null
  computed: number | null
  failed: boolean
  summary: string
  tests: DiagnosisTest[]
  runs: number
  seconds: number
}

export interface DiagnosisState {
  running: boolean
  result: Diagnosis | null
  error: string | null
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
  level: NumberLevel | null
  level_text: string
  counted: boolean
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
  kind: 'conservation' | 'nonnegative' | 'grid_refinement' | 'nodes'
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
  /** Networks: send per-node values for this time range only, in full detail. */
  node_window?: [number, number] | null
  chaos_check?: boolean
}

export interface ChaosInfo {
  exponent: number
  halves: [number, number]
  fair_until: number | null
  start_gap: number
  text: string
  measures: { label: string; metric: string; expression: string | null; value: number; halves: number[] }[]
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
  /** Set only if the motion is chaotic at the current values. */
  chaos?: ChaosInfo | null
  chaos_possible?: boolean
  cobweb: { x: number[]; fx: number[] } | null
  energy: number[]
  poincare: PoincareData | null
  derived_equations: Equation[]
  events: Record<string, number[]>
  spread: Record<string, number[]>
  samples: Record<string, number[][]>
  paths: number
  eigen: EigenOutput | null
  network?: NetworkOutput | null
  units?: UnitReport | null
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
  citation?: Citation | null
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
  stability: 'stable' | 'unstable' | 'marginal' | 'unknown'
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

// ---- unit consistency (v3.7) ----

export interface UnitIssue {
  severity: 'mismatch' | 'conversion' | 'unnamed' | 'note' | 'info'
  where: string
  message: string
  suggestion: string | null
}

export interface UnitReport {
  status: 'ok' | 'warnings' | 'unchecked'
  time_units: string | null
  time_units_inferred: boolean
  space_units: string | null
  space_units_inferred: boolean
  all_dimensionless: boolean
  checked: number
  unchecked: number
  issues: UnitIssue[]
}

export interface DimensionlessGroup {
  expression: string
  value: number | null
  exponents: Record<string, number>
  note: string
}

export interface Scale {
  expression: string
  value: number
  units: string
}

export interface RescaleResponse {
  message: string
  groups: DimensionlessGroup[]
  time_scales: Scale[]
  length_scales: Scale[]
  spread: number | null
  reference: Scale | null
  rescaled_rates: { parameter: string; expression: string; value: number }[]
  hints: string[]
  skipped: string[]
}

export interface ExtractResponse {
  spec: ModelSpec
  attempts: number
  model: string
  usage: { input_tokens: number; output_tokens: number }
  warnings: string[]
  attempt_errors: string[]
  citations?: CitationReport | null
}

export interface VerifyCitationsResponse {
  spec: ModelSpec
  citations: CitationReport
  warnings: string[]
}

export interface ExampleInfo {
  id: string
  title: string
  extractable: boolean
}

/** A paper someone compared with its model by hand. */
export interface LibraryInfo {
  id: string
  title: string
  byline: string
  kind: string
  extractable: boolean
  passed: number
  total: number
  checked_by: string
  note: string
}

export interface LibraryPaper {
  spec: ModelSpec
  original: ModelSpec | null
  pins: { name: string; params: Record<string, number>; initial: Record<string, number>; tEnd: number }[]
  url: string
  paper_sha256: string
  checked_by: string
  checked_on: string
  note: string
  model: string | null
}

/** Where the currently loaded spec came from. */
export type SpecSource =
  | { kind: 'pdf'; fileName: string; meta: ExtractResponse }
  | { kind: 'json'; fileName: string; paper?: string | null; model?: string | null }
  | { kind: 'example'; fileName: string }
  | { kind: 'library'; fileName: string; url: string; checkedBy: string; checkedOn: string; note: string; model: string | null }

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
