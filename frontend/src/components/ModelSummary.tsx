import type { ModelSpec, SpecSource } from '../types'

interface Props {
  spec: ModelSpec
  source: SpecSource
  onToggleReviewed: (index: number) => void
}

function sourceLabel(source: SpecSource): string {
  switch (source.kind) {
    case 'pdf':
      return `Extracted from ${source.fileName}`
    case 'json':
      return `Loaded from ${source.fileName}`
    case 'example':
      return 'Built-in example'
  }
}

export default function ModelSummary({ spec, source, onToggleReviewed }: Props) {
  const tv = spec.independent_var
  const reviewed = spec.assumptions.filter((a) => a.reviewed).length

  return (
    <section className="card">
      <div className="summary-head">
        <h2>{spec.title}</h2>
        <span className={`badge badge-${spec.confidence.level}`}>{spec.confidence.level} confidence</span>
      </div>
      <p className="muted small">{sourceLabel(source)}</p>

      {source.kind === 'pdf' && (
        <p className="muted small">
          {source.meta.model} · {source.meta.attempts} attempt{source.meta.attempts > 1 ? 's' : ''} ·{' '}
          {source.meta.usage.input_tokens.toLocaleString()} in / {source.meta.usage.output_tokens.toLocaleString()} out
          tokens
        </p>
      )}
      {source.kind === 'pdf' && source.meta.attempt_errors.length > 0 && (
        <details className="repairs">
          <summary className="small">
            Claude fixed {source.meta.attempt_errors.length} problem{source.meta.attempt_errors.length > 1 ? 's' : ''}{' '}
            caught by the validator
          </summary>
          <ol className="small">
            {source.meta.attempt_errors.map((e, i) => (
              <li key={i}>
                <pre>{e}</pre>
              </li>
            ))}
          </ol>
        </details>
      )}
      {source.kind === 'pdf' &&
        source.meta.warnings.map((w) => (
          <p key={w} className="warning small">
            {w}
          </p>
        ))}

      {spec.extractable ? (
        <>
          <h3>Equations</h3>
          <div className="equations">
            {spec.equations.map((e) => (
              <div key={e.state} className="eq">
                <span className="eq-lhs">
                  d{e.state}/d{tv}
                </span>
                <span className="eq-eq">=</span>
                <span className="eq-rhs">{e.rhs}</span>
              </div>
            ))}
          </div>

          <h3>Variables</h3>
          <table className="vars">
            <tbody>
              {spec.state_variables.map((s) => (
                <tr key={s.name}>
                  <td className="mono">{s.name}</td>
                  <td>{s.description}</td>
                  <td className="muted">{s.units}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : (
        <p className="small not-extractable">No simulatable ODE model in this paper. The reason is shown on the right.</p>
      )}

      {spec.confidence.note && (
        <details className="assumptions">
          <summary>Extraction notes</summary>
          <p className="muted small">{spec.confidence.note}</p>
        </details>
      )}

      {spec.assumptions.length > 0 && (
        <details className="assumptions" open>
          <summary>
            Assumptions made during extraction ({reviewed}/{spec.assumptions.length} reviewed)
          </summary>
          <p className="muted small">
            Values the paper did not state directly. Tick each one once you have checked it against the paper; edit the
            values themselves with the sliders or under "Edit model".
          </p>
          <ul className="assumption-list">
            {spec.assumptions.map((a, i) => (
              <li key={i} className={a.reviewed ? 'reviewed' : ''}>
                <label>
                  <input type="checkbox" checked={a.reviewed} onChange={() => onToggleReviewed(i)} />
                  <span>
                    <strong>{a.target}:</strong> {a.value}
                    <span className="muted reason">{a.reason}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}
