import type { SavedResults } from '../lib/bundle'
import ChaosCard from './ChaosCard'
import SavedChecks from './SavedChecks'
import { useEffect } from 'react'
import { useCitations } from '../citations'
import { fmt } from '../format'
import type {
  ChatMessage,
  CitationReport,
  ChaosInfo,
  CurveComparison,
  DiagnosisState,
  ModelSpec,
  SanityResult,
  SpecSource,
  ThresholdResult,
  UnitReport,
  ValidationResult,
} from '../types'
import AskPanel from './AskPanel'
import AssumptionsPanel from './AssumptionsPanel'
import { CurveRow, SanityRow, TableRow, ThresholdRow } from './CheckRows'
import ModelSummary from './ModelSummary'
import UnitsPanel from './UnitsPanel'
import PaperTab from './PaperTab'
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
  curves: CurveComparison[]
  sanity: SanityResult[]
  chaos: ChaosInfo | null
  saved: SavedResults | null
  refine: { running: boolean; result: SanityResult | null; error: string | null } | null
  onRefine: () => void
  /** Per check index: possible reasons for a failure, once asked for. */
  diagnoses: Record<number, DiagnosisState>
  onDiagnose: (check: number) => void
  thresholds: { running: boolean; results: ThresholdResult[] | null; error: string | null } | null
  onThresholds: () => void
  edited: boolean
  original: ModelSpec | null
  onChange: (s: ModelSpec) => void
  onRevert: () => void
  onExport: () => void
  onToggleReviewed: (i: number) => void
  chat: ChatMessage[]
  chatPending: boolean
  chatError: string | null
  onAsk: (q: string) => void
  onClearChat: () => void
  citeReport: CitationReport | null
  units: UnitReport | null
  params: Record<string, number>
  pdfName: string | null
  attaching: boolean
  onAttach: () => void
}

/** The paper's value, as text, if the user changed it since loading (else null). */
function changed(orig: number | null | undefined, cur: number | null | undefined): string | null {
  return orig != null && cur != null && orig !== cur ? fmt(orig) : null
}

/**
 * Right-hand drawer. On a wide window it docks: the plot shrinks to make room and nothing is covered.
 * On a smaller one it lies over the plot but never over the sliders (see "docked drawer" in styles.css).
 * It is non-modal: sliders and plot tabs keep working while it is open (close with ✕ or Esc).
 */
