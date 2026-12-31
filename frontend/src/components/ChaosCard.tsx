import type { ChaosInfo } from '../types'
import { fmt } from '../format'

/** Shown only for chaotic motion: how long a comparison is fair, and what can be compared after that. */
export default function ChaosCard({ chaos: c, variable }: { chaos: ChaosInfo; variable: string }) {
  const settled = (h: number[], v: number) => Math.abs(h[0] - h[1]) <= 0.05 * Math.abs(v)
  return (
    <section className="chaos-card">
      <h3>Chaotic motion</h3>
      <p className="chaos-lead">
        {c.fair_until !== null
          ? `Values after about ${variable} = ${fmt(Number(c.fair_until.toPrecision(3)))} cannot be compared with the paper.`
          : 'This run is short enough to compare all of it with the paper.'}
      </p>
      <p className="muted small">{c.text}</p>
      <details>
        <summary>What can still be compared</summary>
        <p className="muted small">
          These hardly depend on the exact start. If the paper prints one, add it as a check in the Edit tab. The last
          column measures each half of the run: if the two differ much, use a longer run.
        </p>
        <table>
          <thead>
            <tr>
              <th>Quantity</th>
              <th>Value</th>
              <th>Halves</th>
            </tr>
          </thead>
          <tbody>
            {c.measures.map((m) => (
              <tr key={m.label}>
                <td>{m.label}</td>
                <td className="mono">{fmt(m.value)}</td>
                <td className={`mono${settled(m.halves, m.value) ? '' : ' unsettled'}`}>
                  {fmt(m.halves[0])} / {fmt(m.halves[1])}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  )
}
