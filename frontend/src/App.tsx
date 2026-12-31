import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, askAboutModel, checkSpec, extractFromPdf, getExample, getLibraryPaper, diagnoseCheck, runThresholds, simulate, verifyCitations } from './api'
import { CitationContext, hasCitations, type CiteTarget } from './citations'
import AccessDialog from './components/AccessDialog'
import ControlRail from './components/ControlRail'
import type { CriticalValue } from './components/ParamSliders'
import DetailsDrawer from './components/DetailsDrawer'
import EmptyState from './components/EmptyState'
import ExtractProgress from './components/ExtractProgress'
import LibraryList from './components/LibraryList'
import PdePlotArea from './components/PdePlotArea'
import EigenPlotArea from './components/EigenPlotArea'
import PaperPane from './components/PaperPane'
import PlotArea from './components/PlotArea'
import RecentList from './components/RecentList'
import TopBar, { type DrawerTab } from './components/TopBar'
import { fitValues, makeBundle, MAX_FILE_BYTES, parseFile, type PaperFile, type Pin, type SavedResults, type Values } from './lib/bundle'
import { scoreOf } from './lib/score'
import { loadSession, saveSession, sha256, type Session } from './lib/sessions'
import { exportable, modelJson, normalizeSpec, slug, type RawSpec } from './lib/specFile'
import { useTheme } from './theme'
import type {
  ChatMessage,
  CitationReport,
  ModelSpec,
  SanityResult,
  SimulateResponse,
  SpecSource,
  DiagnosisState,
  ThresholdResult,
} from './types'

const DEBOUNCE_MS = 150
const AUTOSAVE_MS = 1000
/** The session open in this tab, so a refresh comes back to it. */
const CURRENT_KEY = 'specphys-current-session'

function rememberCurrent(id: string | null) {
  try {
    if (id) sessionStorage.setItem(CURRENT_KEY, id)
    else sessionStorage.removeItem(CURRENT_KEY)
  } catch {
    /* storage blocked: a refresh then starts on the home page */
  }
}

