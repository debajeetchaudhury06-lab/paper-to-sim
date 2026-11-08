import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, askAboutModel, extractFromPdf, getExample, runThresholds, simulate } from './api'
import ControlRail from './components/ControlRail'
import DetailsDrawer from './components/DetailsDrawer'
import EmptyState from './components/EmptyState'
import ExtractProgress from './components/ExtractProgress'
import PdePlotArea from './components/PdePlotArea'
import PlotArea from './components/PlotArea'
import TopBar, { type DrawerTab } from './components/TopBar'
import { useTheme } from './theme'
import type { ChatMessage, ModelSpec, SanityResult, SimulateResponse, SpecSource, ThresholdResult } from './types'

const DEBOUNCE_MS = 150

function defaultsOf(spec: ModelSpec) {
  return {
    params: Object.fromEntries(spec.parameters.map((p) => [p.name, p.default])),
    initial: Object.fromEntries(spec.state_variables.map((s) => [s.name, s.initial_value])),
    tEnd: spec.time_span?.t_end ?? 10,
  }
}

type RawSpec = ModelSpec & { validation_target?: ModelSpec['validation_targets'][number] | null }

/** Fill in fields that older saved specs do not have. */
function normalizeSpec(raw: RawSpec): ModelSpec {
  const { validation_target, ...s } = raw
  const targets = s.validation_targets ?? (validation_target ? [validation_target] : [])
  return {
    ...s,
    kind: s.kind ?? 'ode',
    pde: s.pde ?? null,
    hamiltonian: s.hamiltonian ?? null,
    events: s.events ?? [],
    threshold_checks: s.threshold_checks ?? [],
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
    })),
  }
}

