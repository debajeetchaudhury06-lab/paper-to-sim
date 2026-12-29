import { useEffect, useRef, useState } from 'react'
import type { ModelSpec, SimulateResponse, Theme } from '../types'
import { isPhase, networkTabs } from '../lib/network'
import { plotSeries } from '../lib/series'
import AnalysisPanel from './AnalysisPanel'
import CobwebPlot from './CobwebPlot'
import { EnergyPlot, PoincarePlot } from './HamiltonianPlots'
import { DetailBar, NodeHeatmap, NodeProfile, PhaseCircle } from './NetworkPlots'
import PaperOverlay from './PaperOverlay'
import PhasePlot from './PhasePlot'
import SweepPanel from './SweepPanel'
import TimeSeriesPlot from './TimeSeriesPlot'

interface Props {
  spec: ModelSpec
  result: SimulateResponse | null
  theme: Theme
  simulating: boolean
  status: string
  simError: string | null
  params: Record<string, number>
  initial: Record<string, number>
  tEnd: number
  nodeWindow: [number, number] | null
  onNodeWindow: (w: [number, number] | null) => void
}

type Tab = 'time' | 'phase' | 'cobweb' | 'poincare' | 'energy' | 'analysis' | 'paper' | 'sweep' | 'nodes' | 'circle' | 'shape'