export default function DetailsDrawer(props: Props) {
  const { open, tab, spec } = props
  const { original } = useCitations()

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && props.onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, props])

  const reviewed = spec.assumptions.filter((a) => a.reviewed).length
  const tables = props.curves.filter((c) => c.is_check)
  const overlays = props.curves.filter((c) => !c.is_check)
  const nChecks =
    spec.validation_targets.length +
    spec.reference_curves.filter((c) => c.kind === 'table').length +
    spec.threshold_checks.length
  const tabs: { id: DrawerTab; label: string; show: boolean }[] = [
    { id: 'overview', label: 'Overview', show: true },
    { id: 'paper', label: 'Paper', show: true },
    { id: 'checks', label: `Checks (${nChecks})`, show: spec.extractable },
    { id: 'assumptions', label: `Assumptions ${reviewed}/${spec.assumptions.length}`, show: spec.assumptions.length > 0 },
    { id: 'edit', label: 'Edit', show: spec.extractable },
    { id: 'ask', label: 'Ask ✦', show: true },
  ]

  return (
    <>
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
          {tab === 'overview' && (
            <ModelSummary
              spec={spec}
              source={props.source}
              citeReport={props.citeReport}
              units={props.units}
              onShowUnits={() => props.onTab('checks')}
              pdfName={props.pdfName}
              attaching={props.attaching}
              onAttach={props.onAttach}
            />
          )}

          {tab === 'paper' && <PaperTab spec={spec} source={props.source} />}

          {tab === 'checks' && (
            <div className="drawer-section">
              {props.chaos && <ChaosCard chaos={props.chaos} variable={spec.independent_var} />}
              <h3>Against the paper</h3>
              {props.saved && <SavedChecks saved={props.saved} />}
              {props.validations.length === 0 && tables.length === 0 && spec.threshold_checks.length === 0 ? (
                <p className="muted">No value from the paper to compare against. Add one in the Edit tab.</p>
              ) : (
                <>
                  <p className="muted small">
                    Each check measures a quantity on the current simulation and compares it with a number printed in
                    the paper. Checks that test different things (when a peak happens and how high it is) are much
                    stronger evidence together than any one alone.
                  </p>
                  {props.validations.map((r, i) => (
                    <ValidationRow
                      key={i}
                      result={r}
                      diagnosis={props.diagnoses[i] ?? null}
                      onDiagnose={() => props.onDiagnose(i)}
                      citation={spec.validation_targets[i]?.citation ?? null}
                      paperValue={changed(
                        original?.validation_targets[i]?.expected_value,
                        spec.validation_targets[i]?.expected_value,
                      )}
                    />
                  ))}
                  {tables.map((c, i) => (
                    <TableRow
                      key={`t${i}`}
                      curve={c}
                      citation={spec.reference_curves.find((rc) => rc.label === c.label)?.citation ?? null}
                    />
                  ))}
                </>
              )}

              {spec.threshold_checks.length > 0 && (
                <>
                  <h3>Thresholds from the paper</h3>
                  <p className="muted small">
                    Critical parameter values: each is found by sweeping the parameter and narrowing down where the
                    measured quantity crosses its level. Every other parameter stays at its current value. This needs
                    many runs, so it runs when you ask.
                  </p>
                  {spec.threshold_checks.map((tc, i) => (
                    <ThresholdRow
                      key={i}
                      check={tc}
                      result={props.thresholds?.results?.[i] ?? null}
                      showCitation
                      paperValue={changed(original?.threshold_checks[i]?.expected_value, tc.expected_value)}
                    />
                  ))}
                  {props.thresholds?.error && <div className="warning small">{props.thresholds.error}</div>}
                  <div className="refine">
                    <button disabled={props.thresholds?.running} onClick={props.onThresholds}>
                      {props.thresholds?.running
                        ? 'Searching…'
                        : props.thresholds?.results
                          ? 'Run again'
                          : `Run threshold check${spec.threshold_checks.length > 1 ? 's' : ''}`}
                    </button>
                  </div>
                </>
              )}

              {overlays.length > 0 && (
                <>
                  <h3>Curves from the paper</h3>
                  {overlays.map((c, i) => (
                    <CurveRow
                      key={i}
                      curve={c}
                      citation={spec.reference_curves.find((rc) => rc.label === c.label)?.citation ?? null}
                    />
                  ))}
                </>
              )}

              <h3>Sanity checks</h3>
              <p className="muted small">
                These need no number from the paper. A conserved quantity that drifts or a population that goes
                negative usually means a sign error or a missing term in the extracted equations.
              </p>
              {props.sanity.length === 0 && spec.kind !== 'pde1d' && (
                <p className="muted small">None declared for this model. Add conserved quantities in the spec JSON.</p>
              )}
              {props.sanity.map((s, i) => (
                <SanityRow key={i} result={s} />
              ))}

              <h3>Units</h3>
              <UnitsPanel key={spec.title} spec={spec} report={props.units} params={props.params} />

              {spec.kind === 'pde1d' && (
                <div className="refine">
                  {props.refine?.result && <SanityRow result={props.refine.result} />}
                  {props.refine?.error && <div className="warning small">{props.refine.error}</div>}
                  <button disabled={props.refine?.running} onClick={props.onRefine}>
                    {props.refine?.running ? 'Solving on a finer grid…' : props.refine?.result ? 'Run again' : 'Run grid-refinement check'}
                  </button>
                  <p className="muted small">
                    Solves again on a grid about twice as fine and reports how much the answer moves. Runs only when
                    you ask because it is slower; changing any slider clears the result.
                  </p>
                </div>
              )}
            </div>
          )}

          {tab === 'assumptions' && <AssumptionsPanel spec={spec} onToggleReviewed={props.onToggleReviewed} />}

          {tab === 'ask' && (
            <AskPanel
              spec={spec}
              messages={props.chat}
              pending={props.chatPending}
              error={props.chatError}
              onSend={props.onAsk}
              onClear={props.onClearChat}
            />
          )}

          {tab === 'edit' && (
            <SpecEditor
              key={spec.title}
              spec={spec}
              edited={props.edited}
              original={props.original}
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
