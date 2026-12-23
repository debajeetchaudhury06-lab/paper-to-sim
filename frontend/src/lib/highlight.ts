// Find a citation's quote in a PDF page's text layer and mark it.
//
// pdf.js splits a page into many small text items (often one per line or per
// font run). We "squash" the concatenated items the same way the backend does
// (backend/app/citations.py: NFKC, lower case, letters and digits only), find
// the quote there, and map the hit back to character ranges inside each item.
// That way a quote that runs across lines, a hyphen break or a ligature is
// still highlighted in full.

/** One squashed character and where it came from. */
interface Origin {
  item: number
  start: number // offset of the source character in item.str (UTF-16 units)
  end: number
}

const KEEP = /[\p{L}\p{N}]/u

export function squash(text: string): string {
  let out = ''
  for (const ch of text) {
    for (const c of ch.normalize('NFKC').toLowerCase()) if (KEEP.test(c)) out += c
  }
  return out
}

function squashItems(items: string[]): { text: string; origin: Origin[] } {
  let text = ''
  const origin: Origin[] = []
  items.forEach((str, item) => {
    let i = 0
    for (const ch of str) {
      const len = ch.length // 2 for characters outside the BMP
      for (const c of ch.normalize('NFKC').toLowerCase()) {
        if (KEEP.test(c)) {
          text += c
          origin.push({ item, start: i, end: i + len })
        }
      }
      i += len
    }
  })
  return { text, origin }
}

/**
 * Where the needle sits in the haystack, as [start, end) in squashed characters.
 * Exact match first. Otherwise anchor on 12-character pieces of the quote: each piece
 * found votes for a start position, and the most common start wins. This copes with a
 * word or two that differs (the backend accepted it as a fuzzy match).
 */
function findRange(hay: string, needle: string): [number, number] | null {
  if (!needle) return null
  const exact = hay.indexOf(needle)
  if (exact >= 0) return [exact, exact + needle.length]

  const PIECE = 12
  if (needle.length < PIECE * 2) return null
  const votes = new Map<number, number>()
  for (let off = 0; off + PIECE <= needle.length; off += Math.ceil(PIECE / 2)) {
    const piece = needle.slice(off, off + PIECE)
    let at = hay.indexOf(piece)
    while (at >= 0) {
      // bucket starts by 4 chars so a small insertion or deletion still agrees
      const start = Math.round((at - off) / 4) * 4
      votes.set(start, (votes.get(start) ?? 0) + 1)
      at = hay.indexOf(piece, at + 1)
    }
  }
  let best = -1
  let bestVotes = 1 // need at least two agreeing pieces
  for (const [start, n] of votes) {
    if (n > bestVotes) {
      best = start
      bestVotes = n
    }
  }
  if (best < 0) return null
  const start = Math.max(0, best)
  return [start, Math.min(hay.length, start + needle.length)]
}

/** For each text item touched by the quote, the [start, end) range of item.str to mark. */
export type MarkRanges = Map<number, [number, number]>

export function locateQuote(items: string[], quote: string): MarkRanges | null {
  const { text, origin } = squashItems(items)
  const range = findRange(text, squash(quote))
  if (!range) return null
  const marks: MarkRanges = new Map()
  for (let k = range[0]; k < range[1]; k++) {
    const o = origin[k]
    const cur = marks.get(o.item)
    marks.set(o.item, cur ? [Math.min(cur[0], o.start), Math.max(cur[1], o.end)] : [o.start, o.end])
  }
  return marks
}

const ESC: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }
const escapeHtml = (s: string) => s.replace(/[&<>"']/g, (c) => ESC[c])

/** HTML for one text item with its marked range wrapped (the text itself is escaped). */
export function markItem(str: string, range: [number, number] | undefined): string {
  if (!range) return escapeHtml(str)
  const [a, b] = range
  return `${escapeHtml(str.slice(0, a))}<mark class="cite-mark">${escapeHtml(str.slice(a, b))}</mark>${escapeHtml(str.slice(b))}`
}