export default function PlotArea({ spec, result, theme, simulating, status, simError, params, initial, tEnd, nodeWindow, onNodeWindow }: Props) {
  const names = plotSeries(spec).map((s) => s.name)
  const isNet = spec.kind === 'network'
  const hasPhase = names.length >= 2 && !isNet
  const net = isNet ? (result?.network ?? null) : null
  const nodeTabs = networkTabs(spec)
  const nodeFields = spec.network?.fields ?? []
  const nodeParams = (spec.network?.node_parameters ?? []).map((p) => p.name)
  const [nodeField, setNodeField] = useState('')
  const [sortBy, setSortBy] = useState('')
  const [colorBy, setColorBy] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('time')
  const [separate, setSeparate] = useState(false)
  const [logY, setLogY] = useState(false)
  const [px, setPx] = useState(names[0])
  const [py, setPy] = useState(names[1] ?? names[0])
  const [pz, setPz] = useState(names[2] ?? '')
  const hostRef = useRef<HTMLDivElement>(null)
  const fpCount = result?.analysis?.fixed_points.length ?? 0
  const hasCurves = spec.reference_curves.length > 0
  const [fullscreen, setFullscreen] = useState(false)
  const isMap = spec.kind === 'map'
  const hasCobweb = isMap && !!result?.cobweb
  const isHam = spec.kind === 'hamiltonian'
  const hasPoincare = isHam && !!result?.poincare
  const hasEnergy = isHam && (result?.energy.length ?? 0) > 0
  const [cobPart, setCobPart] = useState<'first' | 'last'>('first')
  const [cobSteps, setCobSteps] = useState(50)
  // The sweep panel stays mounted once opened, so switching tabs does not throw away a finished sweep.
  const [sweepOpened, setSweepOpened] = useState(false)
  useEffect(() => {
    if (tab === 'sweep') setSweepOpened(true)
  }, [tab])

  // New model: reset the phase-space axes to its first three variables.
  useEffect(() => {
    setNodeField('')
    setSortBy('')
    setColorBy(null)
    setPx(names[0])
    setPy(names[1] ?? names[0])
    setPz(names[2] ?? '')
    setTab((t) => ((t === 'phase' && !hasPhase) || (t === 'analysis' && isNet) || t === 'nodes' || t === 'circle' || t === 'shape' || t === 'paper' || t === 'cobweb' || t === 'poincare' || t === 'energy' ? 'time' : t))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [spec.title])

  useEffect(() => {
    const onChange = () => setFullscreen(document.fullscreenElement === hostRef.current)
    document.addEventListener('fullscreenchange', onChange)
    return () => document.removeEventListener('fullscreenchange', onChange)
  }, [])

  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen()
    else hostRef.current?.requestFullscreen?.()
  }

  const isNodeTab = tab === 'nodes' || tab === 'circle' || tab === 'shape'
  // The circle shows phases only, the shape everything else; the heatmap takes any field.
  const choices = nodeFields.filter((f) => tab === 'nodes' || isPhase(f.units) === (tab === 'circle')).map((f) => f.name)
  const shown = choices.includes(nodeField) ? nodeField : (choices[0] ?? '')
  const dotColor = colorBy ?? nodeParams[0] ?? ''
  const list = (label: string, value: string, set: (v: string) => void, options: string[], none?: string) => (
    <label>
      {label}{' '}
      <select value={value} onChange={(e) => set(e.target.value)}>
        {none !== undefined && <option value="">{none}</option>}
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    </label>
  )

  const pick = (value: string, set: (v: string) => void, allowNone = false) => (
    <select value={value} onChange={(e) => set(e.target.value)}>
      {allowNone && <option value="">2D</option>}
      {names.map((n) => (
        <option key={n} value={n}>
          {n}
        </option>
      ))}
    </select>
  )

  return (
    <div className="stage-inner" ref={hostRef}>
      <div className="tabbar">
        <div className="tabs" role="tablist">
          <button role="tab" className={tab === 'time' ? 'tab active' : 'tab'} onClick={() => setTab('time')}>
            {isMap ? 'Iterates' : isNet ? 'Observables' : 'Time series'}
          </button>
          {isNet && (
            <button role="tab" className={tab === 'nodes' ? 'tab active' : 'tab'} onClick={() => setTab('nodes')}>
              Nodes
            </button>
          )}
          {isNet && nodeTabs.phase && (
            <button role="tab" className={tab === 'circle' ? 'tab active' : 'tab'} onClick={() => setTab('circle')}>
              Phase circle ▶
            </button>
          )}
          {isNet && nodeTabs.profile && (
            <button role="tab" className={tab === 'shape' ? 'tab active' : 'tab'} onClick={() => setTab('shape')}>
              Profile ▶
            </button>
          )}
          {hasCobweb && (
            <button role="tab" className={tab === 'cobweb' ? 'tab active' : 'tab'} onClick={() => setTab('cobweb')}>
              Cobweb
            </button>
          )}
          {hasPhase && (
            <button role="tab" className={tab === 'phase' ? 'tab active' : 'tab'} onClick={() => setTab('phase')}>
              {isMap ? 'Attractor' : 'Phase space'} {pz ? '3D' : ''}
            </button>
          )}
          {hasPoincare && (
            <button role="tab" className={tab === 'poincare' ? 'tab active' : 'tab'} onClick={() => setTab('poincare')}>
              Poincaré
            </button>
          )}
          {hasEnergy && (
            <button role="tab" className={tab === 'energy' ? 'tab active' : 'tab'} onClick={() => setTab('energy')}>
              Energy
            </button>
          )}
          {hasCurves && (
            <button role="tab" className={tab === 'paper' ? 'tab active' : 'tab'} onClick={() => setTab('paper')}>
              vs Paper
            </button>
          )}
          {!isNet && (
            <button role="tab" className={tab === 'analysis' ? 'tab active' : 'tab'} onClick={() => setTab('analysis')}>
              Stability
              {fpCount > 0 && <span className="tab-count">{fpCount}</span>}
            </button>
          )}
          {spec.parameters.length > 0 && (
            <button role="tab" className={tab === 'sweep' ? 'tab active' : 'tab'} onClick={() => setTab('sweep')}>
              Sweep
            </button>
          )}
        </div>

        <div className="tab-tools">
          {tab === 'analysis' || tab === 'paper' || tab === 'poincare' || tab === 'energy' || tab === 'sweep' ? null : isNodeTab ? (
            <>
              {choices.length > 1 && list('field', shown, setNodeField, choices)}
              {tab === 'nodes' && nodeParams.length > 0 && list('sort by', sortBy, setSortBy, nodeParams, 'node number')}
              {tab === 'circle' && nodeParams.length > 0 && list('color by', dotColor, setColorBy, nodeParams, 'none')}
            </>
          ) : tab === 'cobweb' ? (
            <>
              <label>
                <select value={cobPart} onChange={(e) => setCobPart(e.target.value as 'first' | 'last')}>
                  <option value="first">first</option>
                  <option value="last">last</option>
                </select>
              </label>
              <label>
                <select value={cobSteps} onChange={(e) => setCobSteps(Number(e.target.value))}>
                  {[10, 50, 200, 1000].map((k) => (
                    <option key={k} value={k}>
                      {k} steps
                    </option>
                  ))}
                </select>
              </label>
            </>
          ) : tab === 'time' ? (
            <>
              <label>
                <input type="checkbox" checked={separate} onChange={(e) => setSeparate(e.target.checked)} /> split
              </label>
              <label>
                <input type="checkbox" checked={logY} onChange={(e) => setLogY(e.target.checked)} /> log y
              </label>
            </>
          ) : (
            <>
              <label>x {pick(px, setPx)}</label>
              <label>y {pick(py, setPy)}</label>
              {names.length >= 3 && <label>z {pick(pz, setPz, true)}</label>}
            </>
          )}
          <span className={`run-status ${simError ? 'bad' : ''}`} title={status}>
            {simulating ? <span className="dot pulse" /> : simError ? '⚠ last change failed' : status}
          </span>
          <button className="icon-btn" onClick={toggleFullscreen} title={fullscreen ? 'Exit fullscreen' : 'Fullscreen'}>
            {fullscreen ? '⤡' : '⤢'}
          </button>
        </div>
      </div>

      {simError && <pre className="sim-error">{simError}</pre>}
      {net && isNodeTab && (
        <DetailBar
          net={net}
          window={nodeWindow}
          onWindow={onNodeWindow}
          tStart={spec.time_span?.t_start ?? 0}
          tEnd={tEnd}
          label={spec.independent_var}
          busy={simulating}
        />
      )}

      {sweepOpened && (
        <div className="plot-host" style={{ display: tab === 'sweep' ? undefined : 'none' }}>
          <SweepPanel key={`${spec.title}-${spec.kind}`} spec={spec} theme={theme} params={params} initial={initial} tEnd={tEnd} />
        </div>
      )}
      <div className={`plot-host ${simulating ? 'stale' : ''}`} style={{ display: tab === 'sweep' ? 'none' : undefined }}>
        {!result ? (
          <div className="plot-placeholder">
            <span className="dot pulse" /> Solving...
          </div>
        ) : net && tab === 'nodes' ? (
          <NodeHeatmap spec={spec} net={net} theme={theme} field={shown} sortBy={sortBy} />
        ) : net && tab === 'circle' && shown ? (
          <PhaseCircle spec={spec} net={net} theme={theme} field={shown} colorBy={dotColor} />
        ) : net && tab === 'shape' && shown ? (
          <NodeProfile spec={spec} net={net} theme={theme} field={shown} />
        ) : tab === 'paper' && hasCurves ? (
          <PaperOverlay spec={spec} result={result} theme={theme} />
        ) : tab === 'poincare' && hasPoincare ? (
          <PoincarePlot spec={spec} result={result} theme={theme} />
        ) : tab === 'energy' && hasEnergy ? (
          <EnergyPlot spec={spec} result={result} theme={theme} />
        ) : tab === 'cobweb' && hasCobweb ? (
          <CobwebPlot spec={spec} result={result} theme={theme} part={cobPart} steps={cobSteps} analysis={result.analysis} />
        ) : tab === 'analysis' ? (
          <AnalysisPanel spec={spec} analysis={result.analysis} />
        ) : tab === 'time' || !hasPhase ? (
          <TimeSeriesPlot spec={spec} result={result} theme={theme} separate={separate} logY={logY} />
        ) : (
          <PhasePlot spec={spec} result={result} theme={theme} x={px} y={py} z={pz} analysis={result.analysis} />
        )}
      </div>
    </div>
  )
}