// crypto.randomUUID needs https or localhost.
const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`

function download(name: string, content: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(content, null, 2)], { type: 'application/json' }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  URL.revokeObjectURL(url)
}

const EMPTY = { parameters: [], state_variables: [], time_span: null }

function defaultsOf(spec: Pick<ModelSpec, 'parameters' | 'state_variables' | 'time_span'>) {
  return {
    params: Object.fromEntries(spec.parameters.map((p) => [p.name, p.default])),
    initial: Object.fromEntries(spec.state_variables.map((s) => [s.name, s.initial_value])),
    tEnd: spec.time_span?.t_end ?? 10,
  }
}

export default function App() {
  const [theme, toggleTheme] = useTheme()

  const [spec, setSpec] = useState<ModelSpec | null>(null)
  const [originalSpec, setOriginalSpec] = useState<ModelSpec | null>(null)
  const [source, setSource] = useState<SpecSource | null>(null)
  const [params, setParams] = useState<Record<string, number>>({})
  const [initial, setInitial] = useState<Record<string, number>>({})
  const [tEnd, setTEnd] = useState(10)
  // Networks: the time range whose per-node values are sent in full detail (null = the whole run, thinned).
  const [nodeWindow, setNodeWindow] = useState<[number, number] | null>(null)

  const [result, setResult] = useState<SimulateResponse | null>(null)
  const [simError, setSimError] = useState<string | null>(null)
  const [simulating, setSimulating] = useState(false)
  // Grid-refinement check (PDEs): runs only on request because it re-solves on a finer grid.
  const [refine, setRefine] = useState<{ key: string; running: boolean; result: SanityResult | null; error: string | null } | null>(null)

  const [extracting, setExtracting] = useState<{ fileName: string; startedAt: number } | null>(null)
  const extractCtrl = useRef<AbortController | null>(null)
  const inflight = useRef<AbortController | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [railCollapsed, setRailCollapsed] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [drawerTab, setDrawerTab] = useState<DrawerTab>('overview')

  const [chat, setChat] = useState<ChatMessage[]>([])
  const [chatPending, setChatPending] = useState(false)
  const [chatError, setChatError] = useState<string | null>(null)

  const pdfInput = useRef<HTMLInputElement>(null)
  const jsonInput = useRef<HTMLInputElement>(null)
  const attachInput = useRef<HTMLInputElement>(null)

  // The paper itself, kept in the browser only (an object URL) for the citation viewer.
  const [pdf, setPdf] = useState<{ file: File; url: string } | null>(null)
  const [citeReport, setCiteReport] = useState<CitationReport | null>(null)
  const [citeTarget, setCiteTarget] = useState<CiteTarget | null>(null)
  const [attaching, setAttaching] = useState(false)

  // Saved sessions: this browser only.
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [pins, setPins] = useState<Pin[]>([])
  const [shipped, setShipped] = useState({ pins: '[]', spec: '' }) // what a library paper comes with is not the user's work
  const [saved, setSaved] = useState<SavedResults | null>(null) // results from before, until a run replaces them
  const [paperFile, setPaperFile] = useState<PaperFile | null>(null)
  const [saveState, setSaveState] = useState<'none' | 'saved' | 'failed'>('none')
  const [resultKey, setResultKey] = useState('') // which exact run `result` belongs to
  const pending = useRef<(() => Promise<void>) | null>(null)
  const storedPdf = useRef<File | null>(null)

  /** Write a change that is still waiting for the autosave timer. */
  const flush = useCallback(() => {
    const write = pending.current
    pending.current = null
    return write?.() ?? Promise.resolve()
  }, [])

  const replacePdf = useCallback((file: File | null) => {
    setPdf((old) => {
      if (old) URL.revokeObjectURL(old.url)
      return file ? { file, url: URL.createObjectURL(file) } : null
    })
  }, [])

  const loadSpec = useCallback((
    raw: ModelSpec,
    src: SpecSource,
    paper?: { file: File; report: CitationReport | null },
    original?: ModelSpec | null,
    /** Everything else a saved session or a shared file brings along. */
    more?: Partial<Pick<Session, 'id' | 'pins' | 'chat' | 'results' | 'paper'>> & { values?: Values | null },
  ) => {
    void flush()
    inflight.current?.abort()
    const s = normalizeSpec(raw as RawSpec)
    const d = defaultsOf(s)
    setSpec(s)
    setOriginalSpec(original ?? s)
    setSource(src)
    replacePdf(paper?.file ?? null)
    setCiteReport(paper?.report ?? null)
    setCiteTarget(null)
    setParams(more?.values?.params ?? d.params)
    setInitial(more?.values?.initial ?? d.initial)
    setTEnd(more?.values?.tEnd ?? d.tEnd)
    setNodeWindow(null)
    setResult(null)
    setSessionId(more?.id ?? newId())
    setPins(more?.pins ?? [])
    setShipped({ pins: '[]', spec: '' })
    setSaved(more?.results ?? null)
    setPaperFile(more?.paper ?? null)
    setSaveState('none')
    storedPdf.current = more?.id ? (paper?.file ?? null) : null
    setSimError(null)
    setLoadError(null)
    setChat(more?.chat ?? []) // a conversation belongs to one model
    setChatError(null)
    // A refused paper has nothing to plot: open the explanation straight away.
    if (!s.extractable) {
      setDrawerTab('overview')
      setDrawerOpen(true)
    }
  }, [replacePdf, flush])

  // ---------- loading ----------

  const handlePdf = async (file: File) => {
    const ctrl = new AbortController()
    extractCtrl.current = ctrl
    setExtracting({ fileName: file.name, startedAt: Date.now() })
    setLoadError(null)
    try {
      const res = await extractFromPdf(file, ctrl.signal)
      loadSpec(res.spec, { kind: 'pdf', fileName: file.name, meta: res }, { file, report: res.citations ?? null })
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
      if (file.size > MAX_FILE_BYTES) throw new Error(`the file is larger than ${MAX_FILE_BYTES / 1024 / 1024} MB.`)
      const f = parseFile(await file.text())
      const { spec: s, original } = await checkSpec(f.spec, f.original)
      loadSpec(s, { kind: 'json', fileName: file.name, paper: f.paper?.fileName, model: f.model }, undefined, original && normalizeSpec(original as RawSpec), {
        values: f.values && fitValues(s, f.values),
        pins: f.pins,
        results: f.results,
        paper: f.paper,
      })
    } catch (err) {
      setLoadError(`Could not read ${file.name}: ${err instanceof Error ? err.message : String(err)}`)
    }
  }

  const openSession = useCallback(async (id: string) => {
    setLoadError(null)
    try {
      const found = await loadSession(id)
      if (!found) {
        rememberCurrent(null)
        return
      }
      const { session: s, pdf: file } = found
      loadSpec(s.spec, s.source, file ? { file, report: s.citeReport } : undefined, s.original, s)
    } catch (err) {
      setLoadError(`Could not open the saved session: ${err instanceof Error ? err.message : String(err)}`)
    }
  }, [loadSpec])

  // A refresh comes back to what was open in this tab.
  useEffect(() => {
    let id: string | null = null
    try {
      id = sessionStorage.getItem(CURRENT_KEY)
    } catch {
      /* storage blocked */
    }
    if (id) void openSession(id)
  }, [openSession])

  const goHome = async () => {
    await flush().catch(() => {})
    inflight.current?.abort()
    rememberCurrent(null)
    setSpec(null)
    setOriginalSpec(null)
    setSource(null)
    setResult(null)
    setSimError(null)
    setLoadError(null)
    setSessionId(null)
    setCiteTarget(null)
    setDrawerOpen(false)
    replacePdf(null)
  }

  /** Attach the paper to a spec loaded from JSON: check its citations and enable the viewer. */
  const handleAttach = async (file: File) => {
    if (!spec) return
    setLoadError(null)
    const hash = await sha256(file)
    const other = paperFile?.sha256 && hash && paperFile.sha256 !== hash
    if (!hasCitations(spec)) {
      replacePdf(file)
      setCiteReport(null)
      return
    }
    setAttaching(true)
    try {
      const res = await verifyCitations(file, spec)
      const checked = normalizeSpec(res.spec as RawSpec)
      // Keep the original in step, so attaching does not count as an edit.
      const orig =
        originalSpec && modelJson(originalSpec) !== modelJson(spec)
          ? normalizeSpec((await verifyCitations(file, originalSpec)).spec as RawSpec)
          : checked
      // Keep ticks made while the check ran; everything else in the reply is the spec we sent.
      setSpec((cur) =>
        cur
          ? { ...checked, assumptions: checked.assumptions.map((x, i) => ({ ...x, reviewed: cur.assumptions[i]?.reviewed ?? x.reviewed })) }
          : cur,
      )
      setOriginalSpec(orig)
      replacePdf(file)
      setCiteReport(res.citations)
      setCiteTarget(null)
      if (other) setLoadError(`${file.name} is not the same file this model was read from (${paperFile.fileName}). It may be another version, so some quotes may not be found.`)
    } catch (err) {
      setLoadError(`Could not check citations against ${file.name}: ${err instanceof Error ? err.message : String(err)}`)
    } finally {
      setAttaching(false)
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

  const handleLibrary = async (id: string) => {
    setLoadError(null)
    try {
      const p = await getLibraryPaper(id)
      loadSpec(
        p.spec,
        { kind: 'library', fileName: id, url: p.url, checkedBy: p.checked_by, checkedOn: p.checked_on, note: p.note, model: p.model },
        undefined,
        p.original && normalizeSpec(p.original as RawSpec),
        { pins: p.pins, paper: { fileName: 'the PDF in the library', sha256: p.paper_sha256 } },
      )
      setShipped({ pins: JSON.stringify(p.pins), spec: modelJson(normalizeSpec(p.spec as RawSpec)) })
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

  // Ticking an assumption as reviewed changes the spec object but not the model,
  // so key the effect on the model content only.
  // For a Hamiltonian model the equations are derived from H by the backend, so they are not
  // an input: leaving them out means syncing the derived ones back does not trigger a new run.
  // Citations are left out too, except whether each check's source was found: that decides what counts.
  const simKey = spec
    ? modelJson({ ...spec, sourceChecks: spec.validation_targets.map((t) => t.citation?.check ?? !!t.citation), assumptions: [], equations: spec.kind === 'hamiltonian' ? [] : spec.equations })
    : ''

  const runKey = `${simKey}|${JSON.stringify(params)}|${JSON.stringify(initial)}|${tEnd}`

  // A shorter run can end before the chosen range: then show the whole run again.
  const activeWindow = nodeWindow && nodeWindow[1] <= tEnd ? nodeWindow : null

  useEffect(() => {
    if (!spec || !spec.extractable) return

    const timer = setTimeout(async () => {
      inflight.current?.abort()
      const ctrl = new AbortController()
      inflight.current = ctrl
      setSimulating(true)
      try {
        const body = { spec: { ...spec, paper: null }, params, initial, t_end: tEnd, node_window: activeWindow }
        const res = await simulate(body, ctrl.signal)
        if (!ctrl.signal.aborted) {
          setResult(res)
          setResultKey(runKey)
          setSaved(null)
          setSimError(null)
          // Show the equations the backend derived from H (they change when H is edited).
          if (spec.kind === 'hamiltonian' && JSON.stringify(res.derived_equations) !== JSON.stringify(spec.equations)) {
            setSpec((cur) => (cur && cur.kind === 'hamiltonian' ? { ...cur, equations: res.derived_equations } : cur))
          }
          // The test for chaos solves twice more, so it follows the plot once the sliders have been still for a moment.
          if (res.chaos_possible) {
            setSimulating(false)
            await new Promise((r) => setTimeout(r, 500))
            if (ctrl.signal.aborted) return
            const full = await simulate({ ...body, chaos_check: true }, ctrl.signal).catch(() => null)
            if (full?.chaos && !ctrl.signal.aborted) setResult(full)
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
  }, [simKey, params, initial, tEnd, activeWindow])

  // The refinement result belongs to one exact run: any change to the model or values invalidates it.
  const refineFor = refine && refine.key === runKey ? refine : null

  // Threshold checks (each a sweep plus bisection): on request, tied to the exact run like refinement.
  const [thresholds, setThresholds] = useState<{
    basis: string[] // per check: everything its result depends on
    running: boolean
    results: ThresholdResult[] | null
    error: string | null
  } | null>(null)

  // A computed threshold in one parameter does not depend on that parameter's own slider (the search
  // sets it) or on the run length (each check has its own), so moving those keeps the result.
  // Anything else invalidates it.
  const thresholdBasis = (parameter: string) =>
    `${simKey}|${JSON.stringify({ ...params, [parameter]: null })}|${JSON.stringify(initial)}`
  const thresholdsFor =
    thresholds &&
    spec &&
    // Without the length test, a model with no thresholds would accept the previous model's results.
    thresholds.basis.length === spec.threshold_checks.length &&
    spec.threshold_checks.every((tc, i) => thresholds.basis[i] === thresholdBasis(tc.parameter))
      ? thresholds
      : null
  // Critical values to mark on the sliders.
  const critical: CriticalValue[] = (spec?.threshold_checks ?? []).map((tc, i) => {
    const r = thresholdsFor?.results?.[i]
    return {
      parameter: tc.parameter,
      quantity: tc.quantity,
      paper: tc.expected_value,
      computed: r?.found ? r.value : null,
      uncertainty: r?.uncertainty ?? null,
    }
  })

  const runThresholdChecks = async () => {
    if (!spec) return
    const basis = spec.threshold_checks.map((tc) => thresholdBasis(tc.parameter))
    setThresholds({ basis, running: true, results: null, error: null })
    try {
      const results = await runThresholds(spec, params, initial)
      setThresholds({ basis, running: false, results, error: null })
    } catch (err) {
      setThresholds({ basis, running: false, results: null, error: err instanceof Error ? err.message : String(err) })
    }
  }

  // Why did a check fail? One entry per check, tied to the exact run.
  const [diagnoses, setDiagnoses] = useState<{ key: string; byCheck: Record<number, DiagnosisState> } | null>(null)
  const diagnosesFor = diagnoses && diagnoses.key === runKey ? diagnoses.byCheck : {}

  const runDiagnosis = async (check: number) => {
    if (!spec) return
    const key = runKey
    const put = (state: DiagnosisState, start = false) =>
      setDiagnoses((d) =>
        d?.key === key ? { key, byCheck: { ...d.byCheck, [check]: state } } : start ? { key, byCheck: { [check]: state } } : d,
      )
    put({ running: true, result: null, error: null }, true)
    try {
      put({ running: false, result: await diagnoseCheck(spec, check, params, initial, tEnd), error: null })
    } catch (err) {
      put({ running: false, result: null, error: err instanceof Error ? err.message : String(err) })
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

  // ---------- saving ----------

  const values: Values = { params, initial, tEnd }

  /** Results of exactly these values, or the ones saved before if nothing has run yet. */
  const resultsNow = (): SavedResults | null => {
    if (!result) return saved
    if (resultKey !== runKey) return null
    const s = scoreOf(result.validations, result.curves.filter((c) => c.is_check), thresholdsFor?.results ?? [])
    return {
      passed: s.passed,
      total: s.total,
      checks: result.validations.map((v) => ({
        quantity: v.quantity,
        units: v.units,
        expected: v.expected,
        computed: v.computed,
        passed: v.counted ? v.passed : null,
      })),
    }
  }

  const saveFile = async () => {
    if (!spec) return
    const paperNow = pdf ? { fileName: pdf.file.name, sha256: await sha256(pdf.file) } : paperFile
    download(
      `${slug(spec.title)}.specphys.json`,
      makeBundle({ spec, original: edited ? originalSpec : null, source, values, pins, results: resultsNow(), paper: paperNow }),
    )
  }

  const exportSpec = () => {
    if (!spec) return
    const current: ModelSpec = {
      ...spec,
      parameters: spec.parameters.map((p) => ({ ...p, default: params[p.name] ?? p.default })),
      state_variables: spec.state_variables.map((s) => ({ ...s, initial_value: initial[s.name] ?? s.initial_value })),
      time_span: spec.time_span ? { ...spec.time_span, t_end: tEnd } : null,
    }
    download(`${slug(spec.title)}.spec.json`, exportable(current, originalSpec))
  }

  const revertEdits = () => {
    if (!originalSpec) return
    const d = defaultsOf(originalSpec)
    setSpec(originalSpec)
    setParams(d.params)
    setInitial(d.initial)
    setTEnd(d.tEnd)
  }

  // The paper's values: the spec as first loaded, so editing a default does not move the goalposts.
  const paper = defaultsOf(originalSpec ?? spec ?? EMPTY)
  const resetValues = () => {
    if (!spec) return
    const d = defaultsOf(spec)
    // Anything the edited model added has no paper value; it keeps its own default.
    setParams({ ...d.params, ...paper.params })
    setInitial({ ...d.initial, ...paper.initial })
    setTEnd(paper.tEnd)
  }

  // Reviewed ticks and citation check results alone do not count as editing the model.
  const strip = (s: ModelSpec | null) =>
    s &&
    JSON.stringify({ ...s, assumptions: s.assumptions.map((a) => ({ ...a, reviewed: false })) }, (k, v) =>
      k === 'check' ? undefined : v,
    )
  const edited = spec !== null && strip(spec) !== strip(originalSpec)

  const loaded = defaultsOf(source?.kind === 'library' ? (spec ?? EMPTY) : (originalSpec ?? spec ?? EMPTY))
  // An untouched demo is one click away anyway, so it does not fill the list.
  const worthSaving =
    spec !== null && source !== null && sessionId !== null &&
    ((source.kind !== 'example' && source.kind !== 'library') ||
      (source.kind === 'example' ? edited : modelJson(spec) !== shipped.spec) || JSON.stringify(pins) !== shipped.pins || chat.length > 0 || pdf !== null ||
      JSON.stringify([params, initial, tEnd]) !== JSON.stringify([loaded.params, loaded.initial, loaded.tEnd]))

  useEffect(() => {
    if (!worthSaving || !spec || !source || !sessionId) return
    const id = sessionId
    const session: Session = {
      id, title: spec.title, savedAt: Date.now(), spec, original: originalSpec, source, citeReport,
      values: { params, initial, tEnd }, pins, chat, results: resultsNow(), paper: paperFile,
    }
    const file = pdf?.file ?? null
    pending.current = async () => {
      const isNew = file !== null && storedPdf.current !== file
      await saveSession(session, isNew ? file : null)
      storedPdf.current = file
      rememberCurrent(id)
    }
    // The first save follows at once: an extraction costs credits and must not be lost to a quick refresh.
    const timer = setTimeout(
      () => flush().then(() => setSaveState('saved'), () => setSaveState('failed')),
      saveState === 'none' ? 0 : AUTOSAVE_MS,
    )
    return () => clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worthSaving, sessionId, spec, originalSpec, source, citeReport, params, initial, tEnd, pins, chat, resultKey, result, pdf, paperFile])

  useEffect(() => {
    const onHide = () => {
      if (document.visibilityState === 'hidden') void flush().catch(() => {})
    }
    document.addEventListener('visibilitychange', onHide)
    return () => document.removeEventListener('visibilitychange', onHide)
  }, [flush])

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

  const citeCtx = {
    enabled: spec !== null && hasCitations(spec),
    hasPdf: pdf !== null,
    original: originalSpec,
    open: (t: CiteTarget) => setCiteTarget(t),
    active: citeTarget,
  }

  // ---------- render ----------

  return (
    <CitationContext.Provider value={citeCtx}>
    <div className="app">
      <AccessDialog />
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
        onSaveFile={saveFile}
        onHome={goHome}
        saveState={worthSaving ? saveState : 'none'}
        saved={result ? null : saved}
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

      <div className={`workspace${spec && drawerOpen ? ' with-drawer' : ''}`}>
        {spec?.extractable && (
          <ControlRail
            spec={spec}
            collapsed={railCollapsed}
            onToggle={() => setRailCollapsed((c) => !c)}
            params={params}
            initial={initial}
            tEnd={tEnd}
            paper={paper}
            critical={critical}
            onParam={(n, v) => setParams((p) => ({ ...p, [n]: v }))}
            onInitial={(n, v) => setInitial((p) => ({ ...p, [n]: v }))}
            onTEnd={setTEnd}
            onReset={resetValues}
            pins={{
              pins,
              current: values,
              fit: (p) => fitValues(spec, p),
              onApply: (p) => {
                const v = fitValues(spec, p)
                setParams(v.params)
                setInitial(v.initial)
                setTEnd(v.tEnd)
              },
              onAdd: (name) => setPins((ps) => [...ps.filter((p) => p.name !== name), { name, ...values }]),
              onRemove: (name) => setPins((ps) => ps.filter((p) => p.name !== name)),
            }}
          />
        )}

        <main className="stage">
          {!spec && !extracting && (
            <EmptyState onExample={handleExample} onUpload={() => pdfInput.current?.click()} recent={<><RecentList onOpen={openSession} /><LibraryList onOpen={handleLibrary} /></>} />
          )}

          {spec && !spec.extractable && (
            <div className="empty refusal">
              <h1>Nothing to simulate</h1>
              <p>{spec.not_extractable_reason}</p>
              <p className="muted small">
                The app simulates ordinary, delay and stochastic differential equations, Hamiltonian systems, 1D partial differential equations, discrete maps and 1D eigenvalue problems. It reports this instead of forcing a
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

          {spec?.extractable && spec.kind === 'eigen' && spec.eigen && (
            <EigenPlotArea
              key={spec.title}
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

          {spec?.extractable && spec.kind !== 'pde1d' && spec.kind !== 'eigen' && (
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
              nodeWindow={activeWindow}
              onNodeWindow={setNodeWindow}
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
          saved={result ? null : saved}
          curves={result?.curves ?? []}
          sanity={result?.sanity ?? []}
          chaos={result?.chaos ?? null}
          refine={refineFor}
          onRefine={runRefine}
          diagnoses={diagnosesFor}
          onDiagnose={runDiagnosis}
          thresholds={thresholdsFor}
          onThresholds={runThresholdChecks}
          edited={edited}
          original={originalSpec}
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
          citeReport={citeReport}
          units={result?.units ?? null}
          params={params}
          pdfName={pdf?.file.name ?? null}
          attaching={attaching}
          onAttach={() => attachInput.current?.click()}
        />
      )}

      {spec && citeTarget && (
        <PaperPane
          url={pdf?.url ?? null}
          fileName={pdf?.file.name ?? null}
          target={citeTarget}
          drawerOpen={drawerOpen}
          onClose={() => setCiteTarget(null)}
          onAttach={() => attachInput.current?.click()}
        />
      )}

      <input ref={pdfInput} type="file" accept="application/pdf,.pdf" hidden onChange={pick(handlePdf)} />
      <input ref={jsonInput} type="file" accept="application/json,.json" hidden onChange={pick(handleJson)} />
      <input ref={attachInput} type="file" accept="application/pdf,.pdf" hidden onChange={pick(handleAttach)} />
    </div>
    </CitationContext.Provider>
  )
}
