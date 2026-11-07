import { useEffect } from 'react'
import type { ModelSpec, SpecSource, ValidationResult } from '../types'
import AssumptionsPanel from './AssumptionsPanel'
import ModelSummary from './ModelSummary'
import SpecEditor from './SpecEditor'
import type { DrawerTab } from './TopBar'
import ValidationRow from './ValidationRow'

interface Props {
  open: boolean
  tab: DrawerTab
  onTab: (t: DrawerTab) => void
  onClose: () => void
  spec: ModelSpec
  source: SpecSource
  validations: ValidationResult[]
  edited: boolean
  onChange: (s: ModelSpec) => void
  onRevert: () => void
  onExport: () => void
  onToggleReviewed: (i: number) => void
}

/** Right-hand drawer. It slides over the plots instead of shrinking them. */
export default function DetailsDrawer(props: Props) {
  const { open, tab, spec } = props

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && props.onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, props])

  const reviewed = spec.assumptions.filter((a) => a.reviewed).length
  const tabs: { id: DrawerTab; label: string; show: boolean }[] = [
    { id: 'overview', label: 'Overview', show: true },
    { id: 'checks', label: `Checks (${spec.validation_targets.length})`, show: spec.extractable },
    { id: 'assumptions', label: `Assumptions ${reviewed}/${spec.assumptions.length}`, show: spec.assumptions.length > 0 },
    { id: 'edit', label: 'Edit', show: spec.extractable },
  ]

  return (
    <>
      <div className={`scrim ${open ? 'show' : ''}`} onClick={props.onClose} />
      <aside className={`drawer ${open ? 'open' : ''}`} aria-hidden={!open}>
        <div className="drawer-tabs">
          {tabs
            .filter((t) => t.show)
            .map((t) => (
              <button key={t.id} className={tab === t.id ? 'tab active' : 'tab'} onClick={() => props.onTab(t.id)}>
                {t.label}
              </button>
            ))}
          <button className="icon-btn drawer-close" onClick={props.onClose} title="Close (Esc)">
            ✕
          </button>
        </div>

        <div className="drawer-body">
          {tab === 'overview' && <ModelSummary spec={spec} source={props.source} />}

          {tab === 'checks' && (
            <div className="drawer-section">
              {props.validations.length === 0 ? (
                <p className="muted">
                  No value from the paper to compare against. Add one in the Edit tab.
                </p>
              ) : (
                <>
                  <p className="muted small">
                    Each check measures a quantity on the current simulation and compares it with a number printed in
                    the paper. Checks that test different things (when a peak happens and how high it is) are much
                    stronger evidence together than any one alone.
                  </p>
                  {props.validations.map((r, i) => (
                    <ValidationRow key={i} result={r} />
                  ))}
                </>
              )}
            </div>
          )}

          {tab === 'assumptions' && <AssumptionsPanel spec={spec} onToggleReviewed={props.onToggleReviewed} />}

          {tab === 'edit' && (
            <SpecEditor
              key={spec.title}
              spec={spec}
              edited={props.edited}
              onChange={props.onChange}
              onRevert={props.onRevert}
              onExport={props.onExport}
            />
          )}
        </div>
      </aside>
    </>
  )
}
