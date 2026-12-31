import type { ModelSpec, SpecSource } from '../types'
import { normalizeSpec, type RawSpec } from './specFile.ts'

/**
 * The .specphys.json file: a model with its slider positions, pins and results, for someone else to open.
 *
 * A file can be edited by hand, so nothing in it is taken as proven:
 * - the server checks the model before it is used (see /spec/check),
 * - stored results are labelled "saved, not rerun" until the simulation has run here,
 * - "this quote was found in the PDF" is dropped, and comes back only by attaching the PDF.
 * The PDF itself is not in the file, because most papers are copyrighted. Its hash is.
 */
export const FORMAT = 'specphys-bundle'
export const VERSION = 1
export const APP_VERSION = '4.3'
export const MAX_FILE_BYTES = 20 * 1024 * 1024
export const MAX_PINS = 20

export interface Values {
  params: Record<string, number>
  initial: Record<string, number>
  tEnd: number
}

export interface Pin extends Values {
  name: string
}

export interface SavedCheck {
  quantity: string
  units: string
  expected: number | null
  computed: number | null
  passed: boolean | null
}

export interface SavedResults {
  passed: number
  total: number
  checks: SavedCheck[]
}

export interface PaperFile {
  fileName: string
  sha256: string | null
}

export interface Opened {
  spec: ModelSpec
  original: ModelSpec | null
  values: Values | null
  pins: Pin[]
  results: SavedResults | null
  paper: PaperFile | null
  model: string | null
}

export function makeBundle(b: {
  spec: ModelSpec
  original: ModelSpec | null
  source: SpecSource | null
  values: Values
  pins: Pin[]
  results: SavedResults | null
  paper: PaperFile | null
}) {
  const { source } = b
  return {
    format: FORMAT,
    version: VERSION,
    app_version: APP_VERSION,
    saved_at: new Date().toISOString(),
    paper: b.paper && { file_name: b.paper.fileName, sha256: b.paper.sha256 },
    extraction: { model: source?.kind === 'pdf' ? source.meta.model : source?.kind === 'json' || source?.kind === 'library' ? (source.model ?? null) : null },
    spec: b.spec,
    original: b.original,
    state: b.values,
    pins: b.pins,
    results: b.results,
  }
}

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => typeof v === 'object' && v !== null && !Array.isArray(v)
const text = (v: unknown, max: number) => (typeof v === 'string' ? v.slice(0, max) : '')
const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const count = (v: unknown) => (Number.isInteger(v) && (v as number) >= 0 && (v as number) < 1000 ? (v as number) : null)

function numbers(v: unknown): Record<string, number> {
  if (!isObj(v)) return {}
  return Object.fromEntries(Object.entries(v).filter((e): e is [string, number] => num(e[1]) !== null))
}

function valuesFrom(v: unknown): Values | null {
  if (!isObj(v)) return null
  const tEnd = num(v.tEnd)
  return tEnd === null || tEnd <= 0 ? null : { params: numbers(v.params), initial: numbers(v.initial), tEnd }
}

function pinsFrom(v: unknown): Pin[] {
  if (!Array.isArray(v)) return []
  const out: Pin[] = []
  for (const p of v.slice(0, MAX_PINS)) {
    const values = valuesFrom(p)
    const name = isObj(p) ? text(p.name, 40).trim() : ''
    if (values && name && !out.some((q) => q.name === name)) out.push({ name, ...values })
  }
  return out
}

function resultsFrom(v: unknown): SavedResults | null {
  if (!isObj(v)) return null
  const passed = count(v.passed)
  const total = count(v.total)
  if (passed === null || total === null || passed > total) return null
  const checks = (Array.isArray(v.checks) ? v.checks : []).filter(isObj).slice(0, 20)
  return {
    passed,
    total,
    checks: checks.map((c) => ({
      quantity: text(c.quantity, 300),
      units: text(c.units, 60),
      expected: num(c.expected),
      computed: num(c.computed),
      passed: typeof c.passed === 'boolean' ? c.passed : null,
    })),
  }
}

/** Forget every "found in the PDF". A "not found" stays, so editing a file cannot turn a bad source into an unknown one. */
export function dropProof<T>(node: T): T {
  if (Array.isArray(node)) return node.map(dropProof) as T
  if (!isObj(node)) return node
  return Object.fromEntries(
    Object.entries(node).map(([k, v]) => {
      if (k !== 'check' || !isObj(v)) return [k, dropProof(v)]
      return [k, v.status === 'not_found' && !v.value_on_page ? v : null]
    }),
  ) as T
}

/** Read a .specphys.json, or a plain .spec.json (also one still inside a ```json fence). */
export function parseFile(raw: string): Opened {
  const fenced = raw.match(/^\s*```(?:json)?\s*([\s\S]*?)```/)
  const obj: unknown = JSON.parse(fenced ? fenced[1] : raw)
  if (!isObj(obj)) throw new Error('This file does not hold a model.')
  const bundled = obj.format === FORMAT
  if (bundled && obj.version !== VERSION) {
    throw new Error(`This file has format version ${String(obj.version)}, and this site reads version ${VERSION}. It was probably saved by a newer SpecPhys.`)
  }
  const spec = bundled ? obj.spec : obj
  if (!isObj(spec) || !('title' in spec) || !('confidence' in spec)) {
    throw new Error('This JSON does not look like a model (missing title or confidence).')
  }
  const original = bundled ? obj.original : spec.original
  const paper = bundled && isObj(obj.paper) ? obj.paper : null
  return {
    spec: normalizeSpec(dropProof(spec) as unknown as RawSpec),
    original: isObj(original) ? normalizeSpec(dropProof(original) as unknown as RawSpec) : null,
    values: bundled ? valuesFrom(obj.state) : null,
    pins: bundled ? pinsFrom(obj.pins) : [],
    results: bundled ? resultsFrom(obj.results) : null,
    paper: paper && text(paper.file_name, 200) ? { fileName: text(paper.file_name, 200), sha256: text(paper.sha256, 64) || null } : null,
    model: bundled && isObj(obj.extraction) ? text(obj.extraction.model, 60) || null : null,
  }
}

/** Saved values on the current model: unknown names are ignored, new ones keep their default, all stay in range. */
export function fitValues(spec: Pick<ModelSpec, 'parameters' | 'state_variables' | 'time_span'>, v: Values): Values {
  return {
    params: Object.fromEntries(
      spec.parameters.map((p) => [p.name, Math.min(p.max, Math.max(p.min, v.params[p.name] ?? p.default))]),
    ),
    initial: Object.fromEntries(spec.state_variables.map((s) => [s.name, v.initial[s.name] ?? s.initial_value])),
    tEnd: v.tEnd,
  }
}

export function sameValues(a: Values, b: Values): boolean {
  const same = (x: Record<string, number>, y: Record<string, number>) =>
    Object.keys(x).length === Object.keys(y).length && Object.keys(x).every((k) => x[k] === y[k])
  return a.tEnd === b.tEnd && same(a.params, b.params) && same(a.initial, b.initial)
}
