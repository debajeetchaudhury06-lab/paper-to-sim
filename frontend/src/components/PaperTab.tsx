import type { ModelSpec, PaperPoint, SpecSource } from '../types'
import CitationBadge from './CitationBadge'

function Point({ point, title }: { point: PaperPoint; title: string }) {
  return (
    <>
      {point.text}{' '}
      <CitationBadge citation={point.citation} title={title} noneText={null} />
    </>
  )
}

function Points({ points, title, empty }: { points: PaperPoint[]; title: string; empty: string }) {
  if (points.length === 0) return <p className="muted small">{empty}</p>
  return (
    <ul className="paper-list">
      {points.map((p, i) => (
        <li key={i}>
          <Point point={p} title={title} />
        </li>
      ))}
    </ul>
  )
}

/** Drawer "Paper" tab: what the whole paper says, and which parts of it this model leaves out. */
export default function PaperTab({ spec, source }: { spec: ModelSpec; source: SpecSource }) {
  const p = spec.paper
  if (!p) {
    return (
      <div className="drawer-section">
        <h2 className="drawer-title">About the paper</h2>
        <p className="muted">
          {source.kind === 'example'
            ? 'This is a built-in demo, so there is no summary of a paper behind it. Upload a PDF to get one.'
            : source.kind === 'pdf'
              ? 'Claude did not return a summary for this paper. The model is not affected. Upload the PDF again to retry.'
              : 'This saved model has no paper summary. Models saved before v3.9c do not have one: upload the PDF again to get it.'}
        </p>
      </div>
    )
  }

  const byline = [p.authors.join(', '), p.venue, p.year].filter(Boolean).join(' · ')
  return (
    <div className="drawer-section paper-tab">
      <h2 className="drawer-title">{p.title ?? spec.title}</h2>
      {byline && <p className="muted small">{byline}</p>}
      <p className="muted small">
        Written by Claude from the PDF. A green badge means the quoted words are in the paper, not that the explanation is
        right. Click a badge to read the passage yourself.
      </p>

      <h3>Question</h3>
      {p.question ? <p><Point point={p.question} title="Question" /></p> : <p className="muted small">Not given.</p>}

      <h3>Background</h3>
      <Points points={p.background} title="Background" empty="Not given." />

      <h3>Method</h3>
      <Points points={p.method} title="Method" empty="Not given." />

      <h3>Main results</h3>
      <Points points={p.results} title="Result" empty="Not given." />

      <h3>Figures and tables</h3>
      {p.figures.length === 0 ? (
        <p className="muted small">None listed.</p>
      ) : (
        <table className="vars">
          <tbody>
            {p.figures.map((f, i) => (
              <tr key={i}>
                <td className="paper-fig">{f.label}</td>
                <td>
                  <Point point={f} title={f.label} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h3>Limits stated by the authors</h3>
      <Points points={p.limitations} title="Limit" empty="Claude found none stated in the paper." />

      <h3>Conclusion</h3>
      {p.conclusion ? <p><Point point={p.conclusion} title="Conclusion" /></p> : <p className="muted small">Not given.</p>}

      <h3>What SpecPhys covers</h3>
      {p.covered.length + p.not_covered.length === 0 ? (
        <p className="muted small">Not given.</p>
      ) : (
        <ul className="paper-cover">
          {p.covered.map((t, i) => (
            <li key={`c${i}`} className="in">
              <span className="paper-mark">Included</span> {t}
            </li>
          ))}
          {p.not_covered.map((t, i) => (
            <li key={`n${i}`} className="out">
              <span className="paper-mark">Left out</span> {t}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