/** Accept a spec file that still has a ```json fence around it. */
function parseSpecText(text: string): ModelSpec {
  const fenced = text.match(/```(?:json)?\s*([\s\S]*?)```/)
  const obj = JSON.parse(fenced ? fenced[1] : text)
  if (!obj || typeof obj !== 'object' || !('title' in obj) || !('confidence' in obj)) {
    throw new Error('This JSON does not look like a model spec (missing title or confidence).')
  }
  return normalizeSpec(obj as RawSpec)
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
  const [theme, toggleTheme] = useTheme()

  const [spec, setSpec] = useState<ModelSpec | null>(null)
  const [originalSpec, setOriginalSpec] = useState<ModelSpec | null>(null)
  const [source, setSource] = useState<SpecSource | null>(null)
  const [params, setParams] = useState<Record<string, number>>({})
  const [initial, setInitial] = useState<Record<string, number>>({})
  const [tEnd, setTEnd] = useState(10)

  const [result, setResult] = useState<SimulateResponse | null>(null)
  const [simError, setSimError] = useState<string | null>(null)
  const [simulating, setSimulating] = useState(false)
  // Grid-refinement check (PDEs): runs only on request because it re-solves on a finer grid.
  const [refine, setRefine] = useState<{ key: string; running: boolean; result: SanityResult | null; error: string | null } | null>(null)

  const [extracting, setExtracting] = useState<{ fileName: string; startedAt: number } | null>(null)
  const extractCtrl = useRef<AbortController | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [railCollapsed, setRailCollapsed] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [drawerTab, setDrawerTab] = useState<DrawerTab>('overview')

  const [chat, setChat] = useState<ChatMessage[]>([])
  const [chatPending, setChatPending] = useState(false)
  const [chatError, setChatError] = useState<string | null>(null)

  const pdfInput = useRef<HTMLInputElement>(null)
  const jsonInput = useRef<HTMLInputElement>(null)

  const loadSpec = useCallback((raw: ModelSpec, src: SpecSource) => {
    const s = normalizeSpec(raw as RawSpec)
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
    setChat([]) // a conversation belongs to one model
    setChatError(null)
    // A refused paper has nothing to plot: open the explanation straight away.
    if (!s.extractable) {
      setDrawerTab('overview')
      setDrawerOpen(true)
    }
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

  const handleJson = async (file: File) => {
    setLoadError(null)
    try {
      loadSpec(parseSpecText(await file.text()), { kind: 'json', fileName: file.name })
    } catch (err) {
      setLoadError(`Could not read ${file.name}: ${err instanceof Error ? err.message : String(err)}`)
    }
  }

  const handleExample = async (id: string) => {
    setLoadError(null)
    try {
      loadSpec(await getExample(id), { kind: 'example', fileName: id })
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err))
    }
  }

  // Reset the input so picking the same file twice still fires onChange.
  const pick = (cb: (f: File) => void) => (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (file) cb(file)
  }

  // ---------- simulation (debounced, latest request wins) ----------

  const inflight = useRef<AbortController | null>(null)
  // Ticking an assumption as reviewed changes the spec object but not the model,
  // so key the effect on the model content only.
  // For a Hamiltonian model the equations are derived from H by the backend, so they are not
  // an input: leaving them out means syncing the derived ones back does not trigger a new run.
  const simKey = spec
    ? JSON.stringify({ ...spec, assumptions: [], equations: spec.kind === 'hamiltonian' ? [] : spec.equations })
    : ''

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
          // Show the equations the backend derived from H (they change when H is edited).
          if (spec.kind === 'hamiltonian' && JSON.stringify(res.derived_equations) !== JSON.stringify(spec.equations)) {
            setSpec((cur) => (cur && cur.kind === 'hamiltonian' ? { ...cur, equations: res.derived_equations } : cur))
          }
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

  // The refinement result belongs to one exact run: any change to the model or values invalidates it.
  const runKey = `${simKey}|${JSON.stringify(params)}|${JSON.stringify(initial)}|${tEnd}`
  const refineFor = refine && refine.key === runKey ? refine : null

  // Threshold checks (each a sweep plus bisection): on request, tied to the exact run like refinement.
  const [thresholds, setThresholds] = useState<{
    key: string
    running: boolean
    results: ThresholdResult[] | null
    error: string | null
  } | null>(null)
  const thresholdsFor = thresholds && thresholds.key === runKey ? thresholds : null

  const runThresholdChecks = async () => {
    if (!spec) return
    const key = runKey
    setThresholds({ key, running: true, results: null, error: null })
    try {
      const results = await runThresholds(spec, params, initial)
      setThresholds({ key, running: false, results, error: null })
    } catch (err) {
      setThresholds({ key, running: false, results: null, error: err instanceof Error ? err.message : String(err) })
    }
  }

  const runRefine = async () => {
    if (!spec) return
    const key = runKey
    setRefine({ key, running: true, result: null, error: null })
    try {
      const res = await simulate({ spec, params, initial, t_end: tEnd, refine_check: true })
      const r = res.sanity.find((s) => s.kind === 'grid_refinement') ?? null
      setRefine({ key, running: false, result: r, error: null })
    } catch (err) {
      setRefine({ key, running: false, result: null, error: err instanceof Error ? err.message : String(err) })
    }
  }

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

  const resetValues = () => {
    if (!spec) return
    const d = defaultsOf(spec)
    setParams(d.params)
    setInitial(d.initial)
    setTEnd(d.tEnd)
  }

  // Reviewed ticks alone do not count as editing the model.
  const strip = (s: ModelSpec | null) =>
    s && JSON.stringify({ ...s, assumptions: s.assumptions.map((a) => ({ ...a, reviewed: false })) })
  const edited = spec !== null && strip(spec) !== strip(originalSpec)

  const askQuestion = async (question: string) => {
    if (!spec) return
    const history = chat
    setChat([...history, { role: 'user', content: question }])
    setChatPending(true)
    setChatError(null)
    try {
      const res = await askAboutModel({ spec, question, params, initial, t_end: tEnd, history })
      setChat((c) => [...c, { role: 'assistant', content: res.answer }])
    } catch (err) {
      setChatError(err instanceof Error ? err.message : String(err))
      setChat(history) // drop the unanswered question so it can be retried
    } finally {
      setChatPending(false)
    }
  }

  const openDrawer = (tab?: DrawerTab) => {
    if (tab) setDrawerTab(tab)
    setDrawerOpen(true)
  }

  // ---------- render ----------

  return (
    <div className="app">
      <TopBar
        spec={spec}
        validations={result?.validations ?? []}
        curves={result?.curves ?? []}
        sanity={result?.sanity ?? []}
        thresholds={thresholdsFor?.results ?? null}
        busy={extracting !== null}
        theme={theme}
        edited={edited}
        onUploadClick={() => pdfInput.current?.click()}
        onOpenClick={() => jsonInput.current?.click()}
        onExample={handleExample}
        onToggleTheme={toggleTheme}
        onOpenDetails={openDrawer}
      />

      {extracting && (
        <ExtractProgress
          fileName={extracting.fileName}
          startedAt={extracting.startedAt}
          onCancel={() => extractCtrl.current?.abort()}
        />
      )}
      {loadError && (
        <div className="load-error">
          <pre>{loadError}</pre>
          <button className="icon-btn" onClick={() => setLoadError(null)} title="Dismiss">
            ✕
          </button>
        </div>
      )}

      <div className="workspace">
        {spec?.extractable && (
          <ControlRail
            spec={spec}
            collapsed={railCollapsed}
            onToggle={() => setRailCollapsed((c) => !c)}
            params={params}
            initial={initial}
            tEnd={tEnd}
            onParam={(n, v) => setParams((p) => ({ ...p, [n]: v }))}
            onInitial={(n, v) => setInitial((p) => ({ ...p, [n]: v }))}
            onTEnd={setTEnd}
            onReset={resetValues}
          />
        )}

        <main className="stage">
          {!spec && !extracting && (
            <EmptyState onExample={handleExample} onUpload={() => pdfInput.current?.click()} />
          )}

          {spec && !spec.extractable && (
            <div className="empty refusal">
              <h1>Nothing to simulate</h1>
              <p>{spec.not_extractable_reason}</p>
              <p className="muted small">
                The app simulates systems of ordinary differential equations, Hamiltonian systems, 1D partial differential equations and discrete maps. It reports this instead of forcing a
                model out of the paper.
              </p>
            </div>
          )}

          {spec?.extractable && spec.kind === 'pde1d' && spec.pde && (
            <PdePlotArea
              spec={spec}
              result={result}
              theme={theme}
              simulating={simulating}
              status={result?.message ?? ''}
              simError={simError}
              params={params}
              initial={initial}
              tEnd={tEnd}
            />
          )}

          {spec?.extractable && spec.kind !== 'pde1d' && (
            <PlotArea
              spec={spec}
              result={result}
              theme={theme}
              simulating={simulating}
              status={result?.message ?? ''}
              simError={simError}
              params={params}
              initial={initial}
              tEnd={tEnd}
            />
          )}
        </main>
      </div>

      {spec && source && (
        <DetailsDrawer
          open={drawerOpen}
          tab={drawerTab}
          onTab={setDrawerTab}
          onClose={() => setDrawerOpen(false)}
          spec={spec}
          source={source}
          validations={result?.validations ?? []}
          curves={result?.curves ?? []}
          sanity={result?.sanity ?? []}
          refine={refineFor}
          onRefine={runRefine}
          thresholds={thresholdsFor}
          onThresholds={runThresholdChecks}
          edited={edited}
          onChange={updateSpec}
          onRevert={revertEdits}
          onExport={exportSpec}
          onToggleReviewed={toggleReviewed}
          chat={chat}
          chatPending={chatPending}
          chatError={chatError}
          onAsk={askQuestion}
          onClearChat={() => {
            setChat([])
            setChatError(null)
          }}
        />
      )}

      <input ref={pdfInput} type="file" accept="application/pdf,.pdf" hidden onChange={pick(handlePdf)} />
      <input ref={jsonInput} type="file" accept="application/json,.json" hidden onChange={pick(handleJson)} />
    </div>
  )
}
