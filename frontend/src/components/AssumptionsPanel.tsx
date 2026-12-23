import type { ModelSpec } from '../types'
import CitationBadge from './CitationBadge'

interface Props {
  spec: ModelSpec
  onToggleReviewed: (index: number) => void
}

export default function AssumptionsPanel({ spec, onToggleReviewed }: Props) {
  const reviewed = spec.assumptions.filter((a) => a.reviewed).length
  if (spec.assumptions.length === 0) {
    return (
      <div className="drawer-section">
        <p className="muted">No assumptions recorded: everything came straight from the paper.</p>
      </div>
    )
  }
  return (
    <div className="drawer-section">
      <div className="progress-line">
        <div className="progress-fill" style={{ width: `${(reviewed / spec.assumptions.length) * 100}%` }} />
      </div>
      <p className="small">
        <strong>
          {reviewed} of {spec.assumptions.length} reviewed.
        </strong>{' '}
        <span className="muted">
          These are values the paper did not state directly. Tick each one once you have checked it against the paper.
          Change the values themselves with the sliders or in the Edit tab.
        </span>
      </p>
      <ul className="assumption-list">
        {spec.assumptions.map((a, i) => (
          <li key={i} className={a.reviewed ? 'reviewed' : ''}>
            <label>
              <input type="checkbox" checked={a.reviewed} onChange={() => onToggleReviewed(i)} />
              <span>
                <strong>{a.target}:</strong> {a.value}
                <span className="muted reason">{a.reason}</span>
                {a.citation && (
                  <span className="cite-line">
                    <span className="muted small">based on </span>
                    <CitationBadge citation={a.citation} title={`Assumption: ${a.target}`} />
                  </span>
                )}
              </span>
            </label>
          </li>
        ))}
      </ul>
    </div>
  )
}
