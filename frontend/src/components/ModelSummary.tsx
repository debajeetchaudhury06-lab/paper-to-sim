import type { ModelSpec, SpecSource } from '../types'
import { fmt } from '../format'

interface Props {
  spec: ModelSpec
  source: SpecSource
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

export default function ModelSummary({ spec, source }: Props) {
  const tv = spec.independent_var
  const vt = spec.validation_target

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

      {vt && (
        <>
          <h3>Paper reports</h3>
          <p className="small">
            {vt.quantity}
            {vt.expected_value !== null && (
              <>
                {' = '}
                <strong>
                  {fmt(vt.expected_value)} {vt.units}
                </strong>
              </>
            )}
            <br />
            <span className="muted">{vt.location_in_paper}</span>
          </p>
          <p className="muted small">Automatic comparison with the simulation comes in the next version.</p>
        </>
      )}

      {spec.assumptions.length > 0 && (
        <details className="assumptions">
          <summary>
            {spec.assumptions.length} assumption{spec.assumptions.length > 1 ? 's' : ''} made during extraction
          </summary>
          <ul>
            {spec.assumptions.map((a, i) => (
              <li key={i}>
                <strong>{a.target}:</strong> {a.value}
                <div className="muted">{a.reason}</div>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}
