import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, extractFromPdf, getPendulumExample, simulate } from './api'
import ModelSummary from './components/ModelSummary'
import ParamSliders from './components/ParamSliders'
import PhasePlot from './components/PhasePlot'
import SpecLoader from './components/SpecLoader'
import TimeSeriesPlot from './components/TimeSeriesPlot'
import type { ModelSpec, SimulateResponse, SpecSource } from './types'

const DEBOUNCE_MS = 150

function defaultsOf(spec: ModelSpec) {
  return {
    params: Object.fromEntries(spec.parameters.map((p) => [p.name, p.default])),
    initial: Object.fromEntries(spec.state_variables.map((s) => [s.name, s.initial_value])),
    tEnd: spec.time_span?.t_end ?? 10,
  }
}

/** Accept a spec file that still has a ```json fence around it. */
function parseSpecText(text: string): ModelSpec {
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/)
  const obj = JSON.parse(fenced ? fenced[1] : text)
  if (!obj || typeof obj !== 'object' || !('title' in obj) || !('confidence' in obj)) {
    throw new Error('This JSON does not look like a model spec (missing title or confidence).')
  }
  return obj as ModelSpec
}

export default function App() {
  const [spec, setSpec] = useState<ModelSpec | null>(null)
  const [source, setSource] = useState<SpecSource | null>(null)
  const [params, setParams] = useState<Record<string, number>>({})
  const [initial, setInitial] = useState<Record<string, number>>({})
  const [tEnd, setTEnd] = useState(10)

  const [result, setResult] = useState<SimulateResponse | null>(null)
  const [simError, setSimError] = useState<string | null>(null)
  const [simulating, setSimulating] = useState(false)

  const [loading, setLoading] = useState<string | null>(null) // message while extracting / loading
  const [loadError, setLoadError] = useState<string | null>(null)

  const loadSpec = useCallback((s: ModelSpec, src: SpecSource) => {
    const d = defaultsOf(s)
    setSpec(s)
    setSource(src)
    setParams(d.params)
    setInitial(d.initial)
    setTEnd(d.tEnd)
    setResult(null)
    setSimError(null)
    setLoadError(null)
  }, [])

  // ---------- loading ----------

  const handlePdf = async (file: File) => {
    setLoading(`Reading ${file.name} with Claude. This usually takes 30 to 90 seconds...`)
    setLoadError(null)
    try {
      const res = await extractFromPdf(file)
      loadSpec(res.spec, { kind: 'pdf', fileName: file.name, meta: res })
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(null)
    }
  }

  const handleJson = async (file: File) => {
    setLoadError(null)
    try {
      const s = parseSpecText(await file.text())
      loadSpec(s, { kind: 'json', fileName: file.name })
    } catch (err) {
      setLoadError(`Could not read ${file.name}: ${err instanceof Error ? err.message : String(err)}`)
    }
  }

  const handleExample = async () => {
    setLoading('Loading example...')
    setLoadError(null)
    try {
      loadSpec(await getPendulumExample(), { kind: 'example', fileName: 'pendulum' })
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(null)
    }
  }

  // ---------- simulation (debounced, latest request wins) ----------

  const inflight = useRef<AbortController | null>(null)

  useEffect(() => {
    if (!spec || !spec.extractable) return

    const timer = setTimeout(async () => {
      inflight.current?.abort()
      const ctrl = new AbortController()
      inflight.current = ctrl
      setSimulating(true)
      try {
        const res = await simulate({ spec, params, initial, t_end: tEnd }, ctrl.signal)
        if (!ctrl.signal.aborted) {
          setResult(res)
          setSimError(null)
        }
      } catch (err) {
        if ((err as Error).name === 'AbortError') return
        // Keep the last good plot on screen and show why the new run failed.
        setSimError(err instanceof ApiError ? err.message : String(err))
      } finally {
        if (inflight.current === ctrl) setSimulating(false)
      }
    }, DEBOUNCE_MS)

    return () => clearTimeout(timer)
  }, [spec, params, initial, tEnd])

  const resetValues = () => {
    if (!spec) return
    const d = defaultsOf(spec)
    setParams(d.params)
    setInitial(d.initial)
    setTEnd(d.tEnd)
  }

  // ---------- render ----------

  return (
    <div className="app">
      <header className="topbar">
        <h1>Paper-to-Simulation</h1>
        <span className="muted">Turn a physics paper's ODE model into a simulation you can explore</span>
      </header>

      <div className="layout">
        <aside className="sidebar">
          <SpecLoader busy={loading !== null} onPdf={handlePdf} onJson={handleJson} onExample={handleExample} />

          {loading && (
            <div className="card status">
              <div className="spinner" /> {loading}
            </div>
          )}
          {loadError && <div className="card error">{loadError}</div>}

          {spec?.extractable && (
            <ParamSliders
              spec={spec}
              params={params}
              initial={initial}
              tEnd={tEnd}
              onParam={(n, v) => setParams((p) => ({ ...p, [n]: v }))}
              onInitial={(n, v) => setInitial((p) => ({ ...p, [n]: v }))}
              onTEnd={setTEnd}
              onReset={resetValues}
            />
          )}

          {spec && source && <ModelSummary spec={spec} source={source} />}
        </aside>

        <main className="main">
          {!spec && !loading && (
            <div className="card empty">
              <h2>No model loaded</h2>
              <p className="muted">
                Upload a paper whose core model is a system of ODEs (oscillators, Lorenz, SIR, predator-prey, simple
                circuits), load a saved spec, or start with the pendulum example.
              </p>
            </div>
          )}

          {spec && !spec.extractable && (
            <div className="card empty">
              <h2>Nothing to simulate</h2>
              <p>{spec.not_extractable_reason}</p>
              <p className="muted small">
                The app only simulates systems of ordinary differential equations. It reports this instead of forcing a
                model out of the paper.
              </p>
            </div>
          )}

          {spec?.extractable && (
            <>
              <div className={`sim-status small ${simError ? 'error-text' : 'muted'}`}>
                {simulating ? 'Simulating...' : simError ? 'Last change failed:' : result?.message}
              </div>
              {simError && <pre className="card error">{simError}</pre>}

              {result && (
                <div className={simulating ? 'plots stale' : 'plots'}>
                  <TimeSeriesPlot spec={spec} result={result} />
                  {spec.state_variables.length >= 2 && <PhasePlot spec={spec} result={result} />}
                </div>
              )}
            </>
          )}
        </main>
      </div>
    </div>
  )
}
