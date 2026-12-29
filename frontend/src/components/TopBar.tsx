import { useEffect, useState } from 'react'
import { listExamples } from '../api'
import type { CurveComparison, ExampleInfo, ModelSpec, SanityResult, Theme, ThresholdResult, ValidationResult } from '../types'
import ValidationChip from './ValidationChip'

interface Props {
  spec: ModelSpec | null
  validations: ValidationResult[]
  curves: CurveComparison[]
  sanity: SanityResult[]
  thresholds: ThresholdResult[] | null
  busy: boolean
  theme: Theme
  edited: boolean
  onUploadClick: () => void
  onOpenClick: () => void
  onExample: (id: string) => void
  onToggleTheme: () => void
  onOpenDetails: (tab?: DrawerTab) => void
}

export type DrawerTab = 'overview' | 'paper' | 'checks' | 'assumptions' | 'edit' | 'ask'

// Show the classic ones first in the dropdown.
const ORDER = ['lorenz1963', 'sir_prodanov', 'kermack1927', 'van_der_pol', 'heat_equation', 'wave_string', 'fisher_kpp', 'logistic_map', 'henon_map', 'pendulum_hamiltonian', 'henon_heiles', 'bouncing_ball', 'integrate_and_fire', 'hutchinson', 'mackey_glass', 'langevin_ou', 'brownian_trap', 'quantum_oscillator', 'hydrogen', 'cantilever', 'euler_buckling', 'pendulum']
const rank = (id: string) => (ORDER.indexOf(id) === -1 ? ORDER.length : ORDER.indexOf(id))

export default function TopBar(props: Props) {
  const { spec, validations, busy, theme, edited } = props
  const [examples, setExamples] = useState<ExampleInfo[]>([])

  useEffect(() => {
    listExamples()
      .then((xs) => setExamples([...xs].sort((a, b) => rank(a.id) - rank(b.id))))
      .catch(() => setExamples([]))
  }, [])

  return (
    <header className="topbar">
      <div className="brand">
        <svg viewBox="0 0 32 32" width="22" height="22" aria-hidden>
          <path d="M2 22 Q8 4 14 16 T26 10" fill="none" stroke="currentColor" strokeWidth="3" />
        </svg>
        <span>SpecPhys</span>
      </div>

      <div className="model-title" title={spec?.title}>
        {spec ? (
          <>
            <span className="title-text">{spec.title}</span>
            <span className={`badge badge-${spec.confidence.level}`}>{spec.confidence.level}</span>
            {edited && <span className="badge badge-edited">edited</span>}
          </>
        ) : (
          <span className="muted">No model loaded</span>
        )}
      </div>

      {spec?.extractable && (
        <ValidationChip
          results={validations}
          tables={props.curves.filter((c) => c.is_check)}
          sanity={props.sanity}
          thresholds={props.thresholds}
          hasTargets={
            spec.validation_targets.length > 0 ||
            spec.reference_curves.some((c) => c.kind === 'table') ||
            (props.thresholds?.length ?? 0) > 0
          }
          onOpenDetails={() => props.onOpenDetails('checks')}
        />
      )}

      <div className="top-actions">
        <button className="primary" disabled={busy} onClick={props.onUploadClick}>
          Upload paper
        </button>
        <button disabled={busy} onClick={props.onOpenClick} title="Load a saved .spec.json">
          Open spec
        </button>
        {examples.length > 0 && (
          <select
            className="demo-select"
            disabled={busy}
            value=""
            onChange={(e) => e.target.value && props.onExample(e.target.value)}
            title="Saved demo models"
          >
            <option value="">Demos</option>
            {examples.map((x) => (
              <option key={x.id} value={x.id}>
                {x.title}
                {x.extractable ? '' : ' (no model to simulate)'}
              </option>
            ))}
          </select>
        )}
        {spec && (
          <button onClick={() => props.onOpenDetails()} title="Equations, assumptions, editing">
            Details
          </button>
        )}
        <button className="icon-btn" onClick={props.onToggleTheme} title="Toggle light/dark">
          {theme === 'dark' ? '☀' : '☾'}
        </button>
      </div>
    </header>
  )
}
