import { hasCitations, useCitations } from '../citations'
import { fmt } from '../format'
import type { CitationReport, ModelSpec, NetworkCoupling, NodeValues, SpecSource, UnitReport } from '../types'
import CitationBadge from './CitationBadge'
import { unitsHeadline } from '../lib/units'

interface Props {
  spec: ModelSpec
  source: SpecSource
  citeReport: CitationReport | null
  units: UnitReport | null
  onShowUnits: () => void
  pdfName: string | null
  attaching: boolean
  onAttach: () => void
}

/** How many citations were found in the PDF, and the button to attach one if there is none. */
function CitationStatus({ spec, report, pdfName, attaching, onAttach }: {
  spec: ModelSpec
  report: CitationReport | null
  pdfName: string | null
  attaching: boolean
  onAttach: () => void
}) {
  if (!hasCitations(spec)) return null
  if (!pdfName) {
    return (
      <div className="cite-status">
        <p className="small">
          Every value carries a source citation (page, label, quote). Attach the paper to check the quotes against its
          text and open each one at its page.
        </p>
        <button disabled={attaching} onClick={onAttach}>
          {attaching ? 'Checking citations…' : 'Attach the paper PDF'}
        </button>
      </div>
    )
  }
  if (!report) return null
  if (!report.text_layer) {
    return (
      <div className="cite-status">
        <p className="warning small">
          {pdfName} has no text layer (probably a scan), so none of the {report.total} citations could be checked.
          The badges still open the cited page.
        </p>
      </div>
    )
  }
  return (
    <div className="cite-status">
      <p className="small">
        <strong>Citations:</strong> {report.verified} of {report.total} quotes found on the cited page
        {report.page_corrected > 0 && `, ${report.page_corrected} on a different page (corrected)`}
        {report.not_found > 0 && `, ${report.not_found} not found in the PDF text`}
        {!!report.value_missing && `, ${report.value_missing} found but without the number itself`}. Click a badge to open {pdfName} there.
      </p>
      {report.not_found > 0 && (
        <p className="muted small">
          A quote that is not found was copied from an equation or figure, or not word for word. It is not proof that
          the value is wrong, only that the app could not confirm it.
        </p>
      )}
    </div>
  )
}

function sourceLabel(source: SpecSource): string {
  switch (source.kind) {
    case 'pdf':
      return `Extracted from ${source.fileName}`
    case 'json':
      return `Loaded from ${source.fileName}${source.paper ? `, read from ${source.paper}` : ''}${source.model ? ` by ${source.model}` : ''}`
    case 'library':
      return `Model compared with the paper by ${source.checkedBy} on ${source.checkedOn}${source.model ? `, read by ${source.model}` : ''}`
    case 'example':
      return 'Saved demo model'
  }
}

