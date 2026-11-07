import type { ModelSpec, SpecSource } from '../types'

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
      return 'Saved demo model'
  }
}

/** Drawer "Overview" tab: where the model came from and what it is. */
export default function ModelSummary({ spec, source }: Props) {
  const tv = spec.independent_var

  return (
    <div className="drawer-section">
      <h2 className="drawer-title">{spec.title}</h2>
      <p className="muted small">
        {sourceLabel(source)}
        {source.kind === 'pdf' &&
          ` · ${source.meta.model} · ${source.meta.attempts} attempt${source.meta.attempts > 1 ? 's' : ''} · ${source.meta.usage.input_tokens.toLocaleString()} in / ${source.meta.usage.output_tokens.toLocaleString()} out tokens`}
      </p>

      {source.kind === 'pdf' && source.meta.attempt_errors.length > 0 && (
        <details className="repairs" open>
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
              {spec.parameters.map((p) => (
                <tr key={p.name}>
                  <td className="mono">{p.name}</td>
                  <td>{p.description}</td>
                  <td className="muted">{p.units}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : (
        <p className="not-extractable">{spec.not_extractable_reason}</p>
      )}

      <h3>Confidence: {spec.confidence.level}</h3>
      <p className="small">{spec.confidence.note}</p>
    </div>
  )
}
