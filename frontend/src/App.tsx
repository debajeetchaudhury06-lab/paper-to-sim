import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, extractFromPdf, getExample, simulate } from './api'
import ExtractProgress from './components/ExtractProgress'
import ModelSummary from './components/ModelSummary'
import ParamSliders from './components/ParamSliders'
import PhasePlot from './components/PhasePlot'
import SpecEditor from './components/SpecEditor'
import SpecLoader from './components/SpecLoader'
import TimeSeriesPlot from './components/TimeSeriesPlot'
import ValidationCard from './components/ValidationCard'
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
  return normalizeSpec(obj as ModelSpec)
}

/** Fill in fields that specs saved before Phase 4 do not have. */
function normalizeSpec(s: ModelSpec): ModelSpec {
  return {
    ...s,
    assumptions: (s.assumptions ?? []).map((a) => ({ ...a, reviewed: a.reviewed ?? false })),
    validation_target: s.validation_target
      ? {
          ...s.validation_target,
          expression: s.validation_target.expression ?? null,
          tolerance_reason: s.validation_target.tolerance_reason ?? null,
          metric: s.validation_target.metric ?? null,
          at_time: s.validation_target.at_time ?? null,
        }
      : null,
  }
}

function slug(title: string): string {
  return (
    title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '')
      .slice(0, 50) || 'model'
  )
}

export default function App() {
  const [spec, setSpec] = useState<ModelSpec | null>(null)
  const [originalSpec, setOriginalSpec] = useState<ModelSpec | null>(null)
  const [source, setSource] = useState<SpecSource | null>(null)
  const [params, setParams] = useState<Record<string, number>>({})
  const [initial, setInitial] = useState<Record<string, number>>({})
  const [tEnd, setTEnd] = useState(10)

  const [result, setResult] = useState<SimulateResponse | null>(null)
  const [simError, setSimError] = useState<string | null>(null)
  const [simulating, setSimulating] = useState(false)

  const [loading, setLoading] = useState<string | null>(null) // message while loading an example
  const [extracting, setExtracting] = useState<{ fileName: string; startedAt: number } | null>(null)
  const extractCtrl = useRef<AbortController | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  const loadSpec = useCallback((raw: ModelSpec, src: SpecSource) => {
    const s = normalizeSpec(raw)
    const d = defaultsOf(s)
    setSpec(s)
    setOriginalSpec(s)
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
    const ctrl = new AbortController()
    extractCtrl.current = ctrl
    setExtracting({ fileName: file.name, startedAt: Date.now() })
    setLoadError(null)
    try {
      const res = await extractFromPdf(file, ctrl.signal)
      loadSpec(res.spec, { kind: 'pdf', fileName: file.name, meta: res })
    } catch (err) {
      if ((err as Error).name === 'AbortError') setLoadError('Extraction cancelled.')
      else setLoadError(err instanceof Error ? err.message : String(err))
    } finally {
      if (extractCtrl.current === ctrl) {
        extractCtrl.current = null
        setExtracting(null)
      }
    }
  }

  const cancelExtraction = () => extractCtrl.current?.abort()

  const handleJson = async (file: File) => {
    setLoadError(null)
    try {
      const s = parseSpecText(await file.text())
      loadSpec(s, { kind: 'json', fileName: file.name })
    } catch (err) {
      setLoadError(`Could not read ${file.name}: ${err instanceof Error ? err.message : String(err)}`)
    }
  }

  const handleExample = async (id: string) => {
    setLoading('Loading example...')
    setLoadError(null)
    try {
      loadSpec(await getExample(id), { kind: 'example', fileName: id })
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(null)
    }
  }

  // ---------- simulation (debounced, latest request wins) ----------

  const inflight = useRef<AbortController | null>(null)

  // Ticking an assumption as reviewed changes the spec object but not the model,
  // so key the effect on the model content only.
  const simKey = spec ? JSON.stringify({ ...spec, assumptions: [] }) : ''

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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [simKey, params, initial, tEnd])

  // ---------- editing ----------

  /** Apply an edited spec without resetting the user's slider positions. */
  const updateSpec = (next: ModelSpec) => {
    if (spec) {
      setParams((cur) => {
        const out: Record<string, number> = {}
        for (const p of next.parameters) {
          const before = spec.parameters.find((q) => q.name === p.name)
          // A changed default moves the slider to it; otherwise keep the slider, clamped to the new range.
          const v = before && before.default !== p.default ? p.default : (cur[p.name] ?? p.default)
          out[p.name] = Math.min(p.max, Math.max(p.min, v))
        }
        return out
      })
    }
    setSpec(next)
  }

  const toggleReviewed = (i: number) => {
    if (!spec) return
    setSpec({
      ...spec,
      assumptions: spec.assumptions.map((a, j) => (j === i ? { ...a, reviewed: !a.reviewed } : a)),
    })
  }

  const exportSpec = () => {
    if (!spec) return
    const out: ModelSpec = {
      ...spec,
      parameters: spec.parameters.map((p) => ({ ...p, default: params[p.name] ?? p.default })),
      state_variables: spec.state_variables.map((s) => ({ ...s, initial_value: initial[s.name] ?? s.initial_value })),
      time_span: spec.time_span ? { ...spec.time_span, t_end: tEnd } : null,
    }
    const blob = new Blob([JSON.stringify(out, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${slug(spec.title)}.spec.json`
    a.click()
    URL.revokeObjectURL(url)
  }

  const revertEdits = () => {
    if (!originalSpec) return
    const d = defaultsOf(originalSpec)
    setSpec(originalSpec)
    setParams(d.params)
    setInitial(d.initial)
    setTEnd(d.tEnd)
  }

  // Reviewed ticks alone do not count as editing the model.
  const strip = (s: ModelSpec | null) =>
    s && JSON.stringify({ ...s, assumptions: s.assumptions.map((a) => ({ ...a, reviewed: false })) })
  const edited = spec !== null && strip(spec) !== strip(originalSpec)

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
          <SpecLoader
            busy={loading !== null || extracting !== null}
            onPdf={handlePdf}
            onJson={handleJson}
            onExample={handleExample}
          />

          {extracting && (
            <ExtractProgress
              fileName={extracting.fileName}
              startedAt={extracting.startedAt}
              onCancel={cancelExtraction}
            />
          )}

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

          {spec?.extractable && (
            <SpecEditor
              key={originalSpec?.title}
              spec={spec}
              edited={edited}
              onChange={updateSpec}
              onRevert={revertEdits}
              onExport={exportSpec}
            />
          )}

          {spec && source && <ModelSummary spec={spec} source={source} onToggleReviewed={toggleReviewed} />}
        </aside>

        <main className="main">
          {!spec && !loading && !extracting && (
            <div className="card empty">
              <h2>No model loaded</h2>
              <p className="muted">
                Upload a paper whose core model is a system of ODEs (oscillators, Lorenz, SIR, predator-prey, simple
                circuits), load a saved spec, or open one of the demo models.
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
                  <ValidationCard spec={spec} validation={result.validation} />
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
