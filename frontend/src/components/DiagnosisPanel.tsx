import type { DiagnosisState, DiagnosisTest } from '../types'

const LABEL: Record<DiagnosisTest['status'], string> = {
  can_explain: 'Can explain',
  partly: 'Only partly',
  not_enough: 'Does not explain',
  not_tested: 'Not tested',
}

/** Button under a failed check, then the reasons the app tested. The check itself stays failed. */
export default function DiagnosisPanel({ state, onRun }: { state: DiagnosisState | null; onRun: () => void }) {
  const d = state?.result
  return (
    <div className="diagnosis">
      {!d && (
        <button className="small-btn" disabled={state?.running} onClick={onRun}>
          {state?.running ? 'Testing reasons…' : state?.error ? 'Try again' : 'Why did it fail?'}
        </button>
      )}
      <div aria-live="polite">
        {state?.running && <p className="muted small">Running the model again in different ways. This can take up to 40 seconds.</p>}
        {state?.error && <p className="warning small">{state.error}</p>}
        {d && (
          <>
            <p className="diagnosis-summary">{d.summary}</p>
            {d.tests.length > 0 && (
              <ul>
                {d.tests.map((t) => (
                  <li key={t.id} className={`dt dt-${t.status}`}>
                    <div className="dt-head">
                      <strong>{t.title}</strong>
                      <span className="dt-status">{LABEL[t.status]}</span>
                    </div>
                    <div className="small">{t.text}</div>
                  </li>
                ))}
              </ul>
            )}
            <p className="muted small">
              {d.runs} {d.runs === 1 ? 'run' : 'runs'} in {d.seconds.toFixed(1)} s
            </p>
          </>
        )}
      </div>
    </div>
  )
}
