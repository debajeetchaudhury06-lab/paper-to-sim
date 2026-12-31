import type { AnalysisResult, FixedPoint, ModelSpec } from '../types'
import { fmt } from '../format'

interface Props {
  spec: ModelSpec
  analysis: AnalysisResult | null
}

function eigText([re, im]: [number, number]): string {
  if (Math.abs(im) < 1e-9) return fmt(re)
  return `${fmt(re)} ${im >= 0 ? '+' : '−'} ${fmt(Math.abs(im))}i`
}

/** Pair up complex conjugates so "a ± bi" shows once. */
function eigList(eigs: [number, number][]): string[] {
  const out: string[] = []
  const used = new Set<number>()
  eigs.forEach(([re, im], i) => {
    if (used.has(i)) return
    if (Math.abs(im) > 1e-9) {
      const j = eigs.findIndex(([r2, i2], k) => k !== i && !used.has(k) && Math.abs(r2 - re) < 1e-9 && Math.abs(i2 + im) < 1e-9)
      if (j !== -1) {
        used.add(j)
        out.push(`${fmt(re)} ± ${fmt(Math.abs(im))}i`)
        used.add(i)
        return
      }
    }
    out.push(eigText([re, im]))
    used.add(i)
  })
  return out
}

function PointCard({ fp, order, index }: { fp: FixedPoint; order: string[]; index: number }) {
  return (
    <div className={`fp-card fp-${fp.stability}`}>
      <div className="fp-head">
        <span className="fp-index">P{index + 1}</span>
        <span className={`fp-class fp-class-${fp.stability}`}>{fp.classification}</span>
      </div>
      <div className="fp-coords">
        {order.map((n) => (
          <span key={n}>
            <span className="muted">{n} =</span> <span className="mono">{fmt(fp.coords[n])}</span>
          </span>
        ))}
      </div>
      <div className="small">
        <span className="muted">eigenvalues: </span>
        <span className="mono">{eigList(fp.eigenvalues).join(',  ') || 'not computed'}</span>
      </div>
    </div>
  )
}

/** "Analysis" tab: equilibria, their stability, and the Jacobian, for the current slider values. */
export default function AnalysisPanel({ spec, analysis }: Props) {
  if (!analysis) {
    return <div className="analysis-empty muted">Analysis is not available for this model.</div>
  }

  return (
    <div className="analysis">
      <div className="analysis-col">
        <h3>Fixed points at the current parameter values</h3>
        {!analysis.autonomous ? (
          <p className="callout">{analysis.note}</p>
        ) : analysis.fixed_points.length === 0 ? (
          <p className="callout">{analysis.note}</p>
        ) : (
          <>
            <div className="fp-grid">
              {analysis.fixed_points.map((fp, i) => (
                <PointCard key={i} fp={fp} order={analysis.state_order} index={i} />
              ))}
            </div>
            <p className="muted small">{analysis.note}</p>
          </>
        )}
        {spec.kind === 'dde' ? (
          <p className="muted small">
            Equilibria of a delay equation are found by setting every lag(x, τ) to x. Their stability is not shown:
            it depends on the delay, through roots of λ = J₀ + J₁e^(−λτ), and the Jacobian without the delay can call a
            point stable that the delay has made oscillate. Use the Sweep tab, or a threshold check, on τ.
          </p>
        ) : analysis.discrete ? (
          <>
            <div className="legend-line small">
              <span className="fp-class fp-class-stable">stable</span> every eigenvalue has |λ| &lt; 1 ·{' '}
              <span className="fp-class fp-class-unstable">unstable</span> at least one |λ| &gt; 1 ·{' '}
              <span className="fp-class fp-class-marginal">marginal</span> some |λ| = 1 (linear analysis is inconclusive)
            </div>
            <p className="muted small">
              Move a slider and this updates: in the logistic map the fixed point 1 − 1/r loses stability at r = 3,
              when its eigenvalue 2 − r passes −1. The orbit then settles on a 2-cycle instead.
            </p>
          </>
        ) : (
          <>
            <div className="legend-line small">
              <span className="fp-class fp-class-stable">stable</span> all eigenvalues have negative real part ·{' '}
              <span className="fp-class fp-class-unstable">unstable</span> at least one positive ·{' '}
              <span className="fp-class fp-class-marginal">marginal</span> a zero real part (linear analysis is
              inconclusive)
            </div>
            <p className="muted small">
              Move a slider and this updates: for example, in Lorenz the two outer points turn from stable foci into
              saddle-foci as r passes about 24.74, which is where sustained chaos becomes possible.
            </p>
          </>
        )}
      </div>

      <div className="analysis-col">
        <h3>Jacobian ∂f/∂x</h3>
        <div className="jacobian" style={{ gridTemplateColumns: `auto repeat(${analysis.state_order.length}, auto)` }}>
          <span />
          {analysis.state_order.map((n) => (
            <span key={n} className="jac-head">
              ∂/∂{n}
            </span>
          ))}
          {analysis.jacobian.map((row, i) => (
            <Row
              key={i}
              label={
                analysis.discrete
                  ? `${analysis.state_order[i]}[${spec.independent_var}+1]`
                  : `d${analysis.state_order[i]}/d${spec.independent_var}`
              }
              row={row}
            />
          ))}
        </div>
        <p className="muted small">
          Computed exactly by SymPy from the extracted equations. Each fixed point's eigenvalues come from this matrix
          evaluated there.
        </p>
      </div>
    </div>
  )
}

function Row({ label, row }: { label: string; row: string[] }) {
  return (
    <>
      <span className="jac-head">{label}</span>
      {row.map((c, j) => (
        <span key={j} className={`jac-cell mono ${c === '0' ? 'muted' : ''}`}>
          {c}
        </span>
      ))}
    </>
  )
}
