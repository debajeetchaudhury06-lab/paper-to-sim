import type {
  AskResponse,
  ChatMessage,
  ExampleInfo,
  ExtractResponse,
  LibraryInfo,
  LibraryPaper,
  ModelSpec,
  RescaleResponse,
  SimulateRequest,
  SimulateResponse,
  SweepMessage,
  SweepRequest,
  Diagnosis,
  ThresholdResult,
  VerifyCitationsResponse,
} from './types'

// Vite proxies /api to the FastAPI server (see vite.config.ts).
const BASE = import.meta.env.VITE_API_URL ?? '/api'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/** Turn a FastAPI error body into one readable string. */
function formatDetail(detail: unknown): string {
  if (typeof detail === 'string') return detail
  // Pydantic validation errors: [{loc: [...], msg: "..."}]
  if (Array.isArray(detail)) {
    return detail
      .map((e) => {
        const loc = Array.isArray(e?.loc) ? e.loc.filter((p: unknown) => p !== 'body').join('.') : ''
        return loc ? `${loc}: ${e?.msg}` : String(e?.msg ?? JSON.stringify(e))
      })
      .join('\n')
  }
  // Our /extract failure: {message, errors: [...]}
  if (detail && typeof detail === 'object' && 'message' in detail) {
    const d = detail as { message: string; errors?: string[] }
    return [d.message, ...(d.errors ?? [])].join('\n')
  }
  return JSON.stringify(detail)
}

const OFFLINE = import.meta.env.DEV
  ? 'Cannot reach the backend. Is uvicorn running on port 8000?'
  : 'Cannot reach the server. Check your connection and try again.'

// ---------- access code (deployed site only) ----------

const CODE_KEY = 'specphys-access-code'
let code = ''
try {
  code = localStorage.getItem(CODE_KEY) ?? ''
} catch {
  /* storage blocked: the code is asked for again next time */
}

type AskForCode = (wrong: boolean) => Promise<string | null>
let askForCode: AskForCode = async () => null
/** The dialog registers itself here. */
export function onCodeNeeded(fn: AskForCode) {
  askForCode = fn
}

/** Headers for the two calls that use Claude. Asks for the access code first if the server wants one. */
async function claudeHeaders(): Promise<Record<string, string>> {
  let tried = code !== ''
  for (;;) {
    const headers: Record<string, string> = code ? { 'X-Access-Code': code } : {}
    const state = await request<{ required: boolean; ok: boolean }>('/access', { method: 'GET', headers })
    if (state.ok) {
      try {
        if (code && state.required) localStorage.setItem(CODE_KEY, code)
      } catch {
        /* ignore */
      }
      return headers
    }
    const entered = await askForCode(tried)
    if (!entered) throw new ApiError(401, 'Reading papers and asking questions need an access code. Demos work without one.')
    // Header values must be plain ASCII; a pasted code can carry anything.
    code = entered.replace(/[^\x21-\x7e]/g, '')
    tried = true
  }
}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, init)
  } catch (err) {
    if ((err as Error).name === 'AbortError') throw err
    throw new ApiError(0, OFFLINE)
  }
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      if (body?.detail !== undefined) message = formatDetail(body.detail)
    } catch {
      /* non-JSON error body, keep status text */
    }
    throw new ApiError(res.status, message)
  }
  return res.json() as Promise<T>
}

export function simulate(body: SimulateRequest, signal?: AbortSignal): Promise<SimulateResponse> {
  return request('/simulate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
}

export async function extractFromPdf(file: File, signal?: AbortSignal): Promise<ExtractResponse> {
  const form = new FormData()
  form.append('file', file)
  const headers = await claudeHeaders()
  return request('/extract', { method: 'POST', headers, body: form, signal })
}

/** Check a spec's citations against a PDF attached after loading (spec from JSON or a demo). */
export function verifyCitations(file: File, spec: ModelSpec): Promise<VerifyCitationsResponse> {
  const form = new FormData()
  form.append('file', file)
  form.append('spec', JSON.stringify(spec))
  return request('/citations/verify', { method: 'POST', body: form })
}

/** Dimensionless groups and natural scales from the parameters' units (suggestions only). */
export function suggestRescaling(spec: ModelSpec, params: Record<string, number>): Promise<RescaleResponse> {
  return request('/units/rescale', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ spec, params }),
  })
}

export function listExamples(): Promise<ExampleInfo[]> {
  return request('/examples', { method: 'GET' })
}

export function getExample(id: string): Promise<ModelSpec> {
  return request(`/examples/${encodeURIComponent(id)}`, { method: 'GET' })
}

export function listLibrary(): Promise<LibraryInfo[]> {
  return request('/library', { method: 'GET' })
}

export function getLibraryPaper(id: string): Promise<LibraryPaper> {
  return request(`/library/${encodeURIComponent(id)}`, { method: 'GET' })
}

export async function askAboutModel(body: {
  spec: ModelSpec
  question: string
  params: Record<string, number>
  initial: Record<string, number>
  t_end: number
  history: ChatMessage[]
}): Promise<AskResponse> {
  const access = await claudeHeaders()
  return request('/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...access },
    body: JSON.stringify(body),
  })
}


/** Have the server check a model that came from a file, before anything here uses it. */
export function checkSpec(spec: ModelSpec, original: ModelSpec | null): Promise<{ spec: ModelSpec; original: ModelSpec | null }> {
  return request('/spec/check', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ spec, original }),
  })
}

/** Test possible reasons for one failed check (many runs; can take up to about 40 seconds). */
export function diagnoseCheck(
  spec: ModelSpec,
  check: number,
  params: Record<string, number>,
  initial: Record<string, number>,
  t_end: number,
): Promise<Diagnosis> {
  return request<Diagnosis>('/diagnose', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ spec, check, params, initial, t_end }),
  })
}

/** Run every threshold check of the spec (a coarse sweep plus bisection each; can take several seconds). */
export function runThresholds(
  spec: ModelSpec,
  params: Record<string, number>,
  initial: Record<string, number>,
  signal?: AbortSignal,
): Promise<ThresholdResult[]> {
  return request<ThresholdResult[]>('/threshold', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ spec, params, initial }),
    signal,
  })
}

/**
 * Stream a parameter sweep. The backend sends one JSON line per finished chunk of runs, so the
 * plot can fill in while the sweep is still going.
 */
export async function streamSweep(req: SweepRequest, onMessage: (m: SweepMessage) => void, signal?: AbortSignal) {
  let res: Response
  try {
    res = await fetch(`${BASE}/sweep`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(req),
      signal,
    })
  } catch (err) {
    if ((err as Error).name === 'AbortError') throw err
    throw new ApiError(0, OFFLINE)
  }
  if (!res.ok || !res.body) {
    let message = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      if (body?.detail !== undefined) message = formatDetail(body.detail)
    } catch {
      /* keep status text */
    }
    throw new ApiError(res.status, message)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true })
    let nl: number
    while ((nl = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, nl).trim()
      buf = buf.slice(nl + 1)
      if (line) onMessage(JSON.parse(line) as SweepMessage)
    }
  }
  if (buf.trim()) onMessage(JSON.parse(buf) as SweepMessage)
}
