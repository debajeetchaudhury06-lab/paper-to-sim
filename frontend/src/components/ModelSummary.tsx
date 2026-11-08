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

      {spec.extractable && spec.kind === 'pde1d' && spec.pde ? (
        <>
          <h3>Partial differential equations</h3>
          <div className="equations">
            {spec.pde.equations.map((e) => (
              <div key={e.field} className="eq">
                <span className="eq-lhs">
                  ∂{e.field}/∂{tv}
                </span>
                <span className="eq-eq">=</span>
                <span className="eq-rhs">{e.rhs}</span>
              </div>
            ))}
          </div>
          <p className="muted small">
            {spec.pde.space_var} in [{spec.pde.x_min}, {spec.pde.x_max}], {spec.pde.n_grid} grid points. Subscripts are
            space derivatives: u_x = ∂u/∂{spec.pde.space_var}, u_xx = ∂²u/∂{spec.pde.space_var}².
          </p>

          <h3>Fields, initial profiles and boundaries</h3>
          <table className="vars">
            <tbody>
              {spec.pde.fields.map((f) => (
                <tr key={f.name}>
                  <td className="mono">{f.name}</td>
                  <td>
                    {f.description} <span className="muted">{f.units}</span>
                    <div className="mono small">
                      {f.name}({spec.pde!.space_var}, 0) = {f.initial}
                    </div>
                    <div className="small muted">
                      left: {f.left.type}
                      {f.left.type !== 'periodic' && ` = ${f.left.value}`} · right: {f.right.type}
                      {f.right.type !== 'periodic' && ` = ${f.right.value}`}
                    </div>
                  </td>
                </tr>
              ))}
              {spec.parameters.map((p) => (
                <tr key={p.name}>
                  <td className="mono">{p.name}</td>
                  <td>
                    {p.description} <span className="muted">{p.units}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : spec.extractable ? (
        <>
          {spec.kind === 'hamiltonian' && spec.hamiltonian && (
            <>
              <h3>Hamiltonian</h3>
              <div className="equations">
                <div className="eq">
                  <span className="eq-lhs">H</span>
                  <span className="eq-eq">=</span>
                  <span className="eq-rhs">{spec.hamiltonian.H}</span>
                </div>
              </div>
              <p className="muted small">
                Canonical pairs {spec.hamiltonian.pairs.map((pr) => `(${pr.q}, ${pr.p})`).join(', ')}. The equations of
                motion below are derived from H by the app (dq/dt = ∂H/∂p, dp/dt = −∂H/∂q), not written by Claude, and
                solved with a symplectic integrator that conserves energy over long runs.
              </p>
            </>
          )}
          <h3>{spec.kind === 'hamiltonian' ? 'Equations of motion (derived)' : 'Equations'}</h3>
          <div className="equations">
            {spec.equations.map((e) => (
              <div key={e.state} className="eq">
                <span className="eq-lhs">{spec.kind === 'map' ? `${e.state}[${tv}+1]` : `d${e.state}/d${tv}`}</span>
                <span className="eq-eq">=</span>
                <span className="eq-rhs">{e.rhs}</span>
              </div>
            ))}
          </div>

          {spec.events.length > 0 && (
            <>
              <h3>Events</h3>
              <div className="equations">
                {spec.events.map((ev) => (
                  <div key={ev.name} className="eq event-row">
                    <span className="eq-lhs">{ev.name}</span>
                    <span className="eq-rhs">
                      when <span className="mono">{ev.condition}</span> crosses 0
                      {ev.direction !== 'both' ? ` (${ev.direction})` : ''}:{' '}
                      {ev.reset.length
                        ? ev.reset.map((r) => `${r.state} → ${r.value}`).join(', ')
                        : 'recorded only'}
                      {ev.terminal ? '; stops the run' : ''}
                    </span>
                  </div>
                ))}
              </div>
              <p className="muted small">
                Between events the equations above are integrated normally. At each event the solver stops, applies
                the reset and restarts, so jumps are exact rather than smoothed.
              </p>
            </>
          )}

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
