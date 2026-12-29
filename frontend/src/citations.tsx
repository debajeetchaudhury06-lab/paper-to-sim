import { createContext, useContext } from 'react'
import type { Citation, ModelSpec } from './types'

/** A citation the user clicked, plus what it is for (shown in the paper pane header). */
export interface CiteTarget {
  citation: Citation
  title: string
}

export interface CitationContextValue {
  /** False when the spec has no citations at all (built-in demos, old specs): badges are hidden. */
  enabled: boolean
  hasPdf: boolean
  /** The spec as first loaded, to tell when a cited value was edited afterwards. */
  original: ModelSpec | null
  open: (target: CiteTarget) => void
  active: CiteTarget | null
}

export const CitationContext = createContext<CitationContextValue>({
  enabled: false,
  hasPdf: false,
  original: null,
  open: () => {},
  active: null,
})

export const useCitations = () => useContext(CitationContext)

/** True if any item of the spec carries a citation. */
export function hasCitations(spec: ModelSpec): boolean {
  const s = spec.paper
  const lists: { citation?: Citation | null }[][] = [
    spec.state_variables,
    spec.parameters,
    spec.assumptions,
    spec.validation_targets,
    spec.threshold_checks,
    spec.reference_curves,
    spec.pde?.fields ?? [],
    spec.network?.fields ?? [],
    spec.network?.node_parameters ?? [],
    spec.network?.couplings ?? [],
    s ? [...s.background, ...s.method, ...s.results, ...s.figures, ...s.limitations] : [],
    [s?.question, s?.conclusion].filter((x) => x != null),
  ]
  return lists.some((l) => l.some((x) => x.citation))
}

/** The page the quote is actually on (the backend corrects a wrong page), else the one Claude gave. */
export const citedPage = (c: Citation) => c.check?.found_page ?? c.page_number

/** What the badge shows: the quote's status, or "no-value" when the quote is real but lacks the number. */
export function badgeStatus(c: Citation): string {
  if (!c.check) return 'unchecked'
  const found = c.check.status === 'verified' || c.check.status === 'page_corrected'
  return found && c.check.value_in_quote === false ? 'no-value' : c.check.status
}

/** One sentence on what the check found, for tooltips and the paper pane. */
export function statusText(c: Citation): string {
  const s = c.check?.status
  if ((s === 'verified' || s === 'page_corrected') && c.check?.value_in_quote === false)
    return `Quote found on p.${c.check.found_page}, but it does not contain this value. Read the lines around it to confirm the number.`
  if (s === 'verified') return 'Quote found on this page of the PDF.'
  if (s === 'page_corrected')
    return `Claude cited p.${c.page_number}, but the quote is on p.${c.check?.found_page}. The badge shows the corrected page.`
  if (s === 'not_found')
    return 'Quote not found in the PDF text. It may be quoted from an equation or figure, or not word for word. Check this item by hand.'
  if (s === 'no_text_layer') return 'The PDF has no text layer (scanned?), so this could not be checked.'
  return 'Not checked yet. Attach the paper PDF to check it.'
}