/** Drawer "Overview" tab: where the model came from and what it is. */
export default function ModelSummary({ spec, source, citeReport, units, onShowUnits, pdfName, attaching, onAttach }: Props) {
  const tv = spec.independent_var
  const { original } = useCitations()
  const origParam = (name: string) => original?.parameters.find((p) => p.name === name)?.default
  const origInit = (name: string) => original?.state_variables.find((s) => s.name === name)?.initial_value
  const origProfile = (name: string) => original?.pde?.fields.find((g) => g.name === name)?.initial
  const diff = (a: number | undefined, b: number) => (a !== undefined && a !== b ? fmt(a) : null)

  return (
    <div className="drawer-section">
      <h2 className="drawer-title">{spec.title}</h2>
      <p className="muted small">
        {sourceLabel(source)}
        {source.kind === 'pdf' &&
          ` · ${source.meta.model} · ${source.meta.attempts} attempt${source.meta.attempts > 1 ? 's' : ''} · ${source.meta.usage.input_tokens.toLocaleString()} in / ${source.meta.usage.output_tokens.toLocaleString()} out tokens`}
      </p>

      {source.kind === 'library' && (
        <p className="small">
          <a href={source.url} target="_blank" rel="noreferrer">
            Read the paper
          </a>
          {source.note && ` · ${source.note}`}
        </p>
      )}

      {source.kind === 'pdf' && source.meta.attempt_errors.length > 0 && (
        <details className="repairs" open>
          <summary className="small">
            The app sent this back to Claude {source.meta.attempt_errors.length === 1 ? 'once' : `${source.meta.attempt_errors.length} times`}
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
      <CitationStatus spec={spec} report={citeReport} pdfName={pdfName} attaching={attaching} onAttach={onAttach} />
      {spec.extractable && units && (
        <p className={`small units-line ${units.status === 'warnings' ? 'warning' : 'muted'}`}>
          Units: {unitsHeadline(units)}.{' '}
          <button className="link" onClick={onShowUnits}>
            details
          </button>
        </p>
      )}
      {source.kind === 'pdf' &&
        source.meta.warnings
          // The live Units line above says the same, and follows edits.
          .filter((w) => !w.startsWith('unit check:'))
          .map((w) => (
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
                    <div className="cite-line">
                      <CitationBadge
                        citation={f.citation}
                        title={`Initial profile of ${f.name}`}
                        paperValue={origProfile(f.name) !== undefined && origProfile(f.name) !== f.initial ? origProfile(f.name) : null}
                      />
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
                    <div className="cite-line">
                      <span className="mono small">= {fmt(p.default)}</span>
                      <CitationBadge citation={p.citation} title={`Parameter ${p.name}`} paperValue={diff(origParam(p.name), p.default)} />
                    </div>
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
          {spec.kind === 'eigen' && spec.eigen && <EigenSummary spec={spec} />}
          {spec.kind === 'network' && spec.network && <NetworkSummary spec={spec} />}
          {spec.kind !== 'eigen' && spec.kind !== 'network' && <h3>{spec.kind === 'hamiltonian' ? 'Equations of motion (derived)' : 'Equations'}</h3>}
          {spec.equations.length > 0 && (
            <div className="equations">
              {spec.equations.map((e) => (
                <div key={e.state} className="eq">
                  <span className="eq-lhs">{spec.kind === 'map' ? `${e.state}[${tv}+1]` : `d${e.state}/d${tv}`}</span>
                  <span className="eq-eq">=</span>
                  <span className="eq-rhs">{e.rhs}</span>
                </div>
              ))}
            </div>
          )}

          {spec.kind === 'dde' && (
            <>
              <p className="muted small">
                <span className="mono">lag(x, τ)</span> is x at time t − τ. Solved by the method of steps: in pieces
                no longer than the shortest delay, so every delayed value is already known.
              </p>
              <h3>History (before t = {spec.time_span?.t_start ?? 0})</h3>
              <div className="equations">
                {spec.state_variables.map((sv) => {
                  const h = spec.history.find((x) => x.state === sv.name)
                  return (
                    <div key={sv.name} className="eq">
                      <span className="eq-lhs">{sv.name}(t)</span>
                      <span className="eq-eq">=</span>
                      <span className="eq-rhs">{h ? h.rhs : `${sv.initial_value} (its initial value)`}</span>
                    </div>
                  )
                })}
              </div>
            </>
          )}
          {spec.kind === 'sde' && (
            <>
              <h3>Noise (Itô, an independent Wiener process per term)</h3>
              <div className="equations">
                {spec.noise.map((z) => (
                  <div key={z.state} className="eq">
                    <span className="eq-lhs">d{z.state}</span>
                    <span className="eq-eq">+=</span>
                    <span className="eq-rhs">{z.rhs} · dW</span>
                  </div>
                ))}
              </div>
              <p className="muted small">
                The equations above are the drift. {spec.ensemble?.paths ?? 500} paths with seed{' '}
                {spec.ensemble?.seed ?? 1}, solved with the Milstein scheme. The seed is fixed, so moving a slider
                reuses the same noise and the curves change smoothly.
              </p>
            </>
          )}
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

          <h3>{spec.kind === 'network' ? 'Parameters' : 'Variables'}</h3>
          <table className="vars">
            <tbody>
              {spec.state_variables.map((s) => (
                <tr key={s.name}>
                  <td className="mono">{s.name}</td>
                  <td>
                    {s.description}
                    {spec.kind !== 'eigen' && (
                      <div className="cite-line">
                        <span className="mono small">
                          {s.name}({spec.time_span?.t_start ?? 0}) = {fmt(s.initial_value)}
                        </span>
                        <CitationBadge
                          citation={s.citation}
                          title={`Initial value of ${s.name}`}
                          paperValue={diff(origInit(s.name), s.initial_value)}
                        />
                      </div>
                    )}
                  </td>
                  <td className="muted">{s.units}</td>
                </tr>
              ))}
              {spec.parameters.map((p) => (
                <tr key={p.name}>
                  <td className="mono">{p.name}</td>
                  <td>
                    {p.description}
                    <div className="cite-line">
                      <span className="mono small">= {fmt(p.default)}</span>
                      <CitationBadge
                        citation={p.citation}
                        title={`Parameter ${p.name}`}
                        paperValue={diff(origParam(p.name), p.default)}
                      />
                    </div>
                  </td>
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

function nodeValueText(v: NodeValues): string {
  if (v.expr) return v.expr
  if (v.dist) return `${v.dist.type}(${v.dist.a}, ${v.dist.b}), seed ${v.dist.seed ?? 0}`
  return `${v.values?.length ?? 0} listed values`
}

function couplingText(c: NetworkCoupling, size: number): string {
  const side = `${c.neighbors} neighbour${c.neighbors === 1 ? '' : 's'} on each side`
  const shape = {
    all_to_all: 'every pair of nodes',
    ring: `ring, ${side}`,
    chain: `chain, ${side}`,
    lattice2d: `${c.rows} × ${c.cols} lattice, 4 nearest neighbours${c.periodic ? ', wrapped' : ''}`,
    matrix: `${size} × ${size} matrix from the spec`,
    edges: `${c.edges?.length ?? 0} ${c.directed ? 'directed ' : ''}links from the spec`,
  }[c.topology]
  return shape + { none: '', size: ', divided by N', degree: ', divided by the degree' }[c.normalize]
}

/** The per-node equations, the coupling, and what each node starts with. */
function NetworkSummary({ spec }: { spec: ModelSpec }) {
  const g = spec.network!
  const at = `[${g.index}]`
  const ends = { periodic: 'wraps around', fixed: 'reads 0 (a wall)', free: 'repeats the end node' }[g.boundary]
  const usesOffsets = g.equations.some((e) => /\[\s*\w+\s*[+-]\s*\d+\s*\]/.test(e.rhs))
  return (
    <>
      <h3>
        Equations for each of {g.size} nodes
      </h3>
      <div className="equations">
        {g.equations.map((e) => (
          <div key={e.state} className="eq">
            <span className="eq-lhs">
              d{e.state}
              {at}/d{spec.independent_var}
            </span>
            <span className="eq-eq">=</span>
            <span className="eq-rhs">{e.rhs}</span>
          </div>
        ))}
      </div>
      <p className="muted small">
        {g.index} runs from 1 to {g.size_name} = {g.size}.{usesOffsets ? ` Past the ends, a neighbour ${ends}.` : ''}
      </p>
      <h3>Node values</h3>
      <table className="vars">
        <tbody>
          {[
            ...g.fields.map((f) => ({ ...f, v: f.initial, lhs: `${f.name}${at}(${spec.time_span?.t_start ?? 0})` })),
            ...g.node_parameters.map((p) => ({ ...p, v: p.value, lhs: `${p.name}${at}` })),
          ].map((r) => (
            <tr key={r.name}>
              <td className="mono">{r.name}</td>
              <td>
                {r.description}
                <div className="cite-line">
                  <span className="mono small">
                    {r.lhs} = {nodeValueText(r.v)}
                  </span>
                  <CitationBadge citation={r.citation} title={`Values of ${r.name}`} />
                </div>
              </td>
              <td className="muted">{r.units}</td>
            </tr>
          ))}
          {g.couplings.map((c) => (
            <tr key={c.name}>
              <td className="mono">{c.name}</td>
              <td>
                Coupling: {couplingText(c, g.size)}
                <div className="cite-line">
                  <CitationBadge citation={c.citation} title={`Coupling ${c.name}`} />
                </div>
              </td>
              <td className="muted">{c.units}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h3>Observables</h3>
      <div className="equations">
        {g.observables.map((o) => (
          <div key={o.name} className="eq" title={o.description}>
            <span className="eq-lhs">{o.name}</span>
            <span className="eq-eq">=</span>
            <span className="eq-rhs">{o.expression}</span>
          </div>
        ))}
      </div>
    </>
  )
}

const SUPERS = ['', '′', '″', '‴', '⁗']

function terms(list: { order: number; coef: string }[], fn: string) {
  return list.map((t) => `${t.coef === '1' ? '' : `(${t.coef}) `}${fn}${SUPERS[t.order] ?? `⁽${t.order}⁾`}`).join(' + ')
}

const BC_TEXT: Record<string, string> = {
  dirichlet: 'fixed (value 0)',
  neumann: 'free slope (derivative 0)',
  periodic: 'periodic',
  pinned: 'pinned (value and 2nd derivative 0)',
  clamped: 'clamped (value and slope 0)',
  free: 'free (2nd and 3rd derivatives 0)',
}

/** The eigenproblem as an equation, with its boundary conditions and solver settings. */
function EigenSummary({ spec }: { spec: ModelSpec }) {
  const e = spec.eigen!
  const order = Math.max(...[...e.A, ...e.B].map((t) => t.order))
  return (
    <>
      <h3>Eigenvalue problem</h3>
      <div className="equations">
        <div className="eq">
          <span className="eq-rhs">{terms(e.A, e.function)}</span>
          <span className="eq-eq">=</span>
          <span className="eq-rhs">
            {e.eigenvalue_name} · [{terms(e.B, e.function)}]
          </span>
        </div>
      </div>
      <p className="muted small">
        On {e.space_var} ∈ [{e.x_min}, {e.x_max}]. Left end: {BC_TEXT[e.left.type] ?? e.left.type}. Right end:{' '}
        {BC_TEXT[e.right.type] ?? e.right.type}. Solved by Chebyshev collocation with {e.n_grid ?? (order === 4 ? 32 : 160)}{' '}
        points; the {e.n_modes} lowest eigenvalues are reported.
      </p>
    </>
  )
}
