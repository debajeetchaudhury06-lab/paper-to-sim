import { useState } from 'react'
import { suggestRescaling } from '../api'
import { fmt } from '../format'
import { unitsHeadline } from '../lib/units'
import type { ModelSpec, RescaleResponse, UnitIssue, UnitReport } from '../types'

interface Props {
  spec: ModelSpec
  report: UnitReport | null | undefined
  params: Record<string, number>
}

const LABEL: Record<UnitIssue['severity'], string> = {
  mismatch: 'dimension mismatch',
  conversion: 'missing conversion',
  unnamed: 'unnamed constants',
  note: 'note',
  info: 'assumed',
}

function IssueRow({ issue }: { issue: UnitIssue }) {
  return (
    <div className={`unit-issue unit-${issue.severity}`}>
      <div className="unit-issue-head">
        <span className="unit-sev">{LABEL[issue.severity]}</span>
        <span className="muted small">{issue.where}</span>
      </div>
      <div className="small">{issue.message}</div>
      {issue.suggestion && <div className="muted small">→ {issue.suggestion}</div>}
    </div>
  )
}

/**
 * Units section of the Checks tab. The backend checks dimensions before every simulation
 * and returns warnings only: nothing here stops a run. The rescaling suggestion is on request.
 */
export default function UnitsPanel({ spec, report, params }: Props) {
  const [rescale, setRescale] = useState<{ running: boolean; result: RescaleResponse | null; error: string | null }>({
    running: false,
    result: null,
    error: null,
  })

  if (!report) return <p className="muted small">Units are checked with the first simulation.</p>

  const main = report.issues.filter((i) => ['mismatch', 'conversion', 'unnamed'].includes(i.severity))
  const notes = report.issues.filter((i) => i.severity === 'note')
  const info = report.issues.filter((i) => i.severity === 'info')

  const run = async () => {
    setRescale({ running: true, result: null, error: null })
    try {
      setRescale({ running: false, result: await suggestRescaling(spec, params), error: null })
    } catch (err) {
      setRescale({ running: false, result: null, error: err instanceof Error ? err.message : String(err) })
    }
  }
  const r = rescale.result

  return (
    <div className="units-panel">
      <div className={`unit-status unit-status-${report.status}`}>
        <strong>{report.status === 'warnings' ? '⚠' : report.status === 'ok' ? '✓' : '?'}</strong>{' '}
        {unitsHeadline(report)}
      </div>
      <p className="muted small">
        {report.time_units && (
          <>
            Time in <span className="mono">{report.time_units}</span>
            {report.time_units_inferred ? ' (inferred from the equations)' : ''}.{' '}
          </>
        )}
        {report.space_units && (
          <>
            Space in <span className="mono">{report.space_units}</span>
            {report.space_units_inferred ? ' (inferred)' : ''}.{' '}
          </>
        )}
        Every term of every equation, profile and check is compared with the units it must have. These are warnings:
        the simulation runs either way.
      </p>

      {main.map((i, k) => (
        <IssueRow key={`m${k}`} issue={i} />
      ))}
      {notes.length > 0 && (
        <details className="unit-notes" open={main.length === 0 && notes.length <= 3}>
          <summary className="small">
            {notes.length} note{notes.length > 1 ? 's' : ''}
          </summary>
          {notes.map((i, k) => (
            <IssueRow key={`n${k}`} issue={i} />
          ))}
        </details>
      )}
      {info.map((i, k) => (
        <p key={`i${k}`} className="muted small">
          {i.message}
        </p>
      ))}

      <div className="refine">
        <button disabled={rescale.running} onClick={run}>
          {rescale.running ? 'Working…' : r ? 'Suggest again' : 'Suggest dimensionless form'}
        </button>
        <p className="muted small">
          Finds the dimensionless parameter groups (Buckingham π) and the natural time scales from the parameters'
          units, at the current slider values. Suggestions only: the model is not changed.
        </p>
      </div>
      {rescale.error && <div className="warning small">{rescale.error}</div>}
      {r && (
        <div className="rescale">
          <p className="small">{r.message}</p>
          {r.groups.length > 0 && (
            <table className="vars">
              <tbody>
                {r.groups.map((g) => (
                  <tr key={g.expression}>
                    <td className="mono">{g.expression}</td>
                    <td className="mono">{g.value !== null ? `= ${fmt(g.value)}` : ''}</td>
                    <td className="muted small">{g.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {r.time_scales.length > 0 && (
            <>
              <h4>Time scales</h4>
              <p className="small mono">
                {r.time_scales.map((s) => `${s.expression} = ${fmt(s.value)} ${s.units}`).join(' · ')}
              </p>
            </>
          )}
          {r.length_scales.length > 0 && (
            <>
              <h4>Length scales</h4>
              <p className="small mono">
                {r.length_scales.map((s) => `${s.expression} = ${fmt(s.value)} ${s.units}`).join(' · ')}
              </p>
            </>
          )}
          {r.hints.map((h) => (
            <p key={h} className={h.includes('stiff') ? 'warning small' : 'small'}>
              {h}
            </p>
          ))}
          {r.rescaled_rates.length > 0 && (
            <p className="small mono">
              {r.rescaled_rates.map((x) => `${x.expression} = ${fmt(x.value)}`).join(' · ')}
            </p>
          )}
          {r.skipped.length > 0 && (
            <p className="muted small">Left out (units unknown or value 0): {r.skipped.join(', ')}</p>
          )}
        </div>
      )}
    </div>
  )
}
