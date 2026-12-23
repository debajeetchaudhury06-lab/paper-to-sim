import { badgeStatus, citedPage, statusText, useCitations } from '../citations'
import type { Citation } from '../types'

interface Props {
  citation: Citation | null | undefined
  /** What the citation is for, e.g. "parameter beta". Shown at the top of the paper pane. */
  title: string
  /** Set when the user changed the cited value: the value the paper gives. */
  paperValue?: string | null
  /** Text for a missing citation. Assumptions without one are normal, so they pass null to show nothing. */
  noneText?: string | null
}

const ICON: Record<string, string> = { verified: '✓', page_corrected: '↪', not_found: '?', no_text_layer: '?', 'no-value': '~', edited: '✎' }

/**
 * Small chip "p.4 · Eq. (4)". The colour says whether the quote was found in the PDF:
 * green on the cited page, amber on another page (we show that page) or when the quote does not
 * contain the number, grey not found. An edited value is never green: the quote backs the paper's value.
 * Click opens the paper pane at the page with the quote highlighted.
 */
export default function CitationBadge({ citation: c, title, paperValue, noneText = 'not stated in the paper' }: Props) {
  const ctx = useCitations()
  if (!ctx.enabled) return null

  if (!c) {
    return noneText ? (
      <span className="cite cite-none" title="No citation: this value was assumed (see the Assumptions tab).">
        {noneText}
      </span>
    ) : null
  }

  const status = paperValue != null ? 'edited' : badgeStatus(c)
  const label = `p.${citedPage(c)}${c.location_label ? ` · ${c.location_label}` : ''}`
  return (
    <span className="cite-wrap">
      <button
        type="button"
        className={`cite cite-${status}${ctx.active?.citation === c ? ' cite-active' : ''}`}
        title={`“${c.quote_snippet}”\n\n${paperValue != null ? `You changed this value. The quote is for the paper's value, ${paperValue}.` : statusText(c)}`}
        onClick={(e) => {
          e.preventDefault() // badges sit inside <label>s (assumption checkboxes)
          e.stopPropagation()
          ctx.open({ citation: c, title })
        }}
      >
        {ICON[status] && <span className="cite-icon">{ICON[status]}</span>}
        {label}
      </button>
      {paperValue != null && <span className="cite-edited-note">edited · paper value {paperValue}</span>}
    </span>
  )
}
