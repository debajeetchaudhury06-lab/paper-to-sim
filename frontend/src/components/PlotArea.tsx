import { useEffect, useRef, useState } from 'react'
import type { ModelSpec, SimulateResponse, Theme } from '../types'
import PhasePlot from './PhasePlot'
import TimeSeriesPlot from './TimeSeriesPlot'

interface Props {
  spec: ModelSpec
  result: SimulateResponse | null
  theme: Theme
  simulating: boolean
  status: string
  simError: string | null
}

type Tab = 'time' | 'phase'

export default function PlotArea({ spec, result, theme, simulating, status, simError }: Props) {
  const names = spec.state_variables.map((s) => s.name)
  const hasPhase = names.length >= 2
  const [tab, setTab] = useState<Tab>('time')
  const [separate, setSeparate] = useState(false)
  const [logY, setLogY] = useState(false)
  const [px, setPx] = useState(names[0])
  const [py, setPy] = useState(names[1] ?? names[0])
  const [pz, setPz] = useState(names[2] ?? '')
  const hostRef = useRef<HTMLDivElement>(null)
  const [fullscreen, setFullscreen] = useState(false)

  // New model: reset the phase-space axes to its first three variables.
  useEffect(() => {
    setPx(names[0])
    setPy(names[1] ?? names[0])
    setPz(names[2] ?? '')
    if (!hasPhase) setTab('time')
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
            Time series
          </button>
          {hasPhase && (
            <button role="tab" className={tab === 'phase' ? 'tab active' : 'tab'} onClick={() => setTab('phase')}>
              Phase space {pz ? '3D' : ''}
            </button>
          )}
        </div>

        <div className="tab-tools">
          {tab === 'time' ? (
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

      <div className={`plot-host ${simulating ? 'stale' : ''}`}>
        {!result ? (
          <div className="plot-placeholder">
            <span className="dot pulse" /> Solving...
          </div>
        ) : tab === 'time' || !hasPhase ? (
          <TimeSeriesPlot spec={spec} result={result} theme={theme} separate={separate} logY={logY} />
        ) : (
          <PhasePlot spec={spec} result={result} theme={theme} x={px} y={py} z={pz} />
        )}
      </div>
    </div>
  )
}
