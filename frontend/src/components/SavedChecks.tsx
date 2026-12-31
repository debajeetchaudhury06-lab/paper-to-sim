import { fmt } from '../format'
import type { SavedResults } from '../lib/bundle'

/** Results from a file or an earlier session, shown only until the simulation has run here. */
export default function SavedChecks({ saved }: { saved: SavedResults }) {
  const show = (v: number | null) => (v === null ? 'not measured' : fmt(v))
  return (
    <div className="saved-checks">
      <p className="warning small">Saved results, not rerun yet. Anyone can edit a file, so do not rely on these until the simulation has run.</p>
      <ul className="small">
        {saved.checks.map((c, i) => (
          <li key={i}>
            {c.quantity}: paper {show(c.expected)}, saved {show(c.computed)} {c.units}
          </li>
        ))}
      </ul>
    </div>
  )
}
